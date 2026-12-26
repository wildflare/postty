#!/usr/bin/env python3
"""ブラウザ: 端末の中の検索"""
import time
from browser import click, ev, key, page, sent, tap_input, wait
from wt import check

with page() as ws:
    print('-- 端末の中の検索（Ctrl+Shift+F）--')
    # WebGL は字を絵で描くのでブラウザのページ内検索では見つからない。search アドオンは
    # バッファを探すので、画面の外へ流れた履歴にも当たる
    ev(ws, r"""new Promise(r=>{let t='\x1b[2J\x1b[H';
       for(let i=0;i<300;i++)t+=(i===5||i===290?'ZZFIND '+i:'line '+i)+'\r\n';
       term.write(t,r);})""")
    tap_input(ws)
    key(ws, 'F', code='KeyF', vk=70, shift=True, ctrl=True)
    check('Ctrl+Shift+F で検索欄が開き、焦点が移る',
          wait(ws, "!$('sr').hidden && document.activeElement===$('sq')", 5),
          ev(ws, "[$('sr').hidden, document.activeElement.id]"))
    ws.cmd('Input.insertText', text='ZZFIND'); time.sleep(0.4)
    sn = "$('sn').textContent"
    # 最初は一番下（新しいほう）の当たり。ログやエラーは新しいものを見たいことが多い
    bottom = "term.buffer.active.viewportY===term.buffer.active.baseY"
    hist = "term.buffer.active.viewportY<term.buffer.active.baseY-200"
    check('打つそばから探し、一番下（新しいほう）の当たりから始める',
          wait(ws, sn + "==='2/2'", 5) and ev(ws, bottom) is True, (ev(ws, sn), ev(ws, bottom)))
    # 今いる当たりには枠（#sh）を重ねる。選択の灰色だけでは見分けにくかった
    frame = """(()=>{const p=term.getSelectionPosition(), s=$('sh'), b=term.buffer.active;
      if(!p||s.hidden)return null;
      const cw=s.parentElement.clientWidth/term.cols, ch=s.parentElement.clientHeight/term.rows;
      return [Math.abs(s.offsetLeft-p.start.x*cw)<1 && Math.abs(s.offsetTop-(p.start.y-b.viewportY)*ch)<1
              && Math.abs(s.offsetWidth-(p.end.x-p.start.x)*cw)<1];})()"""
    check('今いる当たりに枠が重なる', ev(ws, frame) == [True], ev(ws, frame))
    check('検索の間は灰色の選択を消して当たりの色を濁らせない',
          ev(ws, "term.options.theme.selectionInactiveBackground===SACT") is True,
          ev(ws, "JSON.stringify(term.options.theme)"))
    key(ws, 'Enter', 'Enter', 13, shift=True); time.sleep(0.3)
    check('上へ移ると枠も付いてくる（履歴へスクロールしたあとも）', ev(ws, frame) == [True],
          ev(ws, frame))
    # 5 行目の当たりは 285 行ぶん上の履歴（scrollback）。そこへスクロールして見せる
    check('Shift+Enter で上へ。画面の外の履歴にも当たり、そこへスクロールする',
          ev(ws, sn) == '1/2' and ev(ws, hist + " && term.getSelection()==='ZZFIND'") is True,
          (ev(ws, sn), ev(ws, "[term.buffer.active.viewportY, term.getSelection()]")))
    key(ws, 'Enter', 'Enter', 13); time.sleep(0.3)
    check('Enter で下へ', ev(ws, sn) == '2/2' and ev(ws, bottom) is True, ev(ws, sn))
    key(ws, 'Enter', 'Enter', 13); time.sleep(0.3)
    check('端まで行くと反対の端へ回る', ev(ws, sn) == '1/2', ev(ws, sn))
    def press(i):
        r = ev(ws, f"(r=>({{x:r.x+r.width/2,y:r.y+r.height/2}}))($('{i}').getBoundingClientRect())")
        click(ws, r['x'], r['y'])
        time.sleep(0.3)
    press('sd')
    check('↓ ボタンで下へ', ev(ws, sn) == '2/2', ev(ws, sn))
    press('su')
    check('↑ ボタンで上へ', ev(ws, sn) == '1/2', ev(ws, sn))
    check('ボタンを押しても焦点は検索欄に残る', ev(ws, "document.activeElement===$('sq')") is True,
          ev(ws, "document.activeElement.id||document.activeElement.className"))
    ws.cmd('Input.insertText', text='NOPE'); time.sleep(0.4)
    check('当たらなければそう出す', wait(ws, sn + "==='No results'", 5), ev(ws, sn))
    window_focus = "window.dispatchEvent(new FocusEvent('focus'))"
    ev(ws, window_focus); time.sleep(0.2)
    check('窓が戻っても検索欄から焦点を奪わない', ev(ws, "document.activeElement===$('sq')") is True,
          ev(ws, "document.activeElement.id||document.activeElement.className"))
    key(ws, 'Escape', 'Escape', 27)
    check('Esc で閉じて端末へ戻る（枠も消え、選択の色も戻る）',
          wait(ws, "$('sr').hidden && document.activeElement===kbd && $('sh').hidden"
                   " && term.options.theme.selectionInactiveBackground===undefined", 5),
          ev(ws, "[$('sr').hidden, document.activeElement.id||document.activeElement.className]"))
    check('検索の打鍵は端末へ何も送らない', ev(ws, "window.__sent") == '',
          sent(ws))
    # 選んだ語から開くと、その場所の当たりから始める（一番下へ飛ばない）
    ev(ws, """(()=>{const b=term.buffer.active;
      for(let y=0;y<b.length;y++)if(b.getLine(y).translateToString(true)==='ZZFIND 5'){
        term.scrollToLine(y); term.select(0,y,6); return;}})()""")
    key(ws, 'F', code='KeyF', vk=70, shift=True, ctrl=True)
    check('選んだ語から開くと、その場所の当たりから始める',
          wait(ws, "!$('sr').hidden && $('sq').value==='ZZFIND' && " + sn + "==='1/2'", 5),
          (ev(ws, "$('sq').value"), ev(ws, sn)))
    key(ws, 'Escape', 'Escape', 27); time.sleep(0.2)
    ev(ws, "window.__sent=''")
    # Ctrl+F も検索。ただし vim・less など代替画面の間は ^F（1 画面先へ）として渡す
    key(ws, 'f', code='KeyF', vk=70, ctrl=True)
    check('ふつうの画面では Ctrl+F でも検索欄が開く',
          wait(ws, "!$('sr').hidden && document.activeElement===$('sq')", 5)
          and ev(ws, "window.__sent") == '', sent(ws))
    key(ws, 'Escape', 'Escape', 27); time.sleep(0.2)
    ev(ws, r"new Promise(r=>term.write('\x1b[?1049h',r))")
    key(ws, 'f', code='KeyF', vk=70, ctrl=True)
    check('代替画面（vim・less）の間は Ctrl+F は端末の ^F',
          wait(ws, r"window.__sent==='\x06'", 5) and ev(ws, "$('sr').hidden") is True,
          (sent(ws), ev(ws, "$('sr').hidden")))
    key(ws, 'F', code='KeyF', vk=70, shift=True, ctrl=True)
    check('代替画面でも Ctrl+Shift+F なら検索欄が開く',
          wait(ws, "!$('sr').hidden", 5), ev(ws, "$('sr').hidden"))
    # cmd=r が 401 でログイン画面に戻るとき、開いていた検索欄も閉じる。以前は
    # ファイラーだけ閉じていて、検索欄はログイン画面の上に出たままになった
    ev(ws, "show(true)")
    check('ログイン画面に戻ると検索欄も閉じる',
          ev(ws, "$('sr').hidden && $('sh').hidden"
                 " && term.options.theme.selectionInactiveBackground===undefined") is True,
          ev(ws, "[$('sr').hidden, $('sh').hidden]"))
    ev(ws, "show(false); term.focus()"); time.sleep(0.2)
    ev(ws, r"new Promise(r=>term.write('\x1b[?1049l',r))")
    ev(ws, "term.scrollToBottom()")
