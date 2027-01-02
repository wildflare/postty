/* ---- 画面の言葉（日本語か英語か） ----
   ブラウザの言語が日本語なら日本語、ほかは英語。見る人の環境で決めるので、サーバーの
   設定は見ない。JS の文は T(日本語, 英語) で書き、index.html の文は英語で書いて data-ja に
   日本語を添える（ヘルプだけは文が多いので、#hja と #hen の片方を隠す）。

   <html lang> は変えない。端末の字は canvas に描くので、変えると monospace が指す
   フォントまで日本語用に替わりうる。日本語を出す部品にだけ付ける */
const JA = /^ja\b/i.test(navigator.language);
const T = (ja, en) => JA ? ja : en;

if (JA) {
  for (const e of document.querySelectorAll('[data-ja]')) {
    const text = e.dataset.ja;
    if (e.tagName === 'INPUT') {
      e.placeholder = text;
      e.ariaLabel = e.dataset.jaLabel ?? text;
    } else if (e.title) e.title = text;
    else e.textContent = text;
  }
  for (const id of ['sr', 'lg', 'fp']) document.getElementById(id).lang = 'ja';
}
document.getElementById(JA ? 'hen' : 'hja').hidden = true;
