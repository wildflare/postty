/* ---- キー操作（Ctrl-C / Ctrl-V / Ctrl-F）とクリップボード ---- */

/* navigator.clipboard は secure context にしか生えない。このサーバーは平文 HTTP
   なので、nginx で TLS を終端していなければ無い。隠した textarea に入れて
   execCommand('copy') に落とす —— 古い道だが、平文で通るのはこれだけ */
function copyText(text) {
  if (!text) return;
  if (navigator.clipboard && isSecureContext)
    navigator.clipboard.writeText(text).catch(() => copyRaw(text));
  else copyRaw(text);
}
function copyRaw(text) {
  /* select() は焦点を奪うので、元の場所（端末・検索欄・ファイラー）へ戻す。
     端末へ決め打ちで戻すと、検索欄やファイラーにいる間に OSC 52 が来たとき
     焦点を端末に取られる */
  const back = document.activeElement;
  const ta = document.createElement('textarea');
  ta.value = text;
  ta.style.cssText = 'position:fixed;top:-9999px;opacity:0';
  /* モーダルを開いている間、その外の要素は選べない（inert）。中に置く */
  const home = $('fp').open ? $('fp') : document.body;
  home.append(ta);
  ta.select();
  try { document.execCommand('copy'); } catch {}
  ta.remove();
  if (back && back !== document.body) back.focus();
}

/* 修飾キー単独では選択を消さない。Shift+ドラッグや Ctrl-C の途中で
   消えてしまう（Process は IME 変換中の keydown）*/
const MODK = new Set(['Shift', 'Control', 'Alt', 'Meta', 'CapsLock', 'AltGraph', 'Dead', 'Process']);

/* xterm の既定は Ctrl-C がいつでも ^C（SIGINT）、Ctrl-V が ^V（次の 1 文字を
   リテラルにする）で、コピーと貼り付けはブラウザ任せ。Windows から
   来た人はコピーのつもりで走っているコマンドを落としてしまうので、PowerShell と
   同じにする —— 選択があれば Ctrl-C はコピー、無ければ従来どおり ^C。Ctrl-V は
   貼り付けで、^V は送らない —— これで ^V を打つ手段は無くなる（Ctrl-Q は ixon が
   START として食うので代わりにならない）。要るなら stty lnext で別のキーへ移す。

   戻り値が false だと xterm は何もせず preventDefault もしない。ブラウザ既定の
   貼り付けがそのまま走り、xterm の paste ハンドラが端末へ流す */
function onKey(e) {
  if (e.type !== 'keydown') return true;            /* keypress・keyup でも呼ばれる */
  const ctrl = e.ctrlKey && !e.altKey && !e.metaKey;

  /* Ctrl+Shift+L: 入力の記録（reclog.js）をクリップボードへ。端末には何も送らない */
  if (ctrl && e.shiftKey && e.code === 'KeyL') {
    e.preventDefault();
    copyText(ptlog());
    notice(T('入力の記録をコピーしました（' + recs.length + ' 件）',
             'Input log copied (' + recs.length + ' events)'));
    return false;
  }
  /* 検索欄。Ctrl+Shift+F はいつでも。Ctrl+F は代替画面（vim・less・htop など全画面の
     プログラム）の間だけ ^F として渡す —— vim と less では 1 画面先へ進むキー */
  if (ctrl && e.code === 'KeyF' && (e.shiftKey || term.buffer.active.type === 'normal')) {
    e.preventDefault();
    sopen();
    return false;
  }

  const letter = ctrl && !e.shiftKey ? (e.key || '').toLowerCase() : '';
  const copy = letter === 'c' && term.hasSelection();
  if (copy) {
    copyText(term.getSelection());
    rec('copy');
  }
  /* 打鍵したら選択は消す。コピーの直後もここを通るので、続けて Ctrl-C を押せば
     今度は ^C が飛ぶ。**古い選択が残ったままだと次の Ctrl-C もコピーになり、
     ^C を送れない** —— 画面が描き変わり続けるエディタの中では、選択を張ったことを
     忘れたまま押すので、これが無いと止められなくなる */
  if (!MODK.has(e.key) && term.hasSelection()) term.clearSelection();
  return !copy && letter !== 'v';
}
term.attachCustomKeyEventHandler(onKey);

