/* ---- 上り（打鍵 → cmd=w） ----
   送信中は 1 本だけ。待っている打鍵は次の 1 回にまとめる（順序の入れ替わり防止） */
let q = [], busy = false;
let out = null, count = 0;           /* 送っている 1 本 {n, text} と、その通し番号 */
let typed = 0;                       /* 最後に打った時刻 */

/* 読み込み直すと、前に出した分がもう一度流れてくる。その中の問い合わせ（ESC[c など。
   画像を出す道具がよく使う）に答え直すと、聞いた相手はもう居ないので、返事が
   プロンプトに打ち込まれる。出し直しの間は、端末が作った返事だけを捨てる */
let replay = Boolean(oldSid), replayEnd = 0;       /* replayEnd は、開いたときの出力の終わり */
const REPLY = /^\x1b(\[[?>]?[\d;]*\$?[cnRtSy]|[P\]])/;
term.onData(d => {
  if ((replay || !tok) && REPLY.test(d)) return;    /* ログインが切れている間も、返事は預からない */
  typed = performance.now();
  q.push(d);
  pump();
});

/* 大きさの通知は 1 回だけ張る。start() の中に置くと、ログインし直すたびに
   ハンドラが増えて cmd=z が二重三重に飛ぶ。
   ログイン前（tok が空）は送らない —— 401 が返るだけ。ログインしたら start() が送り直す。
   返すのはシェルの番号（作り直すたびに変わる）。だめだったら空 */
async function resize() {
  try {
    const res = await api(`/?cmd=z&sid=${sid}&c=${term.cols}&r=${term.rows}`);
    return res.ok ? await res.text() : '';
  } catch {
    return '';
  }
}
term.onResize(() => { if (tok) resize(); });

/* 1 回の cmd=w に載せる上限。サーバーは RDMAX（64KB）を超える本文を 413 で断り、
   pump は 413 を「送り直しても通らない」として捨てる —— 切らずに投げると
   **大きな貼り付けが黙って消える**。
   UTF-8 は 1 単位あたり最悪 3 バイトなので、16384 文字なら必ず収まる */
const WCHUNK = 16384;
/* 1 本の cmd=w を待つ上限。**届かなかったぶんは捨てずに送り直す。** 以前は失敗を
   握り潰しており、接続が裏で死ぬ（PC のスリープ明け・Wi-Fi の瞬断）と
   fetch が TCP のタイムアウトまで数十秒〜数分返らず、その間に打ったぶんが溜まって
   から**まとめて消えていた**。HTTP/2 では上りも下りも 1 本の接続に乗るので、
   死んだ接続に掛かったままだと画面ごと固まって見える —— 時間で切って張り直させる。
   入力を読まないプログラムへ大きく貼ったときも、サーバーが返事を保留するのでここで切れる。
   **送り直しは同じ番号・同じ中身で。** サーバーは番号を見て 1 回しか書かない（term.c の
   handle_write）。続きの打鍵と混ぜて送り直すと、もう書かれていたぶんが二重になる */
const WTMO = 10000;

/* 列から次に送る 1 本ぶんを取り出す。溢れたぶんは先頭へ戻すので順序は保たれる */
function takeChunk() {
  const all = q.join('');
  q = [];
  if (all.length <= WCHUNK) return all;
  /* 切れ目がサロゲートペアの途中に来たら 1 つ手前へ —— 片割れだけを送ると、
     fetch が UTF-8 に直すときに U+FFFD へ潰す（絵文字が化ける）*/
  const c = all.charCodeAt(WCHUNK - 1);
  const splitsPair = c >= 0xD800 && c <= 0xDBFF;
  const cut = splitsPair ? WCHUNK - 1 : WCHUNK;
  q.unshift(all.slice(cut));
  return all.slice(0, cut);
}

/* 1 本送って、応答の番号を返す（返事が無ければ 0） */
async function sendChunk({n, text}) {
  try {
    const res = await api(`/?cmd=w&sid=${sid}&n=${page}.${n}`, text, AbortSignal.timeout(WTMO));
    rec('w', res.status, text.length);
    return res.status;
  } catch (e) {
    rec('w', e.name, text.length);
    return 0;
  }
}

/* 410（シェルが終わった）と 413 は、送り直しても通らないので捨てる。401 はログインが
   切れただけなので、捨てずに預かる（expired）。それ以外（通信の失敗・時間切れ・前段の
   502/504・保留が残っているときの 503）は、間を置いて送り直す */
async function pump() {
  if (busy) return;
  busy = true;
  while ((out || q.length) && tok && !held) {
    if (!out) out = {n: ++count, text: takeChunk()};
    const mine = tok;
    const status = await sendChunk(out);
    if ([200, 410, 413].includes(status)) out = null;
    else if (status === 401) expired(mine);
    else await nap(1000);
  }
  busy = false;
}

