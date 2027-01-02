#!/usr/bin/env python3
"""ブラウザ: ページの言葉。日本語のブラウザなら日本語、ほかは英語"""
import os, pathlib, re, subprocess, sys, tempfile, time
from browser import SCREEN, ev, go, page, wait
from wt import PORT, TOK, check

KANA = r'[ぁ-んァ-ン一-龥]'
WEB = pathlib.Path(__file__).resolve().parent.parent / 'web'
# 見えている文・入力欄の案内・ボタンの説明を全部（JS の式。<code> の中は打つもの）
TEXTS = """(()=>{const out=[];
  for(const e of document.querySelectorAll('#sr *, #lg *, #fp *')){
    if(e.closest('[hidden]:not(#sr,#lg,#fp,#fc,#fg)') || e.closest('#host,#addr,#fpp,#flist,code')) continue;
    for(const t of [e.placeholder, e.title, e.ariaLabel,
                    ...[...e.childNodes].filter(n=>n.nodeType===3).map(n=>n.data)])
      if(t && /[A-Za-z\\u3040-\\u9fff]{2}/.test(t)) out.push(t.trim().replace(/\\s+/g,' '));
  } return out;})()"""

def source():
    """文の書き忘れを、ソースで見る"""
    bad = []
    for f in sorted((WEB / 'js').glob('*.js')):
        s = f.read_text()
        s = re.sub(r"/\*.*?\*/|(?m:^\s*//.*$)", '', s, flags=re.S)
        # T( … ) を丸ごと除いた残りに、日本語と、英語の文（空白で区切った語）が無いこと
        out, i = '', 0
        while (m := re.compile(r'\bT\(').search(s, i)):
            out += s[i:m.start()]; d, j, q = 1, m.end(), ''
            while d:
                c = s[j]
                if q: j += c == '\\'; q = '' if c == q else q
                elif c in '\'"`': q = c
                else: d += (c == '(') - (c == ')')
                j += 1
            i = j
        out += s[i:]
        if re.search(KANA, out): bad.append(f'{f.name}: 日本語')
        if f.name != 'perf.js':                     # 数字の表示は英語だけ
            bad += [f'{f.name}: {x}' for x in re.findall(r"'[A-Z][a-z]+ [a-z][^'\n]*'", out)]
        bad += [f'{f.name}: {x}' for x in re.findall(r"' \(?[a-z]{3,}[^'\n]*'", out)]
    html = re.sub(r'<!--.*?-->', '', (WEB / 'index.html').read_text(), flags=re.S)
    check('JS の文は T(日本語, 英語) で書いてある', not bad, bad)
    gap = re.findall(r'.{0,6}[ぁ-んァ-ン一-龥。、）]\n[ぁ-んァ-ン一-龥].{0,6}', html)
    check('日本語の文の中に改行（空白に見える）が無い', not gap, gap)
    miss = [t[:60] for t in re.findall(r'<(?:input|button|summary)\b[^>]*>', html)
            if not re.search(r'data-ja=|type="(?:checkbox|file)"', t)]
    check('index.html の部品には data-ja がある', not miss, miss)

def japanese():
    with page(f'http://127.0.0.1:{PORT}/?t={TOK}', 'ja-JP') as ws:
        check('端末に日本語で案内が出る', wait(ws, f"({SCREEN}).includes('ファイルの一覧は')", 40),
              ev(ws, SCREEN)[:200])
        left = [t for t in ev(ws, TEXTS) if not re.search(KANA, t)]
        check('部品の文が全部日本語', not left, left)
        check('ページ全体の lang は変えない（端末のフォントのため）',
              ev(ws, "[document.documentElement.lang, $('lg').lang]") == ['en', 'ja'])
        check('ヘルプは日本語だけ', ev(ws, "[$('hen').hidden, $('hja').hidden]") == [True, False])
        check('ヘルプに実際のコマンド名が入る',
              wait(ws, "[...$('hja').querySelectorAll('.fcmd')].every(e=>e.textContent===',files')", 5))
        check('ファイラーが開く', go(ws, '/tmp'))
        check('件数も日本語', bool(re.fullmatch(r'\d+ 件.*', ev(ws, "$('fst').textContent"))),
              ev(ws, "$('fst').textContent"))
        check('↓ の説明も日本語', 'ダウンロード' in (ev(ws, "document.querySelector('.dl')?.title") or 'ダウンロード'))
        box = ev(ws, "(()=>{const f=$('fp').getBoundingClientRect(), k=$('fkb').getBoundingClientRect();"
                     "return [k.right<=f.right, k.bottom<=f.bottom]})()")
        check('キーの案内が枠に収まる', box == [True, True], box)
        ev(ws, "$('fp').close()")
        ev(ws, "expired(tok)")
        check('切れた知らせも日本語', wait(ws, "$('er').textContent.startsWith('ログインが切れました')", 10),
              ev(ws, "$('er').textContent"))
        if os.environ.get('SHOT'):
            import base64
            shot = lambda n: (time.sleep(.5), open(f"{os.environ['SHOT']}{n}.png", 'wb').write(
                base64.b64decode(ws.cmd('Page.captureScreenshot')['data'])))
            ev(ws, "$('hlp').open=true; $('hlp').scrollIntoView()"); shot('login')
            ev(ws, "show(false); tok=%r" % TOK); go(ws, '/usr/share'); shot('files')

def english():
    with page(f'http://127.0.0.1:{PORT}/?t={TOK}', 'fr-FR') as ws:
        check('ほかの言語なら英語で案内が出る', wait(ws, f"({SCREEN}).includes('to browse')", 40),
              ev(ws, SCREEN)[:200])
        left = [t for t in ev(ws, TEXTS) if re.search(KANA, t)]
        check('部品に日本語が残らない', not left, left)
        check('ヘルプは英語だけ', ev(ws, "[$('hen').hidden, $('hja').hidden]") == [False, True])

def server():
    """起動のときのエラー（案内も同じ T で選ぶ）"""
    for lang, err in (('ja_JP.UTF-8', '長すぎます'), ('C.UTF-8', 'too long')):
        env = {k: v for k, v in os.environ.items() if not k.startswith('LC_')}
        r = subprocess.run([os.environ['BIN']], env={**env, 'LANG': lang, 'PT_TOKEN': 'x' * 300},
                           capture_output=True, text=True, timeout=10)
        check(f'{lang}: エラーの言葉', r.returncode == 1 and err in r.stdout, r.stdout)

if __name__ == '__main__':
    rc = 0
    source(); server()
    for f in (japanese, english):                   # page は抜けるときに、結果で終わる
        try: f()
        except SystemExit as e: rc |= bool(e.code)
    sys.exit(rc)
