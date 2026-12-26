/* ---- キーを放したことも送る（win32-input-mode） ----
   端末はふつう、キーを放したことを送らない。Windows Terminal には、押す・放すたびに
   ESC [ Vk ; Sc ; Uc ; Kd ; Cs ; Rc _ を送る状態（ESC[?9001h。Kd が 1 なら押した）がある。
   それと同じものを、プログラムが頼んだ間だけ出す（Monocs の BASIC の KEY が使う）。
   置き換えるのは、Ctrl・Alt なしの文字と矢印などだけ。Ctrl-C・Ctrl-V・IME・検索などは
   いつもの道のまま通す（^C がそのまま届くので、プログラムも今までどおり止まる） */
let keyup = false;
const heldKeys = new Map();           /* 押したことを送ったキー: e.code → 放したときに送るもの */
const KEYCH = {Enter: 13, Backspace: 8, Tab: 9, Escape: 27, ArrowLeft: 0, ArrowUp: 0, ArrowRight: 0,
               ArrowDown: 0, Home: 0, End: 0, PageUp: 0, PageDown: 0, Insert: 0, Delete: 0};

function releaseKeys() {
  for (const seq of heldKeys.values()) term.input(seq, false);
  heldKeys.clear();
}

for (const final of ['h', 'l'])
  term.parser.registerCsiHandler({prefix: '?', final}, params => {
    if (!params.includes(9001)) return false;
    keyup = final === 'h';
    heldKeys.clear();
    return params.length === 1;
  });
/* 使えるかの問い合わせ（DECRQM）。1 が使っている、2 が使っていない */
term.parser.registerCsiHandler({prefix: '?', intermediates: '$', final: 'p'}, params => {
  if (params[0] !== 9001) return false;
  term.input(`\x1b[?9001;${keyup ? 1 : 2}$y`, false);
  return true;
});

function keySeq(e, down) {
  const ch = e.key.length === 1 ? e.key.charCodeAt(0) : KEYCH[e.key];
  if (ch === undefined) return '';
  return `\x1b[${e.keyCode};0;${ch};${down};${e.shiftKey ? 16 : 0};1_`;
}

/* xterm の処理（裏の textarea に張ってある）より先に、外側で受ける。keyCode 229 は IME */
term.element.addEventListener('keydown', e => {
  if (!keyup || e.target !== kbd || e.isComposing || e.keyCode === 229
      || e.ctrlKey || e.altKey || e.metaKey) return;
  const seq = keySeq(e, 1);
  if (!seq) return;
  e.preventDefault();
  e.stopPropagation();
  heldKeys.set(e.code, keySeq(e, 0));
  term.input(seq, true);
}, true);
term.element.addEventListener('keyup', e => {
  const seq = heldKeys.get(e.code);
  if (!seq) return;
  heldKeys.delete(e.code);
  e.stopPropagation();
  term.input(seq, false);
}, true);
/* 焦点が外れると、放したことがブラウザから届かない。押したままに見えないように */
kbd.addEventListener('blur', releaseKeys);
