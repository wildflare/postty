/* ---- 画像（Sixel と iTerm2 の OSC 1337） ----
   解読と描画は公式のアドオンに任せる。DA1（ESC[c）への返事に「Sixel が使える」が
   入り、大きさの問い合わせ（ESC[14t など）にも答えるようになるので、chafa などは
   自分で気づく */
const images = new ImageAddon.ImageAddon();
term.loadAddon(images);

/* 画像を描く canvas は、最初の画像が来たときに端末全体へ重ねられる。アドオンはそれを
   desynchronized で作るが、環境によっては透明にならず黒く塗られ、下の文字が全部隠れる
   ことがある。普通の透明な canvas を先に作っておく（アドオンの開発版 0.10 も外した）*/
const layer = images._renderer;
layer.insertLayerToDom = () => {
  if (layer.canvas) return;
  const canvas = document.createElement('canvas');
  canvas.className = 'xterm-image-layer';
  canvas.width = layer.dimensions?.css.canvas.width || 0;
  canvas.height = layer.dimensions?.css.canvas.height || 0;
  canvas.style.width = canvas.style.height = '100%';
  screenBox.append(canvas);
  layer.canvas = canvas;
  layer._ctx = canvas.getContext('2d');
};

/* 画面の倍率が 100% でないと、1 マスは 6.4 点のような半端な大きさになる。アプリへは四捨五入した
   大きさ（ESC[16t）を答えるので、半端なまま並べると、分けて送られた絵が右へ行くほどずれ、
   行の間に筋が入る。アドオンには答えたとおりの整数のマスで描かせ、重ねた canvas ごと画面の
   大きさに伸び縮みさせる（上の 100%） */
Object.defineProperty(layer, 'dimensions', {get() {
  const real = layer._renderService?.dimensions;
  if (!real?.css.cell.width) return real;
  const width = Math.round(real.css.cell.width), height = Math.round(real.css.cell.height);
  return {...real, css: {cell: {width, height},
                         canvas: {width: width * term.cols, height: height * term.rows}}};
}});

/* アドオンが読める iTerm2 の画像は `File=…size=N…:base64` だけ。次の 2 つはここで
   その形に直してから渡す。
     - 分割送信（MultipartFile → FilePart… → FileEnd）。いまの imgcat の既定
     - size= の無いもの。iTerm2 では省略できるが、アドオンは黙って捨てる
   _handlers と上の _renderer はアドオンの内部。版を上げたら make uitest（ui_image.py）で確かめる */
const IMGMAX = 28e6;                  /* 溜める base64 の上限。アドオンの上限 20MB ぶん */
let multi = null;                     /* 受信中の分割画像 {head, parts, size} */

function drawImage(head, base64) {
  const data = base64.replace(/[^A-Za-z0-9+/]/g, '');          /* 末尾の = は無くてよい */
  const fields = head.split(';').filter(f => f && !f.startsWith('size='));
  fields.push('size=' + Math.floor(data.length * 3 / 4));
  const codes = Uint32Array.from(new TextEncoder().encode(`File=${fields.join(';')}:${data}`));
  const iip = images._handlers.get('iip');
  iip.start();
  iip.put(codes, 0, codes.length);
  return iip.end(true);               /* Promise なら、描き終わるまで xterm が続きを待つ */
}

/* あとから登録したほうが先に呼ばれる。false を返すとアドオンの処理へ進む */
term.parser.registerOscHandler(1337, data => {
  if (data.startsWith('MultipartFile=')) {
    multi = {head: data.slice(14), parts: [], size: 0};
    return true;
  }
  if (data.startsWith('FilePart=')) {
    if (!multi) return true;
    multi.parts.push(data.slice(9));
    multi.size += data.length - 9;
    if (multi.size > IMGMAX) multi = null;
    return true;
  }
  if (data === 'FileEnd') {
    const done = multi;
    multi = null;
    return done ? drawImage(done.head, done.parts.join('')) : true;
  }
  const colon = data.indexOf(':');
  if (!data.startsWith('File=') || colon < 0) return false;
  const head = data.slice(5, colon);
  return /(^|;)size=\d/.test(head) ? false : drawImage(head, data.slice(colon + 1));
});
