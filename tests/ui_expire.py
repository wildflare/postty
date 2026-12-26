#!/usr/bin/env python3
"""ブラウザ: ログインが切れたとき。打ってあった文字を預かり、入り直したら送る"""
import tempfile, time
from browser import SCREEN, ev, idle, page, prompt, wait
from spawn import fake_pam, spawn
from wt import check

def log_in(ws):
    """画面の欄に入れて、ボタンを押す"""
    ev(ws, "$('u').value='me'; $('p').value='ok'; $('b').click()")
    return wait(ws, "tok!=='' && $('lg').hidden", 10)

def type_in(ws, text, gap=0.0):
    """キーボードから 1 字ずつ打つ"""
    for c in text:
        ws.cmd('Input.dispatchKeyEvent', type='char', text=c)
        if gap: time.sleep(gap)

lines = lambda ws, word: ev(ws, f"(({SCREEN}).match(/^{word}$/mg)||[]).length")
note = lambda ws: ev(ws, "$('er').textContent")
login_shown = lambda ws, sec=8: wait(ws, "!$('lg').hidden", sec)

with tempfile.TemporaryDirectory() as d:
    pam = fake_pam(d)
    srv, port = spawn(PT_EXPIRE='4', **pam)
    try:
        with page(f'http://127.0.0.1:{port}/') as ws:
            check('ログイン画面から始まる', login_shown(ws, 30))
            check('ふつうに開いたときは訳を出さない', note(ws) == '', note(ws))
            check('ログインできる', log_in(ws))
            check('プロンプトが出る', prompt(ws))

            print('-- 切れてから打つ --')
            # cmd=r は 45 秒の保留に入ったままなので、4 秒で切れる。打った最初の字の
            # cmd=w が 401 になるが、手が止まるまで画面は替わらず、残りも預かる
            time.sleep(5)
            type_in(ws, 'echo ZZHE""LD\r', 0.05)
            check('打ち終わるまで画面を替えない', ev(ws, "$('lg').hidden && tok===''") is True)
            check('手が止まったらログイン画面になる', login_shown(ws))
            keep = ev(ws, "(out ? out.text : '') + q.join('')")
            check('打ったものを全部預かっている', keep == 'echo ZZHE""LD\r', keep)
            check('後で送ると知らせる', 'will be sent' in note(ws), note(ws))
            check('入り直せる', log_in(ws))
            check('預かったものが届いて動く', wait(ws, f"/^ZZHELD$/m.test({SCREEN})", 10),
                  ev(ws, SCREEN)[-200:])
            check('二重にならない', idle(ws) and lines(ws, 'ZZHELD') == 1)

            print('-- 何も打たずに切れた --')
            # 裏に回っていたタブを戻した形。cmd=r のほうが先に 401 になる
            vis = lambda h: ev(ws, "Object.defineProperty(document,'hidden',{configurable:true,"
                                   f"get:()=>{'true' if h else 'false'}}});"
                                   "document.dispatchEvent(new Event('visibilitychange'))")
            vis(True); time.sleep(5); vis(False)
            check('戻るとログイン画面になる', login_shown(ws))
            check('入り直しを頼む', 'log in again' in note(ws), note(ws))
            ev(ws, """(()=>{const _f=window.fetch; window.__rin=0;
               window.fetch=(...a)=>{ if(!String(a[0]).includes('cmd=r')) return _f(...a);
                 window.__rin++; return _f(...a).finally(()=>window.__rin--); };})()""")
            check('入り直せる', log_in(ws))
            type_in(ws, 'echo ZZAG""AIN\r')
            check('同じシェルの続きが使える', wait(ws, f"/^ZZAGAIN$/m.test({SCREEN})", 10))
            check('前の出力を出し直させない', lines(ws, 'ZZHELD') == 1, lines(ws, 'ZZHELD'))
            check('読み出しは 1 本だけ', wait(ws, "window.__rin===1", 5), ev(ws, "window.__rin"))
            ev(ws, "delete document.hidden")

            print('-- サーバーが入れ替わった（同じ sid でも新しいシェル）--')
            srv.terminate(); srv.wait(timeout=5)
            type_in(ws, 'echo ZZST""ALE\r')
            srv, _ = spawn(port, PT_EXPIRE='60', **pam)
            check('ログイン画面になる', login_shown(ws, 15))
            check('入り直せる', log_in(ws))
            check('送らなかったと知らせる', wait(ws, f"/this is a new shell/.test({SCREEN})", 10),
                  ev(ws, SCREEN)[-300:])
            check('プロンプトが出る', prompt(ws))
            type_in(ws, 'echo ZZNE""W\r')
            check('その後に打ったものは届く', wait(ws, f"/^ZZNEW$/m.test({SCREEN})", 10),
                  ev(ws, SCREEN)[-300:])
            check('前のシェルに宛てたものは動かない', lines(ws, 'ZZSTALE') == 0)
    finally:
        srv.terminate(); srv.wait(timeout=5)
