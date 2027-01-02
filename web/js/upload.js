/* ---- アップロード ----
   上げるものは {f:File, d:cwd から見た置き場} の平らな列にしてから送る。
   d が空なら cwd の直下。中身の無いフォルダは f を持たない項として残す
   （それを落とすと、フォルダごと上げたのに空のところだけが黙って消える）*/
const CHUNK = 1048576;             /* wt.h の ULCHUNK と合わせる */

/* ---- 上げるものを集める ---- */

/* readEntries は 1 回に 100 件ほどしか返さない。空が来るまで呼び続けること ——
   1 回で済ませると、大きなフォルダの中身が黙って途中までになる */
async function readDir(entry) {
  const reader = entry.createReader();
  const all = [];
  for (;;) {
    const some = await new Promise((ok, ng) => reader.readEntries(ok, ng));
    if (!some.length) return all;
    all.push(...some);
  }
}
/* entry を辿って out に積む。d はその entry が入るフォルダ（cwd からの相対）*/
async function walk(entry, d, out) {
  if (entry.isFile) {
    const f = await new Promise((ok, ng) => entry.file(ok, ng));
    out.push({f, d});
    return;
  }
  const dir = d ? d + '/' + entry.name : entry.name;
  const children = await readDir(entry);
  if (!children.length) out.push({d: dir});         /* 中身が無くても作る */
  for (const child of children) await walk(child, dir, out);
}
async function fromEntries(entries) {
  const out = [];
  for (const entry of entries) await walk(entry, '', out);
  return out;
}

/* <input webkitdirectory> は webkitRelativePath に「フォルダ/…/名前」を入れてくる。
   ふつうの選択では空なので、そのまま cwd の直下になる */
function fromFiles(files) {
  return Array.from(files, f => {
    const rel = f.webkitRelativePath || '';
    return {f, d: rel.slice(0, Math.max(0, rel.lastIndexOf('/')))};
  });
}

/* entry を取れない相手向けの控えに使う歯止め。dataTransfer.files に入っている
   フォルダは「中身の無い File」なので、そのまま送ると空のファイルが 1 つ出来て
   「Uploaded 1 file(s)」と言ってしまう（直す前がこれだった）。1 バイト読んでみて、
   読めなければフォルダと見なして断る —— 黙っておかしなものを置くより、
   できないと言うほうがいい。中身が 0 バイトのファイルは読めるので誤検知しない */
async function readable(items) {
  for (const {f} of items) {
    try {
      await f.slice(0, 1).arrayBuffer();
    } catch {
      throw new Error(T(
        `「${f.name}」はフォルダです。このブラウザはドラッグしたフォルダを読めません（「フォルダを送る…」を使ってください）`,
        `'${f.name}' is a folder — this browser cannot read dropped folders (use Folder…)`));
    }
  }
  return items;
}

/* ---- 送る ----
   CHUNK ごとに切って送る。off=0 が作り直しで以降は追記なので、途中で切れても
   同じ off から続けられる。中断は 2 段構え —— かたまりの切れ目で見る aborted と、
   送信中の 1 本をその場で切る signal。1 つの AbortController が両方を兼ねる */
let upload = null;                 /* 送っている間だけ AbortController が入る */

const cancelled = label => new Error(
  T('中止しました — ' + label + ' は途中までしか届いていません',
    'Cancelled — ' + label + ' is incomplete on the server'));
const failed = (label, status) =>
  new Error(T('送れませんでした: ', 'Upload failed: ') + label + (status ? ' (' + status + ')' : ''));

/* 1 本送る。だめなら利用者に見せる文を持った Error を投げる */
async function put(url, body, label) {
  const {signal} = upload;
  if (signal.aborted) throw cancelled(label);
  let res;
  try {
    res = await api(url, body, signal);
  } catch {
    throw signal.aborted ? cancelled(label) : failed(label);
  }
  if (!res.ok) throw failed(label, res.status);
}

async function putFile(file, dest, label) {
  const url = '/?cmd=ul' + dest + '&n=' + encodeURIComponent(file.name) + '&off=';
  let pos = 0;
  do {                                              /* 空のファイルも 1 回は送る */
    await put(url + pos, file.slice(pos, pos + CHUNK), label);
    pos += CHUNK;
    fst(label + ' ' + Math.min(100, Math.round(pos / (file.size || 1) * 100)) + '%');
  } while (pos < file.size);
}

