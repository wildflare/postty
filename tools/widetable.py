#!/usr/bin/env python3
"""width.js の WIDE（Unicode 11 の表に足す 2 マスの文字）を、この機械の wcwidth から
作り直す。glibc を上げて幅が変わったら流す。

wcwidth が 2 なのに V11 が 2 と数えない文字を範囲の組にする（理由は SPEC.md 9 章）。
V11 の表は index.html が読み込むのと同じ版のアドオンを CDN から取って node で引く。

  python3 tools/widetable.py           width.js を書き換える。そのあと make すること
  python3 tools/widetable.py --check   書き換えず、違っていたら終了コード 1（make uitest が流す）

node が要る。CDN からの取得が要るのはページや make uitest と同じ。"""
import argparse, ctypes, json, os, platform, re, subprocess, sys, tempfile, urllib.request

WEB  = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web')
PAGE = os.path.join(WEB, 'js/width.js')       # WIDE の在処
HTML = os.path.join(WEB, 'index.html')        # アドオンの URL の在処
WIDE = re.compile(r'const WIDE=\[[^\]]*\];')
NODE = """const {Unicode11Addon}=require(process.argv[1]);
let v11;new Unicode11Addon().activate({unicode:{register:p=>v11=p}});
const c=JSON.parse(require('fs').readFileSync(0,'utf8'));
console.log(JSON.stringify(c.filter(x=>v11.wcwidth(x)!==2)));"""

def glibc_wide():
    libc = ctypes.CDLL('libc.so.6')
    libc.setlocale.restype = ctypes.c_char_p
    if not libc.setlocale(0, b'C.UTF-8'): sys.exit('C.UTF-8 のロケールが無い')  # 0 = LC_CTYPE
    return [c for c in range(0x110000)
            if not 0xD800 <= c < 0xE000 and libc.wcwidth(c) == 2]

def not_wide_in_v11(cps):
    page = open(HTML, encoding='utf-8').read()
    m = re.search(r'https://[^"]*/addon-unicode11@[^"]*\.js', page)
    if not m: sys.exit('index.html に addon-unicode11 の <script> が見つからない')
    with tempfile.TemporaryDirectory() as d:
        js = os.path.join(d, 'addon.js')
        with urllib.request.urlopen(m.group(0), timeout=30) as r, open(js, 'wb') as f:
            f.write(r.read())
        out = subprocess.run(['node', '-e', NODE, js], input=json.dumps(cps), text=True,
                             capture_output=True, check=True).stdout
    return json.loads(out)

def ranges(cps):
    r = []
    for c in cps:
        if r and r[-1][1] == c - 1: r[-1][1] = c
        else: r.append([c, c])
    return r

def literal(r):
    """1 行 88 字ほどで折る"""
    pairs, lines, cur = [f'0x{a:X},0x{b:X}' for a, b in r], [], ''
    for p in pairs:
        if cur and len(cur) + len(p) > 87: lines.append(cur); cur = ''
        cur += p + ','
    lines.append(cur.rstrip(','))
    return 'const WIDE=[' + '\n '.join(lines) + '];'

if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true', help='書き換えず、違っていたら終了コード 1')
    a = ap.parse_args()
    s = open(PAGE, encoding='utf-8').read()
    if len(WIDE.findall(s)) != 1: sys.exit('width.js に const WIDE=[…]; が 1 つだけあるはず')
    r = ranges(not_wide_in_v11(glibc_wide()))
    new = literal(r)
    same = WIDE.search(s).group(0) == new
    who = f'glibc {platform.libc_ver()[1]}: {len(r)} 範囲'
    if a.check:
        print(who + ('、width.js と一致' if same else '、width.js と違う（python3 tools/widetable.py で直す）'))
        sys.exit(0 if same else 1)
    if same: print(who + '、変更なし'); sys.exit()
    open(PAGE, 'w', encoding='utf-8').write(WIDE.sub(lambda m: new, s))
    print(who + '、width.js を書き換えた。make すること')
