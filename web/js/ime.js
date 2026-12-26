/* ---- IME（日本語入力）で確定した文字が消えるのを防ぐ ----
   xterm.js（6.0.0。5.3.0 から変わっていない）は確定した文字を keydown ではなく、
   裏の textarea から [start, end) を切り出して送る。切り出しは setTimeout(0) の中で
   やるので、画面の描き直しで詰まっている間（Claude Code の応答中ずっと）に打つと、
   ブラウザが打鍵をタイマーより先に捌き、次の 1〜4 の穴を踏む（5 は右クリックの
   メニューが残した選択で起きる）。
   1. end も compositionupdate の setTimeout(0) で記録される。「確定 → すぐ
      Enter」だと古い end で切り出し、**空か途中まで**しか送らない
      → input（textarea が変わった直後に同期で来る）で end を合わせる
   2. blur で textarea を空にする。確定から切り出しまでの間や変換の途中で焦点が
      外れる（別の窓へ移る・refocus が外して当て直す）と、切り出すものが無くなる
      → xterm の blur ハンドラの後ろで中身を戻す
   3. 「送信待ち」の旗（_isSendingComposition）と位置が 1 組しかない。確定が 2 つ
      重なると、1 つめのタイマーが 2 つめの旗まで下ろして**間の確定が消える**か、
      旗を立て直された古いタイマーが**二重に送る**
      → _finalizeComposition を差し替え、確定ごとに位置を列（commits）に積み、
        頭から順に送る。送るのはタイマー・Enter などの keydown（xterm が
        _finalizeComposition(false) を呼ぶ）・次の compositionstart の前。
        列の最後は、次の変換が始まっていなければ末尾まで切り出す（確定の直後に
        変換せずに入った文字も拾う。xterm と同じ）
   4. 変換しない文字（全角スペースなど。229 の keydown のあと textarea へ直接
      入る）は、keydown 時点との差分を setTimeout(0) で送る。これが確定より後に
      回ると、差分に確定ぶんまで入って**二重に送る**か、その文字が消える
      → 待っている差分（pending）を次の compositionstart の前にその場で取る。
        中身は xterm の _handleAnyTextareaChanges と同じ。これで差分が変換を
        またがないので、xterm が二重送りを避けるために引く _dataAlreadySent は
        3 では使わない（compositionstart で空に戻る）。
        keydown と字が別のタスクで来て、間にタイマーが入ると差分が空のまま
        終わる（**その字が消える**）ので、変わっていなければ次の input まで待つ
   5. xterm は変換の始まりを textarea の末尾（value.length）とみなす。右クリックの
      メニュー用に選択の文字を入れて全選択したまま残っていると、変換はその選択を
      置き換えて頭から入るのに start は古い長さのままで、切り出しが空になり
      **確定した文字が消える**（10/10 の記録: commit 23 5）
      → xterm の compositionstart の後ろで、変換が実際に入る位置に直す
   中の名前（_compositionHelper / _compositionPosition / _isComposing /
   _isSendingComposition / _finalizeComposition / _handleAnyTextareaChanges /
   _compositionView / _coreService）は公開 API ではない。版を上げたらテストの
   IME の項目（tests/ui_ime.py）で確かめること（修正前は 4 件とも落ちる） */
function patchIme() {
  const helper = term._core._compositionHelper;
  const emit = text => { if (text) helper._coreService.triggerDataEvent(text, true); };
  const commits = [];                /* 確定したが送っていない位置。確定の順 */

  /* 1 */
  kbd.addEventListener('input', () => {
    if (helper.isComposing) helper._compositionPosition.end = kbd.value.length;
  });

  /* 2。keep は xterm の blur より先に取り（capture）、戻すのは後（bubble） */
  let keep = '';
  kbd.addEventListener('blur', () => { keep = kbd.value; }, true);
  kbd.addEventListener('blur', () => {
    const waiting = helper.isComposing || commits.length > 0;
    if (waiting && !kbd.value) kbd.value = keep;
  });

  /* 3。送信待ちの間に来た 229 の keydown。xterm はこれを差分の道へ回さず、列の最後を
     末尾まで切り出すときに入る前提でいる。字が切り出しより後に入ると（keydown と
     字は別のタスクで来うる。4 の注）どちらにも拾われず消えるので、切り出した
     あとも 4 の差分で見張る */
  let late = false;
  kbd.addEventListener('keydown', e => {
    if (e.keyCode === 229 && helper._isSendingComposition && !helper.isComposing) late = true;
  }, true);

  function sendCommits() {
    while (commits.length) {
      const {start, end} = commits.shift();
      const last = !commits.length && !helper.isComposing;
      rec('commit', start, end, last ? 'last' : '', taNow());
      emit(kbd.value.substring(start, last ? undefined : end));
    }
    helper._isSendingComposition = false;
    if (late) {
      late = false;
      helper._handleAnyTextareaChanges();
    }
  }

  /* compositionend からは wait=true、変換中・送信待ちの keydown からは false */
  helper._finalizeComposition = function (wait) {
    this._compositionView.classList.remove('active');
    if (this._isComposing) commits.push({...this._compositionPosition});
    this._isComposing = false;
    if (!wait) {
      sendCommits();
      return;
    }
    /* 旗は立てておく。送るまでの 229 の keydown を xterm が別に拾わなくなり、
       その文字は列の最後を末尾まで切り出すときに入る */
    this._isSendingComposition = true;
    setTimeout(sendCommits, 0);
  };

  /* 4。送っていない差分。**高々 1 つ** —— 新しく作る前と変換が始まる前に必ず
     済ませるので、2 つ目が積まれることは無い */
  let pending = null;
  const flushDiff = () => { if (pending) pending(); };

  function sendDiff(old) {
    if (helper._isComposing) return;
    const now = kbd.value;
    const added = now.replace(old, '');
    helper._dataAlreadySent = added;
    if (now.length > old.length) emit(added);
    else if (now.length < old.length) emit('\x7f');
    else if (now !== old) emit(now);
  }

  helper._handleAnyTextareaChanges = function () {
    /* 前の keydown の差分が残っていれば先に済ませる（変わっていなければ何も送らずに
       消える）。残したままだと、次に入った字を前のも今のも差分に数えて二重に送る */
    flushDiff();
    const old = kbd.value;
    const send = () => {
      pending = null;
      sendDiff(old);
    };
    pending = send;
    /* keydown と字が入るのは別のタスクで来うる（IME の 229 は WM_KEYDOWN、字は
       そのあとのメッセージ。CDP でも別の命令）。間にタイマーが入ると差分が空の
       まま終わり、その字が消える —— まだ変わっていなければ次の input まで待つ */
    const tick = () => {
      if (pending !== send) return;                 /* もう済んだか、捨てられた */
      if (kbd.value !== old) send();
      else kbd.addEventListener('input', () => setTimeout(tick, 0), {once: true});
    };
    setTimeout(tick, 0);
  };

  /* 3 と 4。capture なので、同じ要素に付いた xterm の compositionstart
     （start を書き換える）より先に走る。差分は変換をまたいではいけない（またぐと
     確定ぶんまで差分に入り、切り出しと二重に送る）ので、変換の前に済ませ、
     sendCommits が late で作った差分は捨てる（この変換の前の字を見張るもの） */
  kbd.addEventListener('compositionstart', () => {
    flushDiff();
    sendCommits();
    pending = null;
  }, true);

  /* 5 */
  kbd.addEventListener('compositionstart', () => {
    helper._compositionPosition.start = kbd.selectionStart;
  });
}
patchIme();
