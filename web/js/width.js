/* ---- 文字の幅 ----
   既定の Unicode 6 は絵文字（😩 ⭐ など）を 1 マスと数えるが、wcwidth（ncurses・シェル）は
   2 マス。食い違うと、空白で桁を詰めて書くアプリ（mi のスクロールバー）が 1 マスずれる。
   あいまい幅の記号は Unicode 11 でも 1 マスのまま（SPEC の wt-amb* の前提は変わらない）。
   Unicode 11 の表に無い文字（🥲 🫠 など）は、glibc の wcwidth が 2 と数えるものを
   WIDE に足す（範囲の組。昇順。tools/widetable.py が作るので手で直さない）。
   @xterm/addon-unicode-graphemes は表が古いうえ ❤️ や 👍🏽 をまとめて数えて
   wcwidth と食い違うので採らない（SPEC 9 章） */
const WIDE=[0x2630,0x2637,0x268A,0x268F,0x2FFC,0x2FFF,0x31BB,0x31BF,0x31E4,0x31E5,0x31EF,0x31EF,
 0x3248,0x324F,0x4DC0,0x4DFF,0x16FF0,0x16FF1,0x18AF3,0x18CD5,0x18CFF,0x18D08,
 0x1AFF0,0x1AFF3,0x1AFF5,0x1AFFB,0x1AFFD,0x1AFFE,0x1B11F,0x1B122,0x1B132,0x1B132,
 0x1B155,0x1B155,0x1D300,0x1D356,0x1D360,0x1D376,0x1F6D6,0x1F6D7,0x1F6DC,0x1F6DF,
 0x1F6FB,0x1F6FC,0x1F7F0,0x1F7F0,0x1F90C,0x1F90C,0x1F972,0x1F972,0x1F977,0x1F979,
 0x1F9A3,0x1F9A4,0x1F9AB,0x1F9AD,0x1F9CB,0x1F9CC,0x1FA74,0x1FA77,0x1FA7B,0x1FA7C,
 0x1FA83,0x1FA89,0x1FA8F,0x1FA8F,0x1FA96,0x1FAC6,0x1FACE,0x1FADC,0x1FADF,0x1FAE9,
 0x1FAF0,0x1FAF8];

function isWide(c) {
  if (c < WIDE[0]) return false;
  for (let i = 0; i < WIDE.length && c >= WIDE[i]; i += 2)
    if (c <= WIDE[i + 1]) return true;
  return false;
}

/* Unicode 11 の表に WIDE を足したものを、版の名前 'wcwidth' で使わせる */
function useWcwidth(term) {
  /* activate に渡すのは register だけを持つ偽物で、V11 の表を受け取るため */
  let v11;
  new Unicode11Addon.Unicode11Addon().activate({unicode: {register: p => v11 = p}});
  const WIDE_PROP = 4;                    /* UnicodeService.createPropertyValue(0,2,false) */
  term.unicode.register({
    version: 'wcwidth',
    wcwidth: c => isWide(c) ? 2 : v11.wcwidth(c),
    charProperties: (c, prev) => isWide(c) ? WIDE_PROP : v11.charProperties(c, prev),
  });
  term.unicode.activeVersion = 'wcwidth';           /* allowProposedApi が要る */
}
