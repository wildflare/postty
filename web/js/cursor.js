/* ---- カーソルの点滅を守る ----
   nano や htop は起動時と終了時に cnorm（ESC[?12l ESC[?25h）を出す。terminfo が
   「通常のカーソル＝点滅しない」と定義しているためで、素直に従うと TUI を抜けた
   あと点滅が戻らない。VTE 系の端末は ?12 を無視するので SSH では起きない。
   xterm.js が cursorBlink を書き換える経路はこの ?12 と下の DECSCUSR の 2 つ
   だけなので、両方を押さえてこちらの設定を守る。?25（表示/非表示）はそのまま
   通す —— 止めると TUI の最中にカーソルが residue として残る。
   ?12 は ESC[?12;25l のように他の番号と連記されて来ることもある。残りは
   組み直して流し直す（term.write は今の塊を処理し終えてから読まれる）*/
for (const final of ['h', 'l'])
  term.parser.registerCsiHandler({prefix: '?', final}, params => {
    if (!params.includes(12)) return false;         /* 12 が無ければ既定の処理へ */
    const rest = params.filter(n => n !== 12);
    if (rest.length) term.write('\x1b[?' + rest.join(';') + final);
    return true;
  });

/* DECSCUSR（ESC[Ps SP q）は形と点滅を一度に決める。vim などが「点滅しない
   ブロック」を指定してくるので、形だけ受け取って点滅は渡さない */
term.parser.registerCsiHandler({intermediates: ' ', final: 'q'}, params => {
  const n = params[0] || 1;
  term.options.cursorStyle = n < 3 ? 'block' : n < 5 ? 'underline' : 'bar';
  return true;
});
