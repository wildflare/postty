#!/usr/bin/env python3
"""画像（Sixel と iTerm2 の OSC 1337）。シェルから本物の経路で流して、描かれた色を見る"""
import base64, random, struct, tempfile, time, zlib
from browser import SCREEN, check, ev, idle, page, tap_input, sent, wait

def png(w, h, rows):
    chunk = lambda t, d: struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d))
    raw = b''.join(b'\0' + r for r in rows)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))

flat = lambda rgb: png(80, 60, [bytes(rgb) * 80] * 60)
b64 = lambda d: base64.b64encode(d).decode()
SIXEL = '\x1bP0;0;0q"1;1;80;60#1;2;100;0;0' + '#1!80~-' * 10 + '\x1b\\'

def imgcat(data):
    """いまの imgcat が出す形（200 字ずつの分割送信）"""
    s = b64(data)
    parts = ''.join(f'\x1b]1337;FilePart={s[i:i+200]}\x07' for i in range(0, len(s), 200))
    return f'\x1b]1337;MultipartFile=inline=1;size={len(data)}\x07{parts}\x1b]1337;FileEnd\x07'

# 端末のどこかにある最後の画像の、大きさと真ん中の色
IMG = """(()=>{const b=term.buffer.active; for(let y=b.length-1;y>=0;y--){
  const c=images.getImageAtBufferCell(0,y); if(!c) continue;
  const k=document.createElement('canvas'); k.width=c.width; k.height=c.height;
  const g=k.getContext('2d'); g.drawImage(c,0,0);
  return [c.width,c.height,...g.getImageData(c.width>>1,c.height>>1,1,1).data].join();}
  return '';})()"""

