#!/usr/bin/env python3
"""キーを放したことも送る状態（ESC[?9001h）。本物のキー操作で、端末から出て行くものを見る"""
import time
from browser import check, compose, ev, key, page, sent, tap_input, wait

ARROW = dict(key='ArrowRight', code='ArrowRight', windowsVirtualKeyCode=39, nativeVirtualKeyCode=39)

with page() as ws:
    write = lambda s: (ev(ws, f"new Promise(r=>term.write({s!r}, r))"), ev(ws, "window.__sent=''"))
    def press(type, p=ARROW): ws.cmd('Input.dispatchKeyEvent', type=type, **p)
    got = lambda: (time.sleep(0.1), ev(ws, "window.__sent"))[1]
    E = '\x1b['
    tap_input(ws)
    print('== ふだん ==')
    press('keyDown'); press('keyUp')
    check('矢印はいつもの並びで、放したことは送らない', got() == E + 'C', sent(ws))
    ev(ws, "window.__sent=''; term.write('\\x1b[?9001$p')")
    check('使えるかを聞かれたら、使っていないと答える', got() == E + '?9001;2$y', sent(ws))

    print('== 放したことも送る ==')
    write('\x1b[?9001h')
    ev(ws, "term.write('\\x1b[?9001$p')")
    check('使っていると答える', got() == E + '?9001;1$y', sent(ws))
    ev(ws, "window.__sent=''")
    press('keyDown'); press('keyDown')
    check('押している間', got() == (E + '39;0;0;1;0;1_') * 2, sent(ws))
    ev(ws, "window.__sent=''"); press('keyUp')
    check('放した', got() == E + '39;0;0;0;0;1_', sent(ws))
    ev(ws, "window.__sent=''"); key(ws, 'a', 'KeyA', 65)
    check('文字は 1 回だけ（xterm の分が重ならない）', got() == E + '65;0;97;1;0;1_' + E + '65;0;97;0;0;1_', sent(ws))
    ev(ws, "window.__sent=''"); key(ws, 'c', 'KeyC', 67, ctrl=True)
    check('Ctrl-C はいつもの ^C', got() == '\x03', sent(ws))
    ev(ws, "window.__sent=''"); compose(ws, ['に', 'にほ'], '日本')
    check('IME の文字もいつもどおり', wait(ws, "window.__sent==='日本'", 3), sent(ws))
    ev(ws, "window.__sent=''; term.paste('貼る')")
    check('貼り付けもいつもどおり', '貼る' in got() and '_' not in got(), sent(ws))
    press('keyDown'); ev(ws, "window.__sent=''; $('t').querySelector('textarea').blur()")
    check('焦点が外れたら、放したことにする', got() == E + '39;0;0;0;0;1_', sent(ws))
    press('keyUp'); ev(ws, "term.focus()")

    print('== 戻す ==')
    write('\x1b[?9001l')
    press('keyDown'); press('keyUp')
    check('いつもの並びに戻る', got() == E + 'C', sent(ws))
