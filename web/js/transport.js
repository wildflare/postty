/* ---- 上り（打鍵 → cmd=w） ----
   送信中は 1 本だけ。待っている打鍵は次の 1 回にまとめる（順序の入れ替わり防止） */
let q = [], busy = false;
let out = null, count = 0;           /* 送っている 1 本 {n, text} と、その通し番号 */
let typed = 0;                       /* 最後に打った時刻 */

/* 読み込み直すと、前に出した分がもう一度流れてくる。その中の問い合わせ（ESC[c など。
   画像を出す道具がよく使う）に答え直すと、聞いた相手はもう居ないので、返事が
   プロンプトに打ち込まれる。出し直しの間は、端末が作った返事だけを捨てる */
let replay = Boolean(oldSid);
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
  showLogin(out || q.length ? 'Login expired. What you typed will be sent after you log in '
                              + '(reload the page to discard it).'
                            : 'Login expired. Please log in again.');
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
    term.write('\r\n[ this is a new shell — what you typed before logging in was not sent ]\r\n');
  }
  shell = id;
  held = false;
  pump();
}

const RDMAX = 65536;                 /* 1 回の cmd=r で返る上限（wt.h の RDMAX）*/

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

/* 端末が読み終わるまで待つ。待たずに次を取ると、画像や大量の出力で xterm の中に
   溜まり続ける。サーバーはこちらが聞きにいくまでシェルを待たせる（SPEC.md 3 章）*/
const writeAll = body => new Promise(done => term.write(body, done));

function loggedOut() {
  tok = '';
  guard(false);
}

/* 1 本読んで端末に書く。続けるなら true、ここで止まる（ログアウト・シェルが
   終わった）なら false */
async function readOnce(mine) {
  rctl = new AbortController();
  const timer = setTimeout(() => rctl.abort(), RTMO);
  let res, body;
  try {
    res = await api(`/?cmd=r&sid=${sid}&since=${off}`, undefined, rctl.signal);
    if (res.ok) body = await res.bytes();
  } catch (e) {
    /* AbortError は裏へ回った・時間切れ。すぐ聞き直す。それ以外は通信の失敗 */
    if (e.name !== 'AbortError') await nap(1000);
    return true;
  } finally {
    clearTimeout(timer);
  }

  if (res.status === 401) {
    expired(mine);
    return false;
  }
  /* 410 = シェルが終わった。メッセージを出してここで止まる。
     tok を捨てるので打鍵も送られなくなる。sid は作り直しておく —
     そのままだと再読み込みしても死んだセッションを掴んで詰む */
  if (res.status === 410) {
    term.write('\r\n[ logged out — reload the page to start a new session ]\r\n');
    loggedOut();
    setSid(newSid());
    off = 0;
    return false;
  }
  /* 401/410 以外の異常は前段（プロキシなど）が返したもの。本文は HTML の
     エラーページなので、端末に書けばゴミになる。何も触らず、間を置いて同じ
     位置から聞き直す。位置を見失うほうがもっと悪い —— off が 0 に落ちると、
     サーバーがバッファを丸ごと返す（最大 BUFSZ の 256KB） */
  const next = nextOffset(res);
  if (!res.ok || !Number.isFinite(next)) {
    await nap(1000);
    return true;
  }
  if (next - body.length > off) {
    torn = true;
    term.write('\x18');                             /* CAN。読みかけの列を打ち切る */
  }
  off = next;
  const more = body.length >= RDMAX;                /* 上限いっぱいなら出し直しの続きがある */
  if (torn) body = skipTorn(body);
  if (body.length) await writeAll(body);            /* Uint8Array のまま渡せる */
  if (!more) replay = false;
  return true;
}

/* ログイン 1 回につき 1 本。入り直したら、前のぶんはここで終わる */
async function readLoop() {
  const mine = tok;
  do {
    if (document.hidden) await untilVisible();      /* 戻ってくるまで聞かない */
  } while (tok === mine && await readOnce(mine));
}