with tempfile.TemporaryDirectory() as d, page() as ws:
    def cat(name, text):
        """画面を消してからファイルの中身を流し、終わりの目印が出るまで待つ"""
        with open(f'{d}/{name}', 'w') as f: f.write(text)
        ev(ws, "term.reset()")
        ev(ws, f"term.paste(\"cat {d}/{name}; echo; echo DO''NE\"); q.push('\\r'); pump()")
        return wait(ws, f"/^DONE/m.test({SCREEN})", 40)

    print('== 形式ごとに描けるか ==')
    for name, text, rgb in (
            ('sixel', SIXEL, '255,0,0'),
            ('iterm', f'\x1b]1337;File=inline=1;size={len(flat((0,255,0)))}:{b64(flat((0,255,0)))}\x07', '0,255,0'),
            ('nosize', f'\x1b]1337;File=inline=1:{b64(flat((0,0,255)))}\x07', '0,0,255'),
            ('multi', imgcat(flat((255,255,0))), '255,255,0')):
        cat(name, text)
        got = ev(ws, IMG)
        check(f'{name}: 80x60 の画像が正しい色で出る', got == f'80,60,{rgb},255', got)
    check('画面に描かれている（重ねた canvas に色がある）', wait(ws,
        "[...document.querySelectorAll('.xterm-screen canvas')].some(c=>{const g=c.getContext('2d');"
        "if(!g)return false; const p=g.getImageData(0,0,c.width,c.height).data;"
        "for(let i=0;i<p.length;i+=4) if(p[i]>250&&p[i+1]>250&&p[i+2]<5&&p[i+3]>250) return true;"
        "return false;})", 5))
    check('重ねる canvas は desynchronized でない（黒く塗られて文字が隠れる環境がある）',
          ev(ws, "document.querySelector('.xterm-image-layer').getContext('2d')"
                 ".getContextAttributes().desynchronized") is False)
    cat('bars', '\x1bPq#1;2;100;0;0#2;2;0;100;0#3;2;0;0;100' + '-'.join(['#1!60~#2!60~#3!60~'] * 2) + '\x1b\\')
    check('大きさの宣言が無い Sixel も出る', ev(ws, IMG) == '180,12,0,255,0,255', ev(ws, IMG))
    check('画像の外は透明のまま', ev(ws, "(c=>c.getContext('2d').getImageData(c.width-5,c.height-5,1,1)"
          ".data[3])(document.querySelector('.xterm-image-layer'))") == 0)
    cat('after', 'x' + SIXEL + 'y')
    check('文字と混ぜても順番どおり', ev(ws, f"/x[^]*y/.test({SCREEN})"))
    cat('hidden', f'\x1b]1337;File=inline=0;name=eA==:{b64(flat((1,2,3)))}\x07')
    check('inline=0 は描かない', ev(ws, IMG) == '', ev(ws, IMG))

    print('== 窓（256KB）より大きな画像 ==')
    rnd = random.Random(1)
    big = png(600, 400, [rnd.randbytes(1800) for _ in range(400)])
    for name, text in (('big', f'\x1b]1337;File=inline=1;size={len(big)}:{b64(big)}\x07'),
                       ('bigmulti', imgcat(big))):
        ok = cat(name, text)
        got = ev(ws, IMG)
        check(f'{name}: {len(text)//1024}KB が欠けずに出る', ok and got.endswith(',255'), got)
        check(f'{name}: 中身が文字として漏れない', not ev(ws, f"/[A-Za-z0-9+\\/]{{60}}/.test({SCREEN})"))

    print('== 途中から始まったとき ==')
    ev(ws, "window.__old=1")
    cat('big2', f'\x1b]1337;File=inline=1;size={len(big)}:{b64(big)}\x07')
    ev(ws, "q.push(\"printf '\\\\e[c'; read -t 1 -n 99 -s; echo ASK''ED\\r\"); pump()")
    wait(ws, f"/^ASKED/m.test({SCREEN})")
    url = ev(ws, "location.origin+'/?t='+tok+'&sid='+sid")
    ws.cmd('Page.navigate', url=url)
    check('読み込み直しても続きが出る', wait(ws, f"!window.__old && /^DONE/m.test({SCREEN})", 30))
    time.sleep(1.5)
    check('前の問い合わせに答え直さない', '62;4' not in ev(ws, SCREEN), ev(ws, SCREEN)[-80:])
    check('画像の残りが文字として出ない', not ev(ws, f"/[A-Za-z0-9+\\/]{{60}}/.test({SCREEN})"))
    for name, js, want in (
            ('BEL で終わる残り', "'QUJD\\x07ab'", 'ab'),
            ('ESC \\\\ で終わる残り', "'QUJD\\x1b\\\\ab'", '\x1b\\ab'),
            ('普通の文字は捨てない', "'abc\\r\\ndef'", 'abc\r\ndef'),
            ('色の付いた文字も捨てない', "'abc\\x1b[0mdef'", 'abc\x1b[0mdef'),
            ('終わりが無ければ全部捨てる', "'QUJDQUJD'", '')):
        got = ev(ws, f"new TextDecoder().decode(skipTorn(new TextEncoder().encode({js})))")
        check(name, got == want, repr(got))
    ev(ws, "torn=false")

    print('== アプリからの問い合わせ ==')
    idle(ws); tap_input(ws)
    ev(ws, "new Promise(r=>term.write('\\x1b[c\\x1b[14t\\x1b[16t',r))")
    got = sent(ws)
    check('DA1 に Sixel（4）が入る', '[?62;4;' in got, got)
    check('画面とマスの大きさを答える', '[4;' in got and '[6;' in got, got)

    print('== 画面の倍率が 100% でないとき ==')
    # 左半分と右半分を別々に送っても、つなぎ目がずれず、行の間に筋が入らない（アプリは答えの
    # 大きさ（整数）で 1 マスを数える）
    for scale in (1, 1.25, 1.5, 2):
        ws.cmd('Emulation.setDeviceMetricsOverride', width=1000, height=620, deviceScaleFactor=scale, mobile=False)
        ev(ws, "window.__old=1")        # 開き直さないと、マスの大きさが測り直されない
        ws.cmd('Page.navigate', url=ev(ws, "location.origin+'/?t='+tok+'&sid='+sid"))
        wait(ws, "!window.__old && typeof sid==='string' && !!sid && typeof images==='object'", 30)
        time.sleep(1.5)
        tap_input(ws)
        ev(ws, "new Promise(r=>term.write('\\x1b[16t',r))")
        ch, cw = map(int, sent(ws).split('[6;')[1].split('t')[0].split(';'))
        idle(ws); time.sleep(.5)        # 答えはシェルにも届いて文字になる。出終わってから描く
        band = lambda w: '-'.join([f'#1!{w}~'] * (ch * 4 // 6)) + f'-#1!{w}' + chr(63 + (1 << ch * 4 % 6) - 1)
        half = lambda col, w: f'\\x1b[1;{col}H\\x1bPq"1;1;{w};{ch*4}#1;2;100;0;0{band(w)}\\x1b\\\\'
        ev(ws, "new Promise(r=>term.write('\\x1b[2J" + half(1, 40 * cw) + half(41, 30 * cw) + "',r))")
        time.sleep(.5)
        got = ev(ws, f"""(()=>{{const c=document.querySelector('.xterm-image-layer'), s=c.parentElement;
          const a=c.getContext('2d').getImageData(0,0,c.width,c.height).data, r=c.getBoundingClientRect(), o=s.getBoundingClientRect();
          let holes=0; for(let y=0;y<{ch*4};y++) for(let x=0;x<{70*cw};x++) if(a[(y*c.width+x)*4+3]<255) holes++;
          return [holes, a[({70*cw}+2)*4+3], c.width/term.cols, Math.abs(r.width-o.width)<1&&Math.abs(r.height-o.height)<1].join();}})()""")
        check(f'倍率 {scale}: 分けた絵が隙間なくつながり、画面とそろう', got == f'0,0,{cw},true', got)
