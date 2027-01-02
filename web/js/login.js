/* ---- ログイン画面と、端末との切り替え ---- */
async function doLogin() {
  const button = $('b');
  $('er').textContent = '';
  button.disabled = true;
  button.textContent = T('ログイン中…', 'Logging in…');               /* PAM は失敗時に 3 秒近くかかる */
  try {
    const res = await fetch('/?cmd=login&u=' + encodeURIComponent($('u').value),
                            {method: 'POST', body: $('p').value});
    if (res.ok) {
      saveLogin();
      tok = (await res.text()).trim();
      show(false);
      start();
    } else loginFailed(res.status);
  } catch {
    $('er').textContent = T('サーバーにつながりません。', 'Cannot reach the server.');
  } finally {
    button.disabled = false;
    button.textContent = T('ログイン', 'Log in');
  }
}

function loginFailed(status) {
  const tooMany = status === 429;
  if (!tooMany) {
    LS.removeItem('pw');
    $('p').value = '';
  }
  $('er').textContent = tooMany
    ? T('失敗が続いています。1 分ほど待ってください。', 'Too many attempts. Wait a minute.')
    : T('ユーザー名かパスワードが違います。', 'Incorrect username or password.');
  $('p').focus();
}

/* 「Remember」が付いていれば覚え、外れていれば前に覚えたぶんも消す */
function saveLogin() {
  ff = $('ff').value.trim();
  fs = $('fs').value.trim();
  if (!$('rm').checked) {
    forgetLogin();
    return;
  }
  setCookie('u', $('u').value);
  setCookie('f', ff);
  setCookie('s', fs);
  LS.pw = $('p').value;
}
function forgetLogin() {
  for (const name of ['u', 'f', 's']) setCookie(name, '');
  LS.removeItem('pw');
}

$('fg').addEventListener('click', () => {
  forgetLogin();
  ff = fs = '';
  for (const id of ['u', 'p', 'ff', 'fs']) $(id).value = '';
  $('rm').checked = false;
  $('fg').hidden = true;
  $('u').focus();
});
/* <form> にしたので Enter でもボタンでも submit が来る */
$('lg').addEventListener('submit', e => {
  e.preventDefault();
  doLogin();
});

/* ログイン中に閉じたり他所へ行こうとしたら確認を挟む。トークンはメモリに
   しか無いので、戻ってきてもログインからやり直しになる（走らせているコマンドは
   PTY 側で動き続けるが、この画面からは追えなくなる）。文言はブラウザが決めるので
   こちらから渡せるのは「訊くか訊かないか」だけ */
const askBeforeLeave = e => e.preventDefault();
function guard(on) {
  if (on) addEventListener('beforeunload', askBeforeLeave);
  else removeEventListener('beforeunload', askBeforeLeave);
}

/* ログイン画面（true）か端末（false）のどちらかだけを見せる */
function show(login) {
  $('lg').hidden = !login;
  $('t').hidden = login;
  if (!login) return;
  /* 端末に重ねたものは閉じる。残すとログイン画面の上に出たままになる */
  $('fp').close();
  shide();
}
/* why は、使っている途中で戻ってきたときの訳 */
function showLogin(why = '') {
  show(true);
  $('er').textContent = why;
  const user = getCookie('u'), pw = LS.pw || '';
  $('u').value = user;
  $('p').value = pw;
  $('ff').value = ff;
  $('fs').value = fs;
  const saved = !!(user || pw);
  $('rm').checked = saved;
  $('fg').hidden = !saved;                          /* 消すものが無ければ出さない */
  const next = !user ? 'u' : !pw ? 'p' : 'b';       /* 最初の空欄へ */
  $(next).focus();
}

/* 長く放置して戻ると、textarea に blur だけ来て focus が来ないまま、という状態に
   嵌まることがある（画面ロックや、窓を長時間裏へ回したときに起きる）。
   document.activeElement は textarea のままなので打鍵は通るのに、xterm は焦点が
   外れていると思い込んだままで、カーソルは点滅しない中抜きの枠から戻らない。
   term.focus() は textarea.focus() を呼ぶだけで、すでに焦点がある要素に focus() を
   当てても focus イベントは出ない —— だから「もう一度クリックする」では抜けられない。
   端末の要素に focus が付いていないことで見分けて、一度外してから当て直す
   （DOM の描き方の .xterm-rows.xterm-focus は WebGL では無い）。
   ファイラーを開いている間・検索欄にいる間・ログイン画面では触らない */
function refocus() {
  if (!tok || $('fp').open || document.activeElement === $('sq')) return;
  if (document.activeElement === kbd && !term.element.classList.contains('focus')) kbd.blur();
  term.focus();
}
/* 窓が戻ったときと、端末を触ったとき。嵌まった人はまずクリックするので両方見る。
   capture で先に拾って、xterm 自身の mousedown が focus() する前に外しておく */
addEventListener('focus', refocus);
$('t').addEventListener('pointerdown', refocus, true);
