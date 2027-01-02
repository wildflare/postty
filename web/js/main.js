/* ---- 始まり ---- */
/* 端末を使い始める。ログインのたびに呼ばれるので、ここで
   イベントのハンドラを張らないこと（呼ぶたびに増える） */
function start() {
  guard(true);
  applyFont();
  term.focus();                   /* これが無いと一度クリックするまで打てない */
  term.write(T('[ postty — WebSocket なし — ファイルの一覧は "' + fcmd + '" ]',
               '[ postty — no WebSocket — type "' + fcmd + '" to browse ]') + '\r\n');
  release();                      /* 大きさを知らせ、預かっていた打鍵があれば送る */
  readLoop();
}

toWorker().then(moved => {
  if (moved) return;              /* 移動するならこのページは捨てる */
  if (tok) start();
  else showLogin();
});