/* 右クリック —— 選択があればブラウザのメニューを出し、その「コピー」で写す。
   xterm.js は contextmenu で裏の textarea をマウスの下へ移し、選択の文字を入れて
   全選択する（メニューの「コピー」はそれを写す）。だが
   (1) マウスを取るアプリ（miniedit・vim の mouse=a など）の中では、その前の
       mousedown で右クリックをアプリへ送り、**それを打鍵とみなして選択を消す**
       （6.0.0 の CoreMouseService が triggerDataEvent(…, true) で送る）
   (2) WebGL では、移す前の canvas がメニューの先になり、画像のメニューが出る
   だから同じ支度を mousedown（capture）で先に済ませ、xterm にもアプリにも渡さない。
   選択が無ければ何もしない —— アプリへ送るのも従来どおり */
term.element.addEventListener('mousedown', e => {
  if (e.button !== 2 || !term.hasSelection()) return;
  e.stopImmediatePropagation();
  const screen = screenBox.getBoundingClientRect();
  Object.assign(kbd.style, {
    width: '20px', height: '20px', zIndex: '1000',
    left: (e.clientX - screen.left - 10) + 'px',
    top: (e.clientY - screen.top - 10) + 'px',
  });
  kbd.value = term.getSelection();
  kbd.focus();
  kbd.select();
  rec('rmenu');
}, true);

/* 選択が無いまま、マウスを取るアプリ（miniedit など）の中で右クリックしたら、
   ブラウザのメニューは出さない。右クリックはアプリへ送っているので、アプリが
   自分のメニュー（miniedit の切り取り・コピー・貼り付け）を出す。止めないと
   その上にブラウザのメニューが重なる（選択が無いので「コピー」も使えない）。
   アプリがマウスを取っていなければ従来どおりブラウザのメニュー */
term.element.addEventListener('contextmenu', e => {
  if (term.hasSelection() || term.modes.mouseTrackingMode === 'none') return;
  e.preventDefault();
  e.stopImmediatePropagation();
  rec('amenu');
}, true);

/* メニューの「コピー」で写したら、Ctrl-C と同じく選択を解き、textarea も空に戻す。
   残すと全選択のままの文字が次の入力に混ざる（日本語の確定は IME の 5 で守るが、
   変換しない文字は差分で送るので、置き換わったぶんを ^? と読み違える） */
kbd.addEventListener('copy', () => setTimeout(() => {
  kbd.value = '';
  term.clearSelection();
  rec('mcopy');
}, 0));
/* メニューを閉じただけ（コピーしない）なら、次の打鍵の前に空に戻す。xterm の
   keydown（textarea の capture）より先に走るよう、親の capture で拾う */
term.element.addEventListener('keydown', e => {
  const selected = kbd.selectionStart !== kbd.selectionEnd;
  if (e.target === kbd && selected && !e.isComposing) kbd.value = '';
}, true);

/* 貼り付けは xterm の paste ハンドラが端末へ流す。ブラウザ既定の動作まで
   通すと、同じ文字列が裏の textarea（xterm が打鍵を拾うために置いている）に
   残る —— xterm はそこを空に保つ前提で読むので、こちらで既定だけ止める。
   capture で拾うので xterm より先に走る（preventDefault しても、あちらの
   ハンドラは clipboardData を読んで送る）*/
$('t').addEventListener('paste', e => e.preventDefault(), true);

/* OSC 52 —— アプリが「これをクリップボードへ入れてくれ」と言ってくる。自前で
   コピーを持つ TUI（miniedit など）はこれしか手段が無い。**xterm.js は 52 を
   実装していない**ので、こちらで受けないと黙って捨てられる（画面には何も出ない
   ぶん、アプリ側からは原因が見えない）。中身は <選択先>;<base64>。
   **読み出し要求（base64 が "?"）には答えない。** 応じると、端末に流れてきた
   文字列だけでクリップボードの中身を盗める —— xterm も VTE も既定で禁じている */
term.parser.registerOscHandler(52, data => {
  const semi = data.indexOf(';');
  const b64 = data.slice(semi + 1);
  if (semi < 0 || b64 === '?') return true;
  try {
    const bytes = Uint8Array.from(atob(b64), c => c.charCodeAt(0));
    copyText(new TextDecoder().decode(bytes));
  } catch {}                                        /* 壊れた base64 は捨てる */
  return true;
});