/* ---- ログインが切れたとき ----
   打ってあったぶんは q と out に残したままログイン画面を出し、入り直したら start() が送る。
   送るのは**シェルが前と同じときだけ** —— サーバーを入れ替えると、同じ sid でも中身は
   新しいシェルになる。前のプログラムに宛てて打った y や Enter を、そこで動かさない */
let held = false;                    /* 打鍵を預かっている。start() が片を付けるまで送らない */
let shell = '';                      /* 話しているシェルの番号 */

/* mine は、断られた要求に付けたトークン。もう入り直していれば、古い返事なので何もしない。
   打っている最中なら、手が止まるまで（最長 5 秒）画面を替えない。すぐ替えると、続きの
   文字はログイン画面のボタンに向かって打たれて消える */
async function expired(mine) {
  if (tok !== mine) return;
  loggedOut();
  held = true;
  rctl?.abort();
  const limit = performance.now() + 5000;
  while (performance.now() < Math.min(typed + 800, limit)) await nap(100);
  showLogin(out || q.length
    ? T('ログインが切れました。打った文字は、入り直すと送られます（捨てるなら、ページを再読み込み）。',
        'Login expired. What you typed will be sent after you log in '
        + '(reload the page to discard it).')
    : T('ログインが切れました。もう一度ログインしてください。',
        'Login expired. Please log in again.'));
}

/* 預かったぶんに片を付けて、送り始める。シェルの番号が分かるまでは送らない */
async function release() {
  const mine = tok;
  let id;
  while (!(id = await resize()) && tok === mine) await nap(1000);
  if (tok !== mine) return;          /* その間にまた切れた・シェルが終わった */
  if (held && (out || q.length) && id !== shell) {
    q = [];
    out = null;
    term.write('\r\n' + T('[ 新しいシェルです — ログインし直す前に打った文字は送っていません ]',
                          '[ this is a new shell — what you typed before logging in was not sent ]') + '\r\n');
  }
  shell = id;
  held = false;
  pump();
}

/* ---- 下り（cmd=r → 画面） ----
   since= で続きの位置を伝える。応答の X-Offset が次の位置 */
let off = 0;

/* 裏に回ったタブは保留を手放す。**ブラウザは HTTP/1.1 の接続を 1 オリジンあたり
   6 本までしか張らない**（タブをまたいで共有）。cmd=r は最大 POLLSEC 秒つかんだまま
   なので、同じサーバーのタブが 6 枚あると 6 本とも保留で埋まり、見ているタブの
   cmd=w がブラウザの中で待たされる —— 打鍵が数十秒遅れてまとめて出る。
   見えていないタブの画面は誰も見ないので、戻ってきたら since= で続きを取れば済む
   （裏にいる間に BUFSZ を超えて出たぶんは、溢れたときと同じく最古から返る）。
   HTTP/2（nginx で TLS を終端する）なら 1 本に束ねられるのでこの上限は無い */
let rctl = null, wake = null;
document.addEventListener('visibilitychange', () => {
  if (document.hidden) rctl?.abort();
  else wake?.();
});
const untilVisible = () => new Promise(done => { wake = done; });

/* 保留は最大 POLLSEC（45）秒で空が返るので、それより長く何も来なければ接続が
   死んでいる。切って張り直す（abort は AbortError なので間を置かずに聞き直す）*/
const RTMO = 60000;

/* 応答の X-Offset。無い・数でないなら NaN。
   **headers.get は無いヘッダに null を返し、+null は NaN ではなく 0 になる。**
   0 は正しい位置と見分けが付かないので、数に直す前に「空でない」ことを見ること ——
   ヘッダを削るプロキシが 200 を返した瞬間に、off が 0 へ落ちて全再送が起きる */
function nextOffset(res) {
  const xo = res.headers.get('X-Offset');
  return xo ? Number(xo) : NaN;
}

/* 位置が飛んだ（溢れた・再読み込みした）とき、続きが画像の途中から始まることがある。
   そのまま書くと base64 や Sixel の残りが何万字も文字として出るので、終わりの
   印（BEL か ESC \）まで捨てる。画像の中身に制御文字は無いので、最初の制御文字が
   その印なら途中だったと分かる。印でなければ普通の文字なので何も捨てない */
let torn = false;
function skipTorn(body) {
  const i = body.findIndex(c => c < 0x20);
  if (i < 0) return body.subarray(body.length);     /* まだ途中。次の応答でも続ける */
  torn = false;
  if (body[i] === 0x07) return body.subarray(i + 1);
  const st = body[i] === 0x1b && (i + 1 === body.length || body[i + 1] === 0x5c);
  return st ? body.subarray(i) : body;
}

/* 端末が読み終わるまで待つ。待たずに取り続けると、画像や大量の出力で xterm の中に
   溜まり続ける。サーバーはこちらが受け取るまでシェルを待たせる（SPEC.md 3 章）*/
const writeAll = body => new Promise(done => term.write(body, done));
let written = Promise.resolve();

function loggedOut() {
  tok = '';
  guard(false);
}

