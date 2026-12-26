#!/usr/bin/env python3
"""※ を濃く描くための 1 字だけのフォント（wt-amb3）を作り、fonts.css の
/* komefont */ の行に data: URI の @font-face として書き込む。

※ は幅があいまいな字で、xterm.js も Claude Code も 1 マスと数える。欧文フォント
（wt-amb1・wt-amb2）には字が無いので日本語フォントの全角の形で描かれ、隣の字に
重なる —— これは桁をずらさないための割り切り（SPEC.md 9 章）。ただ ※ は点と細い
X だけで、そのままでは薄くて見落とす。形と大きさはそのまま、Noto Sans Mono CJK JP
の太字を縦横に少しずつずらして重ね描きし、線を太らせる（Bold・Black に替えるだけ
では 18px でほとんど変わらなかった。+80 は塊になって ※ に見えない）。

元のフォントは SIL OFL 1.1。手を加えたものは "Noto" の名を使えないので wt-kome。

  python3 tools/komefont.py [--bold 40]

fontTools と brotli が要る（Debian なら python3-fonttools python3-brotli）。
fonts.css を書き換えたら make すること。"""
import argparse, base64, io, os, re, sys
from fontTools.ttLib import TTCollection
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.t2CharStringPen import T2CharStringPen
from fontTools.pens.transformPen import TransformPen

SRC = '/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc'
FAMILY = 'Noto Sans Mono CJK JP'
KOME = 0x203B

def build(d):
    src = next((f for f in TTCollection(SRC).fonts if f['name'].getDebugName(1) == FAMILY), None)
    if not src: sys.exit(f'{FAMILY} Bold が見つからない（{SRC}）')
    g, gs = src.getBestCmap()[KOME], src.getGlyphSet()
    aw = src['hmtx'][g][0]
    pen = T2CharStringPen(aw, gs)
    # 3×3 の位置に重ね描き。重なりは塗りつぶしの規則で 1 つの形になる
    for dx in (0, d / 2, d):
        for dy in (0, d / 2, d):
            gs[g].draw(TransformPen(pen, (1, 0, 0, 1, dx - d / 2, dy - d / 2)))
    nd = T2CharStringPen(aw, None); nd.moveTo((0, 0)); nd.closePath()
    fb = FontBuilder(1000, isTTF=False)
    fb.setupGlyphOrder(['.notdef', 'kome'])
    fb.setupCharacterMap({KOME: 'kome'})
    fb.setupCFF('wt-kome', {'FullName': 'wt-kome'},
                {'.notdef': nd.getCharString(), 'kome': pen.getCharString()}, {})
    fb.setupHorizontalMetrics({'.notdef': (aw, 0), 'kome': (aw, 0)})
    hh, os2 = src['hhea'], src['OS/2']
    fb.setupHorizontalHeader(ascent=hh.ascent, descent=hh.descent)
    fb.setupNameTable({'familyName': 'wt-kome', 'styleName': 'Regular'})
    fb.setupOS2(sTypoAscender=os2.sTypoAscender, sTypoDescender=os2.sTypoDescender,
                sTypoLineGap=os2.sTypoLineGap, usWinAscent=os2.usWinAscent,
                usWinDescent=os2.usWinDescent)
    fb.setupPost()
    fb.font.flavor = 'woff2'
    b = io.BytesIO(); fb.save(b)
    return b.getvalue()

if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--bold', type=int, default=40, help='ずらす幅（1000 分率）')
    a = ap.parse_args()
    data = build(a.bold)
    line = ("@font-face{font-family:wt-amb3;src:url(data:font/woff2;base64,"
            + base64.b64encode(data).decode() + ");unicode-range:U+203B}/* komefont */")
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), '../web/css/fonts.css')
    s = open(p, encoding='utf-8').read()
    s, n = re.subn(r'^.*/\* komefont \*/$', lambda m: line, s, flags=re.M)
    if n != 1: sys.exit('fonts.css に /* komefont */ の行が 1 つだけあるはず')
    open(p, 'w', encoding='utf-8').write(s)
    print(f'fonts.css: woff2 {len(data)} B')
