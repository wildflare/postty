/* ---- ファイラー（一覧とキー操作） ----
   一覧はセッションに紐付かないので sid は要らない。認証だけ通す */
let cwd = '', updir = '';          /* いま居る場所と、その親（"/" なら空 = 上は無い） */
let rows = [], sel = -1;           /* 一覧の行と、キーボードで選んでいる位置 */

const fst = text => { $('fst').textContent = text; };
const join = (dir, name) => dir === '/' ? '/' + name : dir + '/' + name;
const base = path => path.slice(path.lastIndexOf('/') + 1);

function fsz(n) {
  if (n < 1024) return n + ' B';
  if (n < 1024 ** 2) return (n / 1024).toFixed(1) + ' K';
  if (n < 1024 ** 3) return (n / 1024 ** 2).toFixed(1) + ' M';
  return (n / 1024 ** 3).toFixed(2) + ' G';
}
function fdt(mtime) {
  if (!mtime) return '';
  const d = new Date(mtime * 1000);
  const two = n => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}`
       + ` ${two(d.getHours())}:${two(d.getMinutes())}`;
}

/* キーボードの選択。hover と混ざらないよう別のクラスにしてある */
function mark(i, block = 'nearest') {
  rows[sel]?.classList.remove('on');
  sel = i;
  rows[sel]?.classList.add('on');
  rows[sel]?.scrollIntoView({block});
}

/* fetch で受けて Blob にすると中身が丸ごとブラウザのメモリに載る。素のリンクに
   してディスクへ直接流させる。そのぶんトークンはヘッダに置けないので ?t= で運ぶ。
   リンクなので、いったん始まればページを閉じてもブラウザ側で落ち切る */
function dlink(cmd, path, name, title) {
  const a = document.createElement('a');
  a.className = 'dl';
  a.textContent = '↓';
  a.href = `/?cmd=${cmd}&p=${encodeURIComponent(path)}&t=${encodeURIComponent(tok)}`;
  a.download = name;
  a.title = title;
  return a;
}

/* ファイル名は任意の文字列なので、innerHTML に混ぜず要素で組む */
function span(cls, text) {
  const e = document.createElement('span');
  e.className = cls;
  e.textContent = text;
  return e;
}

/* 行には「Enter で何をするか」（act）と「ダウンロードのリンク」（dl）を持たせる。
   こうしておくとマウスとキーボードで別々の実装を持たなくて済む。
   name は上へ戻ったとき・上げたあとに、選択を戻すための目印 */
function addRow({name, dir, cells, dl, act}) {
  const r = document.createElement('div');
  r.className = dir ? 'row dir' : 'row';
  r.name = name;
  r.dl = dl;
  r.act = act;
  r.append(...cells);
  if (dl) r.append(dl);
  r.addEventListener('click', e => {
    if (e.target.closest('.dl')) return;            /* ↓ はリンク自身に任せる */
    mark(rows.indexOf(r));
    if (dir) act();                      /* ファイルは選ぶだけ。誤ダウンロード防止 */
  });
  rows.push(r);
  $('flist').append(r);
}

function addUpRow(path, up) {
  addRow({name: '', dir: true, dl: null,
          cells: [span('nm', '‹ ..')],
          act: () => fls(up, base(path))});
}

function addDirRow(path, name) {
  /* フォルダは zip にして流す。中身の総量は事前に分からないので
     Content-Length が付かず、ブラウザの進捗は「サイズ不明」のまま進む */
  addRow({name, dir: true,
          dl: dlink('dz', path, name + '.zip', T('.zip でダウンロード', 'Download as .zip')),
          cells: [span('nm', '\u{1F4C1} ' + name), span('sz', '—'), span('dt', '')],
          act: () => fls(path)});
}

function addFileRow(path, name, size, mtime) {
  const dl = dlink('dl', path, name, T('ダウンロード', 'Download'));
  addRow({name, dir: false, dl,
          cells: [span('nm', '\u{1F4C4} ' + name), span('sz', fsz(size)), span('dt', fdt(mtime))],
          act: () => dl.click()});
}

/* 一覧を取って描く。path が空ならホーム。want を渡すと、その名前の行を選んだ状態で
   描く。上へ戻ったときに、いま出てきたフォルダへ選択を返すために要る（先頭に戻ると
   辿り直しになる）*/
async function fls(path, want) {
  try {
    const res = await api('/?cmd=ls' + (path ? '&p=' + encodeURIComponent(path) : ''));
    if (res.ok) showList(await res.json(), want);
    else fst(res.status === 401 ? T('ログインが切れました。', 'Session expired.')
             : T('開けません', 'Cannot open') + ' (' + res.status + ')');
  } catch {
    fst(T('サーバーにつながりません。', 'Cannot reach the server.'));
  }
}

function showList(list, want) {
  cwd = list.path;
  updir = list.path === list.up ? '' : list.up;     /* "/" の親は "/" なので上へは出さない */
  rows = [];
  sel = -1;
  $('flist').replaceChildren();
  if (updir) addUpRow(cwd, updir);
  for (const {n, d, s, m} of list.e) {
    const path = join(list.path, n);
    if (d) addDirRow(path, n);
    else addFileRow(path, n, s, m);
  }
  $('flist').scrollTop = 0;
  const i = want ? rows.findIndex(r => r.name === want) : -1;
  if (i > 0) mark(i, 'center');
  else mark(0);
  /* パスの表示は一覧を組み終えてから。先に出すと、一瞬だけ「新しいパス＋
     古い一覧」になる（見た目の問題であると同時に、テストの待ち条件も狂う）*/
  $('fpp').textContent = list.path;
  fst(T(list.e.length + ' 件' + (list.more ? '（多いので途中まで）' : ''),
        list.e.length + ' items' + (list.more ? ' (truncated)' : '')));
}

/* 開く経路はこれだけ。シェルの `,files` が OSC 9993 にパスを載せて吐くので、
   それを拾ってパネルを出す（対になっているのは src/shell.c の shell_exec）。
   キーを 1 つも潰さずに済み、シェルの現在地をそのまま受け取れる。
   運ぶのはパスだけで、この経路でファイルの中身が出入りすることは無い —
   端末に流れてきた文字列で開けるのは「一覧の表示」までと決めておく */
term.parser.registerOscHandler(9993, path => {
  fopen(path);
  return true;
});
function fopen(path, want) {
  if (!$('fp').open) $('fp').showModal();
  fls(path, want);
}
/* 閉じるのは Esc・背景・× のどれもブラウザがやり、最後にここへ来る */
$('fp').addEventListener('close', () => term.focus());

/* 選択を動かすだけのキーなら移動先。違えば undefined */
function moveTarget(key) {
  switch (key) {
    case 'ArrowDown': return sel + 1;
    case 'ArrowUp':   return sel - 1;
    case 'PageDown':  return sel + 10;
    case 'PageUp':    return sel - 10;
    case 'Home':      return 0;
    case 'End':       return rows.length - 1;
  }
}

/* 一覧のキー操作。知っているキーなら true（既定の動作を止める） */
function filerKey(e) {
  const row = rows[sel];
  const to = moveTarget(e.key);
  if (to !== undefined) {
    if (rows.length) mark(Math.max(0, Math.min(rows.length - 1, to)));
    return true;
  }
  switch (e.key) {
    case 'Enter':
      if (e.shiftKey) row?.dl?.click();             /* ⇧Enter は必ず落とす */
      else row?.act();
      return true;
    case 'Backspace':
    case 'ArrowLeft':
      if (updir) fls(updir, base(cwd));
      return true;
    case 'ArrowRight':
      if (row?.classList.contains('dir')) row.act();
      return true;
  }
  return false;                                     /* 知らないキーは素通し */
}
/* 開いている間だけ効くので、端末のキーは奪わない。window で受けるのは、パネルの中の
   余白を押すと焦点が body へ抜けることがあるため */
addEventListener('keydown', e => {
  if (!$('fp').open || e.target.tagName === 'BUTTON') return;    /* Upload… の Enter を邪魔しない */
  if (filerKey(e)) e.preventDefault();
});
