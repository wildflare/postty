/* ---- 端末の中の検索（Ctrl+Shift+F） ----
   WebGL は字を絵で描くので、ブラウザのページ内検索では見つからない（DOM の描き方
   でも見えている行だけ）。search アドオンはバッファを探すので、スクロールして
   見えなくなった履歴（scrollback）まで当たる。Ctrl+F も検索だが、代替画面の間
   （vim・less など）は端末の ^F のまま。
   打つそばから探し、Enter（↓）で下・Shift+Enter（↑）で上、Esc か × で閉じて端末へ
   戻る。**最初は一番下（新しいほう）から上へ**探す —— ログやエラーは新しいものを
   見たいことが多い。アドオンの findPrevious は選択が無ければ末尾から探し、打ち
   足したときは今の当たりの位置を保つ（incremental は要らない） */
const search = new SearchAddon.SearchAddon();
term.loadAddon(search);

/* 灰色だけで示す。アドオンが変えられるのは背景だけで字は白のままなので、白が
   読める暗さの中で明るさに差を付ける（黄色に白は読みにくかった）。ほかの当たりは
   暗い灰色、今いる当たりは明るめの灰色 ＋ 枠（#sh） */
const SACT = '#707070';
const SOPT = {decorations: {
  matchBackground: '#3a3a3a',
  activeMatchBackground: SACT,
  matchOverviewRuler: '#888888',
  activeMatchColorOverviewRuler: '#e0e0e0',
}};
const sq = $('sq');

function sfind(up) {
  if (!sq.value) {
    search.clearDecorations();
    $('sn').textContent = '';
  } else if (up) search.findPrevious(sq.value, SOPT);
  else search.findNext(sq.value, SOPT);
}

/* 今いる当たりの枠。アドオンは今いる当たりを「選択」で示すが、選択の半透明の灰色が
   当たりの色を濁らせて見分けにくい。しかも今いる当たりに付くはずのクラス
   （xterm-find-active-result-decoration）が 0.16 では付かず、CSS で狙えない。
   そこで選択の位置に自前の枠を重ねる。検索欄にいる間は端末に焦点が無いので、
   灰色は selectionInactiveBackground —— 開いている間だけ今いる当たりの色にする
   （透明にすると、WebGL は選択の色で置き換えて描くので当たりが黒く抜ける） */
const sh = document.createElement('div');
sh.id = 'sh';
sh.hidden = true;
screenBox.append(sh);

function shPlace() {
  sh.hidden = true;
  if ($('sr').hidden || !sq.value) return;
  const pos = term.getSelectionPosition();
  if (!pos) return;
  const {start, end} = pos;
  const row = start.y - term.buffer.active.viewportY;
  if (row < 0 || row >= term.rows) return;
  const cellW = sh.parentElement.clientWidth / term.cols;
  const cellH = sh.parentElement.clientHeight / term.rows;
  const cols = (end.y === start.y ? end.x : term.cols) - start.x;    /* 折り返しは 1 行目だけ */
  sh.style.left = start.x * cellW + 'px';
  sh.style.top = row * cellH + 'px';
  sh.style.width = cols * cellW + 'px';
  sh.style.height = cellH + 'px';
  sh.hidden = false;
}
term.onScroll(shPlace);
term.onResize(shPlace);

function sopen() {
  term.options.theme = {...THEME, selectionInactiveBackground: SACT};
  /* 選んでいる語があればそれを探す（当たりはその場所から）。無ければ末尾から */
  const picked = term.getSelection();
  if (picked && !picked.includes('\n')) sq.value = picked;
  else term.clearSelection();
  $('sr').hidden = false;
  sq.focus();
  sq.select();
  sfind(true);
}
/* 欄を消すだけ（ログイン画面へ戻るとき）と、消して端末へ戻るもの */
function shide() {
  $('sr').hidden = true;
  sh.hidden = true;
  $('sn').textContent = '';
  search.clearDecorations();
  term.options.theme = THEME;
}
function sclose() {
  shide();
  term.focus();
}

search.onDidChangeResults(({resultIndex, resultCount}) => {
  /* 当たりが highlightLimit（1000）を超えると resultIndex は -1 で来る */
  const nth = resultIndex < 0 ? '?' : resultIndex + 1;
  $('sn').textContent = !sq.value ? '' : !resultCount ? T('なし', 'No results') : nth + '/' + resultCount;
  shPlace();
});
sq.addEventListener('input', () => sfind(true));
sq.addEventListener('keydown', e => {
  if (e.isComposing) return;                 /* 日本語の変換を確定する Enter では探さない */
  if (e.key !== 'Enter' && e.key !== 'Escape') return;
  e.preventDefault();
  if (e.key === 'Enter') sfind(e.shiftKey);
  else sclose();
});
$('sx').addEventListener('click', sclose);
$('su').addEventListener('click', () => sfind(true));
$('sd').addEventListener('click', () => sfind(false));
/* ↑↓ は押しても焦点を検索欄に残す（続けて打ったり Enter したりできるように） */
for (const id of ['su', 'sd'])
  $(id).addEventListener('mousedown', e => e.preventDefault());
