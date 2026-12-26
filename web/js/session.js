/* ---- このタブの状態（sid・トークン・保存した設定）と、サーバーへの口 ---- */

/* ユーザー名とフォントの指定は cookie に置く。ワーカーが違うとポートが変わり、
   localStorage は別物になってしまうため（cookie はポートを区別しない）*/
function getCookie(name) {
  const m = document.cookie.match('(^|; )pt_' + name + '=([^;]*)');
  return m ? decodeURIComponent(m[2]) : '';
}
function setCookie(name, value) {
  document.cookie = 'pt_' + name + '=' + encodeURIComponent(value)
                  + ';path=/;max-age=31536000;SameSite=Lax';
}
/* パスワードだけ localStorage（LS.pw）。cookie に置くと毎リクエストのヘッダに載り、
   平文で何百回も流れることになる（localStorage はサーバーへ送られない）*/
const LS = localStorage;

const query = new URL(location).searchParams;
if (query.size) history.replaceState(null, '', location.pathname);

/* sid はタブごと。ただしワーカー移動でオリジンが変わると sessionStorage が
   別物になるので、URL で運んで引き継ぐ（渡さないとポート間をさまよう）*/
function newSid() {
  const bytes = crypto.getRandomValues(new Uint8Array(8));
  return Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('');
}
/* このページの番号。cmd=w の通し番号に付ける（読み込み直すと 1 から数え直すので） */
const page = newSid().slice(8);
let sid;
function setSid(id) {
  sid = id;
  sessionStorage.sid = id;
}
/* 前からある sid なら、最初に届くのは前に出した分の出し直し（transport.js の replay）*/
const oldSid = query.get('sid') || sessionStorage.sid;
setSid(oldSid || newSid());

/* トークンはメモリだけに持つ。ページを開くたびログイン画面から始める。
   ?t= で渡された場合だけログインを省く */
let tok = query.get('t') || '';

let ff = getCookie('f'), fs = getCookie('s');      /* フォントの名前と大きさ */
let fcmd = ',files';               /* cfg が返す実際の名前で上書きする */

/* 本文が無いときは body を渡さない。空文字を渡すと fetch が
   Content-Type: text/plain;charset=UTF-8（38B）を足してしまう。
   cmd=r と cmd=z は本文が無いので、そのぶんまるごと減る */
const api = (path, body, signal) =>
  fetch(path, {method: 'POST', headers: {'X-Token': tok}, body, signal});

/* cmd=cfg を読む。この sid を担当するワーカーのポートが違えばそこへ移り、true を返す。
   セッションはワーカーごとに独立しているので、同じ sid は常に同じポートへ行く
   必要がある。ワーカーが 1 つのときサーバーは "-" を返す（どこにも移らない）*/
async function toWorker() {
  try {
    const res = await fetch('/?cmd=cfg&sid=' + sid, {method: 'POST'});
    const [port, host, cmd] = (await res.text()).trim().split(' ');
    if (host) setHost(host);
    if (cmd) {
      fcmd = cmd;
      for (const e of document.querySelectorAll('.fcmd')) e.textContent = cmd;
    }
    if (port && port !== '-' && port !== location.port) {
      location.href = `${location.protocol}//${location.hostname}:${port}${location.pathname}?sid=${sid}`;
      return true;
    }
  } catch {}
  return false;
}