/* 頼んであるのにまだ端末へ書いていないぶんが、これより少なくなったら次を頼む。1 往復（数 ms）の
   あいだ回線が空かないだけあればよい。早すぎると、2 本が回線を分け合って、いま要るほうが遅れる。
   端末が読み終わらない間は減らないので、ためすぎることもない */
const AHEAD = 65536;
let moved = () => {};                /* off が進んだ・take が終わったときに呼ぶ（readLoop が待つ）*/

/* 返事の本文を、届いたぶんから端末に書く。before は前の返事の take（順番を守る）。
   最後まで書いたら true。途中で切れた・前のぶんが
   切れていたら false（off は書けたところまで進んでいるので、続きから頼み直せる）*/
async function take(res, next, before, mine) {
  const from = Number(res.headers.get('X-From'));  /* 溢れて飛んだときだけ付く */
  const reader = res.body?.getReader();
  try {
    if (!await before) {
      reader?.cancel().catch(() => {});
      return false;
    }
    if (from) {
      torn = true;
      off = from;
      term.write('\x18');                           /* CAN。読みかけの列を打ち切る */
    }
    for (let part; reader && !(part = await reader.read()).done;) {
      await written;                                /* 前のぶんを端末が読み終わるまで */
      if (tok !== mine) return false;               /* 待つ間にログアウト・入り直した。続きは新しいほうが取る */
      off += part.value.length;
      const body = torn ? skipTorn(part.value) : part.value;
      if (body.length) written = writeAll(body);    /* Uint8Array のまま渡せる */
      moved();
    }
  } catch {
    return false;
  }
  if (tok !== mine) return false;
  off = next;                                       /* サーバーが入れ替わって番号が戻ったときも、ここで合う */
  if (replay) {
    const end = Number(res.headers.get('X-End'));   /* 続きがあるときだけ付く */
    replayEnd ||= end || next;
    if (!end || next >= replayEnd) {
      await written;                                /* 出し直しの中の問い合わせに答え終わってから */
      replay = false;
    }
  }
  return true;
}

/* ログイン 1 回につき 1 本。入り直したら、前のぶんはここで終わる。

   **次を頼むのは、前の返事の本文が届き終わる少し前**（ヘッダの X-Offset で続きの位置が分かる）。
   終わりまで待つと 1 往復ごとに回線が空き、端末のゲーム（1 コマ 250KB ほど）が ssh より遅く、
   コマの間隔もばらついた（SPEC.md 3 章）*/
async function readLoop() {
  const mine = tok;
  let at = off;                                     /* 次に頼む位置。off は端末へ書いた位置 */
  let last = Promise.resolve(true);                 /* 前の返事の take */
  /* 頼んであるぶんを書き終えるまで待つ。途中で切れていたら、書けたところから頼み直す */
  const settle = async () => {
    const ok = await last;
    last = Promise.resolve(true);
    if (!ok) at = off;
    return ok;
  };
  while (tok === mine) {
    if (document.hidden) {
      await untilVisible();                         /* 戻ってくるまで聞かない */
      continue;
    }
    const ctl = rctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), RTMO);
    let res;
    try {
      res = await api(`/?cmd=r&sid=${sid}&since=${at}&got=${off}`, undefined, ctl.signal);
    } catch (e) {
      /* AbortError は裏へ回った・時間切れ。すぐ聞き直す。それ以外は通信の失敗 */
      clearTimeout(timer);
      if (e.name !== 'AbortError') await nap(1000);
      await settle();
      continue;
    }
    const next = nextOffset(res);
    if (res.ok && Number.isFinite(next)) {
      at = next;
      let ended = false;
      last = take(res, next, last, mine).finally(() => {
        clearTimeout(timer);
        ended = true;
        moved();
      });
      while (!ended && at - off > AHEAD) await new Promise(done => { moved = done; });
      if (ended) await settle();                    /* 切れていたら、位置を戻してから続きを頼む */
      continue;
    }
    clearTimeout(timer);
    if (!await settle()) continue;                  /* 前のぶんが先。取り直してから、もう一度聞く */
    if (tok !== mine) return;
    if (res.status === 401) {
      expired(mine);
      return;
    }
    /* 410 = シェルが終わった。メッセージを出してここで止まる。
       tok を捨てるので打鍵も送られなくなる。sid は作り直しておく —
       そのままだと再読み込みしても死んだセッションを掴んで詰む */
    if (res.status === 410) {
      term.write('\r\n' + T('[ 終わりました — 再読み込みすると、新しく始まります ]',
                            '[ logged out — reload the page to start a new session ]') + '\r\n');
      loggedOut();
      setSid(newSid());
      off = 0;
      return;
    }
    /* 401/410 以外の異常は前段（プロキシなど）が返したもの。本文は HTML の
       エラーページなので、端末に書けばゴミになる。何も触らず、間を置いて同じ
       位置から聞き直す。位置を見失うほうがもっと悪い —— off が 0 に落ちると、
       サーバーがバッファを丸ごと返す（最大 BUFSZ） */
    await nap(1000);
  }
}
