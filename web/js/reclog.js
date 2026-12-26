/* ---- 入力の記録（打った文字が消えたときの切り分け用） ----
   直近 RECN 件の入力イベントと、実際に送ったもの・その返事を覚えておく。
   消えたら Ctrl+Shift+L でクリップボードへ（コンソールなら ptlog()）。
   - data に無い → ブラウザの中（IME の処理）で落ちた
   - data にあり w が 200 → 届いている。消したのは向こうのプログラム
     （Claude Code の Ctrl-C や Esc 2 回は入力欄を空にする）
   メモリにだけ持ち、どこへも送らない。sudo のパスワードなど打ったものは
   そのまま入るので、貼る先には気をつける */
const RECN = 600;
const recs = [];
const rec0 = Date.now();

function rec(...words) {
  recs.push(((Date.now() - rec0) / 1000).toFixed(3) + ' ' + words.join(' '));
  if (recs.length > RECN) recs.shift();
}
const ptlog = () => [navigator.userAgent, ...recs].join('\n');

/* 長すぎる文字列は頭だけ */
const quote = (s, max) => JSON.stringify(s.length > max ? s.slice(0, max) + '…' : s);
const taNow = () => 'ta=' + quote(kbd.value, 30);

for (const type of ['keydown', 'keyup'])
  kbd.addEventListener(type, e => {
    const mods = (e.ctrlKey ? 'C' : '') + (e.shiftKey ? 'S' : '')
               + (e.altKey ? 'A' : '') + (e.isComposing ? 'i' : '');
    rec(type, JSON.stringify(e.key), e.keyCode, mods, taNow());
  }, true);
for (const type of ['compositionstart', 'compositionupdate', 'compositionend'])
  kbd.addEventListener(type, e => rec(type, quote(e.data || '', 30), taNow()), true);
kbd.addEventListener('input', e => rec('input', e.inputType, quote(e.data || '', 30), taNow()), true);
for (const type of ['focus', 'blur'])
  kbd.addEventListener(type, () => rec(type), true);
term.onData(d => rec('data', quote(d, 200)));

/* カーソルが □（中抜きの枠）のまま残り、しばらくして勝手に ■ に戻る（10/14 に
   報告。原因は調べている途中）の切り分け用。
   xterm（WebGL）は描く瞬間に「textarea に焦点があり（_isFocused）、かつ
   document.hasFocus()」なら ■、でなければ □ にする。カーソルの行は点滅か
   その行の出力でしか描き直さないので、点滅が止まっていると □ が次の出力まで残る。
   点滅の係（CursorBlinkStateManager）は blur で止まるほか、オプションを変えるたびと
   代替画面との切り替えのたびに作り直され、その瞬間に焦点が無いと止まったまま生まれる。
   - draw-hollow / draw-solid: □ と ■ が入れ替わって描かれた。そのときの状態
     ta=textarea が activeElement か / xf=xterm の焦点の旗 / has=hasFocus() /
     vis=表示中か / paused=点滅が止まっているか
   - blink-new: 点滅の係を作り直した（paused=1 なら止まったまま生まれた）
   - opt / buffer / window-* / visibility: 作り直しや焦点の変化のきっかけ
   _renderer・_updateModel・_updateCursorBlink・_cursorBlinkStateManager・
   _coreBrowserService は公開 API ではない。WebGL の描き方のときだけ仕掛ける */
function recordCursor() {
  const renderer = term._core._renderService._renderer.value;
  const browser = term._core._coreBrowserService;

  function focusState() {
    const blink = renderer?._cursorBlinkStateManager?.value;
    return [
      'ta=' + Number(document.activeElement === kbd),
      'xf=' + Number(browser._isFocused),
      'has=' + Number(document.hasFocus()),
      'vis=' + document.visibilityState[0],
      'paused=' + (blink ? Number(blink.isPaused) : '-'),
    ].join(' ');
  }

  if (renderer?._updateModel && renderer._updateCursorBlink) {
    let wasHollow;
    const updateModel = renderer._updateModel;
    renderer._updateModel = function (...args) {
      updateModel.apply(this, args);
      if (!this._model.cursor) return;
      const hollow = !browser.isFocused;      /* xterm と同じ判定（同じマイクロタスクの中は使い回し） */
      if (hollow === wasHollow) return;
      wasHollow = hollow;
      rec(hollow ? 'draw-hollow' : 'draw-solid', focusState());
    };
    const updateBlink = renderer._updateCursorBlink;
    renderer._updateCursorBlink = function (...args) {
      updateBlink.apply(this, args);
      rec('blink-new', focusState());
    };
  }
  term._core.optionsService.onOptionChange(name => rec('opt', name));
  term.buffer.onBufferChange(b => rec('buffer', b.type));
  for (const type of ['focus', 'blur'])
    addEventListener(type, () => rec('window-' + type, focusState()));
  document.addEventListener('visibilitychange', () => rec('visibility', focusState()));
}
recordCursor();
