#!/usr/bin/env python3
"""ブラウザ: コピーと貼り付け・OSC 52・右クリック・入力の記録"""
import time
from browser import SCREEN, click, compose, ev, idle, key, page, sent, tap_input, wait, wide_space
from wt import PORT, check

with page() as ws:
    print('-- Ctrl-C / Ctrl-V（PowerShell と同じ）--')
    # 端末へ出て行く打鍵を横から見る（onData は何本でも張れる）。
    # 127.0.0.1 は secure context なので navigator.clipboard の経路を通る。
    # 平文 HTTP のときに使う execCommand の経路は最後に別に見る
    ws.cmd('Browser.grantPermissions', origin=f'http://127.0.0.1:{PORT}',
           permissions=['clipboardReadWrite', 'clipboardSanitizedWrite'])
    tap_input(ws)
    ctrlc = lambda: key(ws, 'c', code='KeyC', vk=67, ctrl=True)

    def paste():
        """本物の貼り付け。commands で編集コマンドを起こす —— 自分で組み立てた
        ClipboardEvent には既定の動作が無く、それだと textarea に残る不具合を
        見逃す（実際にこれで見逃した）"""
        ws.cmd('Input.dispatchKeyEvent', type='keyDown', key='v', code='KeyV',
               windowsVirtualKeyCode=86, nativeVirtualKeyCode=86, modifiers=2,
               commands=['paste'])
        ws.cmd('Input.dispatchKeyEvent', type='keyUp', key='v', code='KeyV',
               windowsVirtualKeyCode=86, nativeVirtualKeyCode=86, modifiers=2)

    def selectline():
        """いま居る行だけを選ぶ。selectAll だと溜まったスクロールバックまで持って行く"""
        ev(ws, "term.write('ZZCOPY',()=>{const b=term.buffer.active;"
               "term.selectLines(b.baseY+b.cursorY, b.baseY+b.cursorY);})")
        return wait(ws, "term.hasSelection()", 5)

    ctrlc()
    check('選択が無ければ Ctrl-C は ^C を送る（コマンドを止められる）',
          wait(ws, r"window.__sent.includes('\x03')", 5),
          sent(ws))

    ev(ws, "window.__sent=''")
    check('選択を作れた', selectline())
    ctrlc()
    time.sleep(0.5)
    check('選択があれば Ctrl-C で ^C は飛ばない', ev(ws, "window.__sent") == '',
          sent(ws))
    check('コピーすると選択は解ける', wait(ws, "term.hasSelection()", 5, want=False),
          ev(ws, "term.hasSelection()"))
    check('選択がクリップボードへ入る',
          wait(ws, "navigator.clipboard.readText().then(t=>t.includes('ZZCOPY'))", 5),
          ev(ws, "navigator.clipboard.readText()"))
    ctrlc()
    check('続けて押せば ^C が飛ぶ（コピーの直後でもコマンドを止められる）',
          wait(ws, r"window.__sent.includes('\x03')", 5),
          sent(ws))

    # 古い選択が残っていると、次の Ctrl-C がコピーになって ^C を送れない。
    # 画面が描き変わり続けるエディタの中では、選択したことを忘れたまま押す
    check('選択を作れた（打鍵で消えるか見るため）', selectline())
    key(ws, 'Shift', code='ShiftLeft', vk=16, shift=True)
    time.sleep(0.3)
    check('修飾キー単独では選択は消えない（Shift+ドラッグを壊さない）',
          ev(ws, "term.hasSelection()") is True)
    ev(ws, "window.__sent=''")
    key(ws, 'a', code='KeyA', vk=65)
    check('打鍵すると選択は消える（古い選択で ^C が効かなくなるのを防ぐ）',
          wait(ws, "term.hasSelection()", 5, want=False), ev(ws, "term.hasSelection()"))
    check('その打鍵はちゃんと端末へ届く', wait(ws, "window.__sent==='a'", 5),
          sent(ws))

    # Ctrl-V は ^V（次の 1 文字をリテラルにする）を送らず、ブラウザ既定の
    # 貼り付けに任せる。xterm の paste ハンドラが受けて端末へ流す
    ev(ws, "window.__sent=''")
    ev(ws, "navigator.clipboard.writeText('ZZPASTE')")
    paste()
    check('Ctrl-V で貼り付いた', wait(ws, "window.__sent.includes('ZZPASTE')", 5),
          sent(ws))
    check('Ctrl-V は ^V を送らない', ev(ws, r"window.__sent.includes('\x16')") is False,
          sent(ws))
    # xterm は打鍵を拾う textarea を空に保つ前提で読む。ブラウザ既定の動作まで
    # 通すと、貼り付けた文字列がそこに残ったままになる
    check('貼り付けた文字列を裏の textarea に残さない',
          ev(ws, "kbd.value") == '',
          ev(ws, "kbd.value"))
    check('選択を作れた（貼り付けで消えるか見るため）', selectline())
    paste()
    check('貼り付けても選択は消える', wait(ws, "term.hasSelection()", 5, want=False),
          ev(ws, "term.hasSelection()"))
    check('貼り付けが上りの列から出切る', idle(ws))
    ev(ws, r"api('/?cmd=w&sid='+sid,'\x03')")      # 打ち込んだものを捨てる

    # 打った文字が消えたときの切り分け用の記録。変換したものも、貼ったものも残る。
    # Ctrl+Shift+L は端末へ何も送らない
    compose(ws, ['に'], 'に'); time.sleep(0.3); idle(ws)
    ev(ws, r"api('/?cmd=w&sid='+sid,'\x03')")
    ev(ws, "window.__sent=''; navigator.clipboard.writeText('ZZSTALE')")
    key(ws, 'L', code='KeyL', vk=76, shift=True, ctrl=True)
    log = "navigator.clipboard.readText()"
    check('Ctrl+Shift+L で入力の記録がクリップボードへ入る',
          wait(ws, log + ".then(t=>t.includes('compositionend')&&t.includes('data'))", 5),
          (ev(ws, log) or '')[-300:])
    check('記録には送ったものと返事が入る',
          wait(ws, log + ".then(t=>/ w 200 /.test(t)&&t.includes('ZZPASTE'))", 5),
          (ev(ws, log) or '')[-300:])
    check('Ctrl+Shift+L は端末へ何も送らない', ev(ws, "window.__sent") == '',
          sent(ws))

    # 平文 HTTP には navigator.clipboard が無い。そのときの逃げ道（隠した
    # textarea + execCommand）も通ることを見る。user gesture が要るので
    # Runtime.evaluate に付けて呼ぶ
    ev(ws, "navigator.clipboard.writeText('ZZSTALE')")
    ws.cmd('Runtime.evaluate', expression="copyRaw('ZZRAW')", userGesture=True)
    check('secure context が無くてもコピーできる',
          wait(ws, "navigator.clipboard.readText().then(t=>t.includes('ZZRAW'))", 5),
          ev(ws, "navigator.clipboard.readText()"))
    check('逃げ道を通っても焦点は端末に残る',
          wait(ws, "document.activeElement.classList.contains('xterm-helper-textarea')", 5),
          ev(ws, "document.activeElement.tagName+'.'+document.activeElement.className"))

    print('-- OSC 52（アプリが自分でコピーを持つとき）--')
    # 自前でコピーを持つ TUI は OSC 52 でしか端末へ渡せない。xterm.js は 52 を
    # 実装していないので、こちらで受けないと黙って捨てられる
    ev(ws, "term.write('\\x1b]52;c;'+btoa('ZZOSC52')+'\\x07')")
    check('OSC 52 で入れた文字列がクリップボードへ入る',
          wait(ws, "navigator.clipboard.readText().then(t=>t==='ZZOSC52')", 5),
          ev(ws, "navigator.clipboard.readText()"))
    # 読み出しに応じると、端末に流れてきた文字列だけで中身を盗める
    ev(ws, "window.__sent=''")
    ev(ws, "term.write('\\x1b]52;c;?\\x07')")
    time.sleep(0.5)
    check('読み出し要求（?）には答えない', ev(ws, "window.__sent") == '',
          sent(ws))
    # 壊れた base64 で例外を投げると、そこから先の描画が止まる
    ev(ws, "term.write('\\x1b]52;c;!!!!\\x07'); term.write('ZZALIVE')")
    check('壊れた base64 のあとも端末は動く',
          wait(ws, f"/ZZALIVE/.test({SCREEN})", 5), ev(ws, SCREEN)[-80:])
    check('壊れた base64 でクリップボードは変わらない',
          wait(ws, "navigator.clipboard.readText().then(t=>t==='ZZOSC52')", 5),
          ev(ws, "navigator.clipboard.readText()"))

    print('-- 右クリック（マウスを取るアプリの中で）--')
    # miniedit のようにマウスを取るアプリの中では、xterm.js は右クリックをアプリへ
    # 送り、それを打鍵とみなしてメニューより先に選択を消す。WebGL ではメニューの先も
    # canvas（画像のメニュー）になる。選択があればこちらで先に支度し、メニューの
    # 「コピー」が裏の textarea から写せるようにする。ネイティブのメニューは CDP から
    # 押せないので、メニューの先・止めていないこと・写す中身を見て、コピーは
    # execCommand('copy')（メニューの「コピー」と同じ copy イベント）で代える
    ev(ws, "term.write('\\x1b[?1002h\\x1b[?1006h')")    # アプリがマウスを取った状態
    check('マウスを取るモードに入った',
          wait(ws, "term.element.classList.contains('enable-mouse-events')", 5))
    mid = ev(ws, "(()=>{const r=document.querySelector('.xterm-screen').getBoundingClientRect();"
                 "return {x:r.x+r.width/2,y:r.y+r.height/2}})()")
    # window の capture で先に受け、配り終わった後で既定の動作（メニュー）が
    # 止められていないか・どこがメニューの先かを読む
    ev(ws, "addEventListener('contextmenu',e=>{const t=e.target;"
           "setTimeout(()=>window.__cm={prevented:e.defaultPrevented,"
           "ta:t.classList.contains('xterm-helper-textarea')})},true)")
    def rclick():
        click(ws, mid['x'], mid['y'], 'right')
        time.sleep(0.5)
    ev(ws, "navigator.clipboard.writeText('ZZSTALE')")
    ev(ws, "window.__sent=''; window.__cm=null")
    ev(ws, "term.write('ZZRCLICK',()=>{const b=term.buffer.active;"
           "term.selectLines(b.baseY+b.cursorY, b.baseY+b.cursorY);})")
    check('選択を作れた（右クリック用）', wait(ws, "term.hasSelection()", 5))
    rclick()
    cm = ev(ws, "window.__cm")
    check('選択があれば右クリックでメニューを出す', cm and cm['prevented'] is False, cm)
    check('メニューの先は文字の入った textarea（画像のメニューにしない）',
          cm and cm['ta'] is True, cm)
    check('そのとき右クリックはアプリへ送らない', ev(ws, "window.__sent") == '',
          sent(ws))
    check('メニューを出しても選択は残る', ev(ws, "term.hasSelection()") is True)
    check('メニューの「コピー」が写すのは選択の文字',
          ev(ws, "(()=>{const t=kbd;return t.selectionStart===0&&"
                 "t.selectionEnd===t.value.length&&t.value===term.getSelection()})()") is True,
          ev(ws, f"kbd.value"))
    ev(ws, "document.execCommand('copy')")
    check('「コピー」でクリップボードへ入る',
          wait(ws, "navigator.clipboard.readText().then(t=>t.includes('ZZRCLICK'))", 5),
          ev(ws, "navigator.clipboard.readText()"))
    check('コピーすると選択は解け、textarea も空に戻る',
          wait(ws, f"!term.hasSelection()&&kbd.value===''", 5),
          ev(ws, f"[term.hasSelection(),kbd.value]"))
    # メニューを閉じただけ（コピーしない）で打つ。全選択の文字が残っていると、
    # 変換しない文字の差分が置き換わったぶんを ^? と読み違える
    ev(ws, "term.selectLines(term.buffer.active.baseY+term.buffer.active.cursorY,"
           "term.buffer.active.baseY+term.buffer.active.cursorY)")
    rclick()
    ev(ws, "window.__sent=''")
    wide_space(ws)
    time.sleep(0.5)
    check('メニューを閉じただけなら、次の文字はそのまま届く',
          ev(ws, "window.__sent") == '\u3000', sent(ws))
    ev(ws, "term.clearSelection(); window.__sent=''; window.__cm=null")
    rclick()
    check('選択が無ければ右クリックはアプリへ送る',
          wait(ws, "window.__sent.includes('\\x1b[<2;')", 5),
          sent(ws))
    # アプリ（miniedit）が自分のメニューを出すので、ブラウザのメニューを重ねない
    cm = ev(ws, "window.__cm")
    check('そのときブラウザのメニューは出さない', cm and cm['prevented'] is True, cm)
    ev(ws, "term.write('\\x1b[?1006l\\x1b[?1002l')")
    idle(ws)
    ev(ws, "window.__cm=null")
    rclick()
    cm = ev(ws, "window.__cm")
    check('アプリがマウスを取っていなければブラウザのメニューを出す',
          cm and cm['prevented'] is False, cm)
    ev(ws, r"api('/?cmd=w&sid='+sid,'\x03')")       # シェルに入ったマウスの報告を捨てる
    time.sleep(0.5)
