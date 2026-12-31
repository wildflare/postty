/* ---- 速さを画面に出す（アドレスに ?perf を付けて開いたときだけ） ----
   端末のゲームが滑らかでないとき、回線とブラウザのどちらが詰まっているかを見る。直近 3 秒ぶんを
   1 秒ごとに書き直す。コマは、絵を 1 枚送るごとの問い合わせ（ESC[5n）への返事で数える */
if (query.has('perf')) {
  const box = document.createElement('div');
  box.id = 'perf';
  box.style.cssText = 'position:fixed;right:4px;top:4px;z-index:50;padding:4px 8px;background:#000c;color:#8f8;'
                    + 'font:12px/1.4 monospace;white-space:pre;pointer-events:none';
  document.body.append(box);

  const SPAN = 3000;
  const frames = [], paints = [], writes = [], loads = [];   /* 時刻と、その値 */
  let shown = [], sends = [], fresh = 0;                     /* 前にファイルへ書いた後の、1 つごとの記録 */
  const recent = list => {
    const from = performance.now() - SPAN;
    while (list.length && list[0].t < from) list.shift();
    return list;
  };
  const gaps = list => recent(list).slice(1).map((e, i) => e.t - list[i].t).sort((a, b) => a - b);
  const sum = (list, key) => recent(list).reduce((n, e) => n + e[key], 0);

  term.onData(d => {
    for (const _ of d.matchAll(/\x1b\[0n/g)) {
      frames.push({t: performance.now()});
      fresh++;
    }
  });
  const write = term.write.bind(term);
  term.write = (d, done) => {
    const start = performance.now();
    write(d, () => {
      const t = performance.now();
      writes.push({t, ms: t - start});
      done?.();
    });
  };
  const send = sendChunk;
  sendChunk = async chunk => {
    const start = performance.now(), status = await send(chunk);
    sends.push(`${Math.round(start)}+${Math.round(performance.now() - start)}`);
    return status;
  };
  new PerformanceObserver(list => {
    for (const e of list.getEntries())
      if (e.name.includes('cmd=r')) loads.push({t: performance.now(), wire: e.encodedBodySize, all: e.decodedBodySize});
  }).observe({type: 'resource'});
  requestAnimationFrame(function tick() {
    paints.push({t: performance.now()});
    if (fresh) shown.push(`${Math.round(performance.now())}*${fresh}`);     /* この描き直しで画面に出る絵の数 */
    fresh = 0;
    requestAnimationFrame(tick);
  });

  setInterval(() => {
    const g = gaps(frames), p = gaps(paints), n = recent(frames).length;
    const mb = key => (sum(loads, key) / SPAN / 1000).toFixed(1);
    box.textContent = [
      `frames  ${(n * 1000 / SPAN).toFixed(0)}/s  gap ${Math.round(g[g.length >> 1] ?? 0)} max ${Math.round(g.at(-1) ?? 0)} ms`,
      `network ${mb('wire')} MB/s (${mb('all')} unpacked)`,
      `drawing ${Math.min(100, Math.round(sum(writes, 'ms') * 100 / SPAN))}% busy  screen max ${Math.round(p.at(-1) ?? 0)} ms`,
      `picture ${n ? Math.round(sum(loads, 'all') / n / 1000) : 0} KB  ${term.cols}x${term.rows} x${devicePixelRatio}`,
    ].join('\n');
    if (n) note.push(`${new Date().toLocaleTimeString('sv')} | ${box.textContent.replaceAll('\n', ' | ')}`,
                     `pictures ${shown.join(' ')} | input ${sends.join(' ')}`);
    shown = [];
    sends = [];
  }, 1000);

  /* 絵が動いている間の数字は、サーバーの /tmp/postty-perf.txt にも残す（5 秒ごとに書き直す。直近 10 分）。
     pictures は絵が画面に出た時刻*枚数、input は打鍵を送り始めた時刻+返事までの長さ（どれもミリ秒）*/
  const note = [navigator.userAgent];
  let kept = 1;
  setInterval(() => {
    if (!tok || note.length === kept) return;
    if (note.length > 1200) note.splice(1, 120);
    kept = note.length;
    api('/?cmd=ul&p=/tmp&n=postty-perf.txt&off=0', note.join('\n') + '\n').catch(() => {});
  }, 5000);
}
