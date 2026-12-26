#!/usr/bin/env python3
"""ブラウザ: ファイラーの一覧とキー操作"""
from browser import click, ev, go, key, page, wait
from wt import check

with page() as ws:
    print('-- OSC 9993 でパネルが開く --')
    check('files 相当の OSC で開く', go(ws, '/etc'), ev(ws, "$('fpp').textContent"))
    check('パネルが出ている', ev(ws, "$('fp').open") is True)
    check('指定した場所が出る', ev(ws, "$('fpp').textContent") == '/etc',
          ev(ws, "$('fpp').textContent"))
    check('一覧に行が並ぶ', ev(ws, "rows.length") > 3, ev(ws, "rows.length"))
    check('1 行目が選ばれている', ev(ws, "sel===0 && rows[0].classList.contains('on')"))
    check('モーダルで開いている（後ろの端末に触れない）', ev(ws, "$('fp').matches(':modal')") is True)

    print('-- キーボード --')
    key(ws, 'ArrowDown', vk=40); key(ws, 'ArrowDown', vk=40)
    check('↓ で選択が動く', ev(ws, "sel") == 2, ev(ws, "sel"))
    key(ws, 'ArrowUp', vk=38)
    check('↑ で戻る', ev(ws, "sel") == 1, ev(ws, "sel"))
    key(ws, 'End', vk=35)
    check('End で末尾', ev(ws, "sel===rows.length-1"))
    key(ws, 'Home', vk=36)
    check('Home で先頭', ev(ws, "sel") == 0)
    # /etc の 1 行目は ".." なので Enter で親（/）へ上がる
    key(ws, 'Enter', vk=13)
    check('Enter で移動する', wait(ws, "$('fpp').textContent==='/' && rows.length>0"),
          ev(ws, "$('fpp').textContent"))
    go(ws, '/etc')
    key(ws, 'Backspace', vk=8)
    check('Backspace で親へ', wait(ws, "$('fpp').textContent==='/' && rows.length>0"),
          ev(ws, "$('fpp').textContent"))

    print('-- 上へ戻ると、出てきたフォルダに選択が残る --')
    go(ws, '/')
    i = ev(ws, "rows.findIndex(r=>r.name==='etc')")
    check('/ の一覧に etc がある', i and i > 0, i)
    ev(ws, f"mark({i})")
    key(ws, 'Enter', vk=13)
    check('Enter で /etc に入る', wait(ws, "$('fpp').textContent==='/etc' && rows.length>0"),
          ev(ws, "$('fpp').textContent"))
    key(ws, 'Backspace', vk=8)
    check('Backspace で / に戻る', wait(ws, "$('fpp').textContent==='/' && rows.length>0"))
    check('選択が etc に戻っている（先頭ではない）',
          wait(ws, "rows[sel] && rows[sel].name==='etc'"),
          ev(ws, "rows[sel]?rows[sel].name:null"))
    ev(ws, f"mark({i})")
    key(ws, 'Enter', vk=13)
    wait(ws, "$('fpp').textContent==='/etc' && rows.length>0")
    ev(ws, "rows[0].click()")                    # 先頭は ".."
    wait(ws, "$('fpp').textContent==='/' && rows.length>0")
    check('.. をクリックした場合も同じ',
          wait(ws, "rows[sel] && rows[sel].name==='etc'"),
          ev(ws, "rows[sel]?rows[sel].name:null"))

    print('-- フォルダの ↓ --')
    go(ws, '/')
    check('フォルダに ↓ が付き、.. には付かない',
          ev(ws, "rows.every(r=>!r.classList.contains('dir')||!!r.dl===(r.name!=='..'&&!!r.name))"))

    print('-- Escape --')
    go(ws, '/etc')
    key(ws, 'Escape', vk=27)
    check('Escape で閉じる', wait(ws, "!$('fp').open"))
    check('閉じたら端末にフォーカスが戻る',
          wait(ws, "document.activeElement===kbd"))

    # xterm は自分が扱うキーを握り潰すので、端末に焦点が移ると Escape が届かなくなる。
    # モーダルの間は外へ焦点を移せない
    print('-- 開いている間は端末に焦点を取られない --')
    go(ws, '/etc')
    ev(ws, "kbd.focus(); term.focus()")
    check('端末へ焦点を移そうとしても移らない', ev(ws, "document.activeElement!==kbd") is True)
    key(ws, 'ArrowDown', vk=40)
    check('矢印キーは一覧に効いたまま', ev(ws, "sel") == 1, ev(ws, "sel"))
    ev(ws, "document.activeElement.blur()")
    key(ws, 'ArrowDown', vk=40)
    check('焦点が body へ抜けても矢印キーは効く', ev(ws, "sel") == 2, ev(ws, "sel"))
    key(ws, 'Escape', vk=27)
    check('Escape で閉じる', wait(ws, "!$('fp').open", sec=5))
    for name, x, y in [('背景', "5", "5"), ('×', "b.x+b.width/2", "b.y+b.height/2")]:
        go(ws, '/etc')
        p = ev(ws, "(b=>({x:%s,y:%s}))($('fcl').getBoundingClientRect())" % (x, y))
        click(ws, p['x'], p['y'])
        check(f'{name}を押すと閉じ、端末に焦点が戻る',
              wait(ws, "!$('fp').open && document.activeElement===kbd", 5))
    go(ws, '/etc')
    ws.cmd('Runtime.evaluate', userGesture=True, expression="copyRaw('ZZINDIALOG')")
    ws.cmd('Browser.grantPermissions', origin=ev(ws, "location.origin"),
           permissions=['clipboardReadWrite'])
    check('開いている間も、平文 HTTP のコピーの道が通る',
          wait(ws, "navigator.clipboard.readText().then(t=>t==='ZZINDIALOG')", 5))
    ev(ws, "show(true)")
    check('ログイン画面に戻るとファイラーも閉じる',
          ev(ws, "!$('fp').open && $('t').hidden && !$('lg').hidden") is True)
    ev(ws, "show(false); term.focus()")

    print('-- 中断ボタン --')
    go(ws, '/etc')
    check('ふだん Cancel は出ていない', ev(ws, "$('fc').hidden") is True)
    check('Upload… は押せる', ev(ws, "$('fu').disabled") is False)
    check('Folder… も押せる', ev(ws, "$('fd').disabled") is False)
