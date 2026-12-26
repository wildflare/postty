#!/usr/bin/env python3
"""ブラウザ: リンク（文字列の URL と OSC 8）"""
import time
from browser import click, ev, page, wait
from wt import check

with page() as ws:
    print('-- リンク（文字列の URL と OSC 8）--')
    # xterm.js の既定では、文字列の URL は拾わず、OSC 8 は http(s) なら confirm() を
    # 挟み、file:// は黙って捨てる。Claude Code のリンクが開かなかったのはこれ
    ev(ws, "window.__opened=[]; window.open=(u)=>{window.__opened.push(u); return null;}")
    ev(ws, r"""term.write('\x1b[2J\x1b[H'
       +'ZZ \x1b]8;;https://example.com/osc8\x07OSCLINK\x1b]8;;\x07\r\n'
       +'ZZ https://example.com/plain\r\n'
       +'ZZ \x1b]8;;javascript:alert(1)\x07JSLINK\x1b]8;;\x07\r\n'
       +'ZZ \x1b]8;;file:///etc/hostname\x07HOSTFILE\x1b]8;;\x07\r\n'
       +'ZZ https://example.com/jp\u306b\u30a2\u30af\u30bb\u30b9\r\n')""")
    time.sleep(0.5)
    def hover_cell(col, row):
        """セルの真ん中へマウスを乗せる。戻りはその座標"""
        pt = ev(ws, """(()=>{const r=document.querySelector('.xterm-screen').getBoundingClientRect();
            const c=term._core._renderService.dimensions.css.cell;
            return {x:r.x+c.width*(%d+0.5), y:r.y+c.height*(%d+0.5)};})()""" % (col, row))
        ws.cmd('Input.dispatchMouseEvent', type='mouseMoved', x=pt['x'], y=pt['y'])
        time.sleep(0.4)                  # リンクは mousemove で非同期に組み立てられる
        return pt
    def click_cell(col, row, ctrl=True, button='left'):
        """既定は Ctrl+左クリック（リンクを開く操作）。modifiers の 2 が Ctrl"""
        pt = hover_cell(col, row)
        click(ws, pt['x'], pt['y'], button, 2 if ctrl else 0)
        time.sleep(0.4)
    tip = "$('lk').hidden?null:$('lk').textContent"
    hover_cell(5, 0)
    check('OSC 8 に乗せると行き先が出る', ev(ws, tip) == 'https://example.com/osc8', ev(ws, tip))
    hover_cell(30, 6)
    check('外れると消える', ev(ws, tip) is None, ev(ws, tip))
    hover_cell(8, 1)
    check('文字の URL でも出る', ev(ws, tip) == 'https://example.com/plain', ev(ws, tip))
    hover_cell(5, 2)
    check('開かないリンクには出さない', ev(ws, tip) is None, ev(ws, tip))
    hover_cell(5, 3)
    check('file:// にも出る', ev(ws, tip) == 'file:///etc/hostname', ev(ws, tip))
    check('開き方（Ctrl+click）を添える', ev(ws, "$('lk').classList.contains('u')") is True)
    # 開くのは Ctrl+左クリックだけ。xterm.js はどのボタンでも、リンクの中のドラッグ
    # でも開くので、そのままだと選択もコピーもできなかった
    hover_cell(30, 6)
    click_cell(5, 0, ctrl=False)
    check('普通のクリックでは開かない', ev(ws, "window.__opened") == [], ev(ws, "window.__opened"))
    click_cell(5, 0, ctrl=False, button='right')
    check('右クリックでは開かない', ev(ws, "window.__opened") == [], ev(ws, "window.__opened"))
    a, b = hover_cell(4, 1), hover_cell(26, 1)        # どちらも同じリンクの中
    ws.cmd('Input.dispatchMouseEvent', type='mousePressed', x=a['x'], y=a['y'],
           button='left', buttons=1, clickCount=1)
    for i in range(1, 6):
        ws.cmd('Input.dispatchMouseEvent', type='mouseMoved', button='left', buttons=1,
               x=a['x'] + (b['x'] - a['x']) * i / 5, y=a['y'])
    ws.cmd('Input.dispatchMouseEvent', type='mouseReleased', x=b['x'], y=b['y'],
           button='left', buttons=0, clickCount=1)
    time.sleep(0.4)
    check('リンクの上をドラッグすると選択になる（開かない）',
          ev(ws, "window.__opened") == [] and 'example.com' in ev(ws, "term.getSelection()"),
          (ev(ws, "window.__opened"), ev(ws, "term.getSelection()")))
    ev(ws, "term.clearSelection()")
    hover_cell(30, 6)
    click_cell(5, 0)
    check('OSC 8 の https を Ctrl+click で開く',
          ev(ws, "window.__opened.join(' ')") == 'https://example.com/osc8',
          ev(ws, "window.__opened"))
    check('確認ダイアログを出さない',
          not any(m.get('method') == 'Page.javascriptDialogOpening' for m in ws.ev))
    click_cell(8, 1)
    check('文字列の URL を押すと開く',
          ev(ws, "window.__opened.slice(1).join(' ')") == 'https://example.com/plain',
          ev(ws, "window.__opened"))
    click_cell(5, 2)
    check('http(s) と file 以外は何もしない',
          ev(ws, "window.__opened.length") == 2 and ev(ws, "!$('fp').open") is True,
          (ev(ws, "window.__opened"), ev(ws, "!$('fp').open")))
    # 日本語が続く URL。既定の正規表現だと「にアクセス」までリンクに入り 404 へ飛ぶ
    click_cell(8, 4)
    check('後ろに続く日本語をリンクに含めない',
          ev(ws, "window.__opened.slice(2).join(' ')") == 'https://example.com/jp',
          ev(ws, "window.__opened"))
    ev(ws, "$('fpp').textContent='-'; rows=[]")
    click_cell(5, 3)
    check('file:// はファイラーでその場所を開く',
          wait(ws, "$('fpp').textContent==='/etc' && rows.length>0", 10),
          ev(ws, "$('fpp').textContent"))
    check('file:// の指す名前が選ばれている',
          wait(ws, "sel>=0 && rows[sel].name==='hostname'", 5),
          ev(ws, "sel>=0?rows[sel].name:sel"))
    ev(ws, "$('fp').close()")
    check('壊れた % が混じっても落ちない', ev(ws, "decoded('/a%zz', decodeURIComponent)") == '/a%zz')
    # 続けて出した知らせが、前の知らせのタイマーで早く消えないこと
    ev(ws, "notice('first')"); time.sleep(2)
    ev(ws, "notice('second')"); time.sleep(1.5)
    check('知らせは続けて出しても 3 秒残る',
          ev(ws, "!$('lk').hidden && $('lk').textContent") == 'second')
    check('そのあと消える', wait(ws, "$('lk').hidden", 5))