/* 全部 home へ送る。touched には最後に触ったものの、いまの一覧に見える名前を入れていく
   （フォルダごとなら、その根っこ） */
async function sendAll(items, home, touched) {
  let files = 0, dirs = 0;
  for (const {f, d} of items) {
    const label = [d, f?.name].filter(Boolean).join('/');
    touched.name = label.split('/')[0];
    const dest = '&p=' + encodeURIComponent(home) + (d ? '&d=' + encodeURIComponent(d) : '');
    if (f) {
      await putFile(f, dest, label);
      files++;
    } else {                                        /* 中身の無いフォルダ。作るだけ */
      await put('/?cmd=md' + dest, undefined, label);
      dirs++;
    }
  }
  /* 作っただけのフォルダも数に入れる。空のフォルダだけを上げたときに
     「Uploaded 0 file(s)」と言うと、何も起きなかったように読める */
  return T(`${files} ファイル` + (dirs ? `と ${dirs} フォルダ` : '') + 'を送りました',
           `Uploaded ${files} file(s)` + (dirs ? ` + ${dirs} folder(s)` : ''));
}

function uploading(on) {
  upload = on ? new AbortController() : null;
  $('fc').hidden = !on;
  $('fu').disabled = $('fd').disabled = on;
}

/* collect() が集めたものを上げて、結果を出す。集めるほうは木を辿るので、読めない
   ものが混じれば投げてくる。数え終わってから送り始めるので、途中まで上げてから
   失敗するより何も起きないほうに倒れる */
async function fup(collect) {
  if (upload) return;                               /* 送っている最中に落とされたぶんは受けない */
  uploading(true);
  const home = cwd;              /* 送っている間に別のフォルダへ移っても、置き場は変えない */
  const touched = {name: ''};
  let msg;
  try {
    const items = await collect().catch(e => {
      throw failed(e.message || T('ドラッグしたものを読めません', 'cannot read what was dropped'));
    });
    msg = await sendAll(items, home, touched);
  } catch (e) {
    msg = e.message;
  }
  uploading(false);
  /* 中断でも、途中まで書けたものを見せる。選択は最後に触ったファイルへ —
     上げたものが目に入るし、中断したなら中途半端に残ったものが分かる */
  await fls(cwd, touched.name);
  fst(msg);                      /* fls が出す件数を上書きするので、必ずこの順で */
}

/* ---- ボタン ---- */
$('fu').addEventListener('click', () => $('fin').click());
$('fd').addEventListener('click', () => $('fdi').click());
$('fc').addEventListener('click', () => upload?.abort());
for (const id of ['fin', 'fdi'])
  $(id).addEventListener('change', e => {
    const items = fromFiles(e.target.files);
    e.target.value = '';
    if (items.length) fup(async () => items);
  });

/* ---- ドロップ ---- */
/* パネルの外に落とすとブラウザがそのファイルを開いてしまい、端末ごと消える */
for (const type of ['dragover', 'drop']) addEventListener(type, e => e.preventDefault());

const panel = $('fp');
panel.addEventListener('dragover', () => panel.classList.add('drag'));
/* 子要素の上を通るたびに dragleave が飛ぶ。パネルの外へ出たときだけ消す */
panel.addEventListener('dragleave', e => {
  if (!panel.contains(e.relatedTarget)) panel.classList.remove('drag');
});
panel.addEventListener('drop', e => {
  panel.classList.remove('drag');
  /* dataTransfer はハンドラを抜けると読めなくなるので、entry の取り出しだけ
     同期でやる。フォルダは files に「中身の無い 1 個の File」として現れるので、
     files だけを見ていると、中身が 1 つも上がらない（それが起きていた）*/
  const entries = Array.from(e.dataTransfer.items, i => i.webkitGetAsEntry?.()).filter(Boolean);
  const files = fromFiles(e.dataTransfer.files);    /* entry を持たない相手向けの控え */
  if (entries.length) fup(() => fromEntries(entries));
  else if (files.length) fup(() => readable(files));
});
