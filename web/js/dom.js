/* ---- どこからも使う小物 ---- */
const $ = id => document.getElementById(id);
const nap = ms => new Promise(done => setTimeout(done, ms));

/* まず自分が知っている値を入れておく。cmd=cfg が返ったらホスト名だけ上書きする。
   タブのタイトルにも出す —— サーバーを何台か開いたとき、どれがどれか分かるように */
function setHost(name) {
  $('host').textContent = name;
  document.title = name + ' — postty';
}
setHost(location.hostname);
$('addr').textContent = location.origin + location.pathname;

/* 「平文です」の注意は平文のときだけ。nginx で TLS を終端していれば嘘になる */
if (location.protocol === 'https:')
  for (const e of document.querySelectorAll('.pl')) e.hidden = true;
