/* ---- 端末を作る ---- */
const THEME = {background: '#000', foreground: '#e0e0e0'};
const term = new Terminal({
  fontSize: 14,
  cursorBlink: true,
  theme: THEME,
  /* 1 マスと数える字の形が 1.5 マスより広ければ横に縮めて 1 マスに収める（WebGL の
     描き方だけ）。**※ や Ⅱ は形が 1.5 マスに届かないので縮まらず、重なったまま**
     （HackGen・Noto で確認。条件はアドオンの内部で変えられない）。幅があいまいな
     記号の本筋は css/fonts.css の wt-amb* */
  rescaleOverlappingGlyphs: true,
  /* 検索の当たりに色を付ける registerDecoration と、文字の幅の差し替えがまだ提案中の API */
  allowProposedApi: true,
  linkHandler: {activate: openLink, hover: linkTip, leave: linkOff, allowNonHttpProtocols: true},
});

const fit = new FitAddon.FitAddon();
term.loadAddon(fit);
term.loadAddon(new WebLinksAddon.WebLinksAddon(openUrl,
  {urlRegex: URLRE, hover: linkTip, leave: linkOff}));
useWcwidth(term);
term.open($('t'));

/* WebGL で描く。使えなければ（GPU が無い・文脈を失った）DOM の描き方のまま。
   テストは SwiftShader で WebGL を、WT_DOM=1 で DOM の描き方を見る */
try {
  const gl = new WebglAddon.WebglAddon();
  gl.onContextLoss(() => gl.dispose());
  term.loadAddon(gl);
} catch {}
/* WebGL は字を一度描いて使い回す。wt-amb* は unicode-range の字が初めて出たときに
   読み込まれるので、その前に描いた形（日本語フォントの全角）を捨てて描き直させる */
document.fonts.addEventListener('loadingdone', () => term.clearTextureAtlas());

fit.fit();
addEventListener('resize', () => fit.fit());

/* 字を描く範囲。上に重ねるもの（画像・検索の枠）はこの中に置く */
const screenBox = $('t').querySelector('.xterm-screen');

/* xterm が打鍵を拾うために置いている裏の textarea。入力の記録・IME・refocus・
   右クリックのメニューが使う */
const kbd = $('t').querySelector('.xterm-helper-textarea');
/* 文章を書く欄ではないと知らせる。Edge は入力欄の横に文章作成の印（青い点）を出し、この欄は
   カーソルに付いて動くので、端末のゲームでは点が画面じゅうを飛び回ってノイズに見えた（2026-12-31） */
kbd.setAttribute('writingsuggestions', 'false');
kbd.setAttribute('spellcheck', 'false');

/* フォントは Terminal を作ったあとでも options で変えられる。
   セルの大きさが変わるので fit してサイズを PTY に伝え直す。
   空なら既定に戻す —— 戻さないと、欄を空にしてログインし直しても前の指定が残る。
   幅があいまいな記号は wt-amb* で半角に描く（どのフォントでも前に付ける） */
const AMB = 'wt-amb1, wt-amb2, wt-amb3, ';
const FONT0 = {f: AMB + term.options.fontFamily, s: term.options.fontSize};
function applyFont() {
  term.options.fontFamily = ff ? AMB + ff : FONT0.f;
  term.options.fontSize = +fs || FONT0.s;
  fit.fit();
}
