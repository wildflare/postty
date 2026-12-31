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

/* Sixel の縦の引き伸ばし（"縦;横;幅;高さ の、縦が横の 2 倍以上）。アドオンは読むだけで使わない。
   Windows Terminal と同じように、1 点を縦に並べて出す。端末のゲーム（Monocs の quake など）は、これが
   使える端末へは縦の点を減らして送るので、1 枚の量が半分ほどになる。
   幅と高さは出したときの点の数。それより下まで帯が続けば、カーソルもそこまで下がる（ゲームが
   引き伸ばせるかを調べるのに使う）。sixel._dec などはアドオンの内部 */
const sixel = images._handlers.get('sixel');
let bands = 0;                        /* 送られてきた改行（-）の数 */
const sixelPut = sixel.put.bind(sixel), sixelHook = sixel.hook.bind(sixel), sixelEnd = sixel.unhook.bind(sixel);
sixel.hook = params => { bands = 0; sixelHook(params); };
sixel.put = (data, start, end) => {
  for (let i = start; i < end; i++) if (data[i] === 45) bands++;
  sixelPut(data, start, end);
};
sixel.unhook = ok => {
  const dec = sixel._dec, tall = dec ? Math.floor(dec._states[4] / (dec._states[5] || 1)) : 1;
  if (!ok || sixel._aborted || !(tall > 1) || !dec.width || !dec.height) return sixelEnd(ok);
  const w = dec.width, h = Math.max(dec.height, bands * 6 * tall);
  if (w * h > images._opts.pixelLimit) return true;
  const rows = Math.min(dec.height, Math.ceil(h / tall));       /* 送られた点の行 */
  const small = document.createElement('canvas'), big = document.createElement('canvas');
  small.width = big.width = w; small.height = rows; big.height = h;
  small.getContext('2d').putImageData(new ImageData(dec.data8.slice(0, w * rows * 4), w, rows), 0, 0);
  const g = big.getContext('2d');
  g.imageSmoothingEnabled = false;
  g.drawImage(small, 0, 0, w, rows * tall);
  if (dec.memoryUsage > 4194304) dec.release();                 /* アドオンと同じ */
  store.addImage(big);
  return true;
};

/* アドオンは、絵が少しでも掛かったマスを丸ごと新しい絵に替える。マスの途中で終わる絵を重ねると、
   そのマスの残りにあった前の絵が消えて筋になる（引き伸ばした絵の高さは 2 点刻みなので、マスの高さが
   奇数だと必ずはみ出す）。Windows Terminal と同じに見えるよう、端のマスには前の絵を敷いてから渡す */
const store = images._storage, addImage = store.addImage.bind(store);
store.addImage = img => {
  const {width: cw, height: ch} = layer.cellSize;
  const cols = Math.ceil(img.width / cw), rows = Math.ceil(img.height / ch);
  const right = img.width % cw > 0, bottom = img.height % ch > 0;
  if (!(cw > 0 && ch > 0) || !(right || bottom)) return addImage(img);
  const buf = term._core.buffer;
  let g = null;
  const lay = (row, from, to) => {
    const line = buf.lines.get(buf.y + buf.ybase + row);
    for (let c = from; line && c < to;) {
      const e = line._extendedAttrs[buf.x + c], spec = e && store._images.get(e.imageId);
      const has = spec && e.tileId >= 0 && line.getBg(buf.x + c) & 0x10000000;       /* HAS_EXTENDED */
      let n = 1;
      if (has) {
        layer._rescaleImage(spec, cw, ch);
        const src = spec.actual, wide = Math.ceil(src.width / cw), first = e.tileId % wide;
        for (; c + n < to && first + n < wide; n++) {                  /* 続いているマスは 1 回で */
          const next = line._extendedAttrs[buf.x + c + n];
          if (next?.imageId !== e.imageId || next.tileId !== e.tileId + n) break;
        }
        /* 前の絵も同じ所までなら、残すものは無い（コマごとに全体を描き直す絵は、いつもこちら）*/
        const old = {w: src.width - (first + n - 1) * cw, h: src.height - Math.floor(e.tileId / wide) * ch};
        if (!(bottom && row === rows - 1 && old.h > img.height % ch)
            && !(right && c + n === cols && old.w > img.width % cw)) {
          c += n;
          continue;
        }
        if (!g) {
          const canvas = document.createElement('canvas');
          canvas.width = cols * cw;
          canvas.height = rows * ch;
          g = canvas.getContext('2d');
        }
        g.drawImage(src, first * cw, Math.floor(e.tileId / wide) * ch, n * cw, ch, c * cw, row * ch, n * cw, ch);
      }
      c += n;
    }
  };
  if (right) for (let r = 0; r < rows; r++) lay(r, cols - 1, cols);
  if (bottom) lay(rows - 1, 0, right ? cols - 1 : cols);
  if (!g) return addImage(img);
  g.drawImage(img, 0, 0);
  addImage(g.canvas);
};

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
