/* ---- リンク ----
   2 種類あり、xterm.js の既定のままではどちらも開かない。
   - 文字列としての URL。拾うのはアドオン（web-links）で、入れていないと下線すら出ない
   - OSC 8（ESC]8;;URI BEL 文字列 ESC]8;; BEL）。表示と行き先が別で、Claude Code や
     ls --hyperlink が出す。xterm.js の既定は http(s) なら confirm() を挟み、
     **それ以外（file:// など）はリンクとして扱わずに黙って捨てる**
   file:// はこのサーバー上のパスを指す。ブラウザの手元の PC で開いても無いもの
   なので、ファイラーでその場所を開いて選んでおく（OSC 9993 と同じく、端末に
   流れてきた文字列で起こせるのは一覧の表示まで）。他のスキームは何もしない */

/* 開くのは Ctrl+左クリック（Mac は Cmd）だけ。xterm.js は押した所と離した所が
   同じリンクなら**どのボタンでも**開くので、そのままだと右クリックでも開き、
   リンクの上をドラッグして選ぼうとしても開いてしまう（VS Code や Windows
   Terminal と同じ作法にする）。web-links と OSC 8 の両方がここを通る */
const wantOpen = e => e.button === 0 && (e.ctrlKey || e.metaKey);

/* %E3… を読める形に。壊れた % が混じっていればそのまま返す */
function decoded(text, decode) {
  try { return decode(text); } catch { return text; }
}

function openUrl(e, url) {
  if (wantOpen(e)) window.open(url, '_blank', 'noopener');
}

function openLink(e, url) {
  if (!wantOpen(e)) return;
  const u = URL.parse(url);
  if (u?.protocol === 'http:' || u?.protocol === 'https:') openUrl(e, url);
  else if (u?.protocol === 'file:') openInFiler(decoded(u.pathname, decodeURIComponent));
}

/* ディレクトリかどうかはここでは分からない。親を開いて名前で選ぶ —— 一覧に
   あればファイルでもディレクトリでも選ばれ、Enter で中へ入れる */
function openInFiler(path) {
  const p = path.replace(/\/+$/, '');
  const slash = p.lastIndexOf('/');
  fopen(p.slice(0, slash) || '/', p.slice(slash + 1));
}

/* web-links の既定の正規表現は ASCII 以外を URL の一部として飲み込む。日本語の
   文中だと「https://example.com/にアクセス」「https://example.com/、」まで
   リンクになって 404 へ飛び、「（https://example.com）」は全体が捨てられて
   リンクにすらならない。ASCII 以外の文字で URL を終える（日本語のパスを生のまま
   書いた URL はそこで切れるが、%エンコードされたものは通る）。末尾の * も
   外す —— Markdown の **太字** の閉じが付いてくる */
const URLRE = /https?:[/]{2}[^\s"'!*(){}|\\^<>`\u0080-\uffff]*[^\s"':,.!?*{}|\\^~\[\]`()<>\u0080-\uffff]/;

/* 乗せたら行き先を出す。OSC 8 は表示と行き先が別で、Claude Code の「⧉ 題名」の
   ように URL がどこにも見えないものもある。押す前に確かめられるように。
   開かないスキーム（javascript: など）には出さない —— 出すと押せそうに見える */
const openable = url => /^(https?|file):/i.test(url);

let noticeTimer;                      /* notice を消すタイマー */

function linkTip(e, url) {
  if (!openable(url)) return;
  clearTimeout(noticeTimer);
  const tip = $('lk');
  tip.textContent = decoded(url, decodeURI);
  tip.hidden = false;
  tip.classList.add('u');
  const under = e.clientX < tip.offsetWidth + 40 && e.clientY > innerHeight - tip.offsetHeight - 40;
  tip.classList.toggle('r', under);
}
const linkOff = () => { $('lk').hidden = true; };

/* 左下の同じ場所に、リンクではない短い知らせを 3 秒だけ出す */
function notice(text) {
  const tip = $('lk');
  tip.textContent = text;
  tip.classList.remove('u');
  tip.hidden = false;
  clearTimeout(noticeTimer);        /* 前の知らせのタイマーで早く消えないように */
  noticeTimer = setTimeout(linkOff, 3000);
}
