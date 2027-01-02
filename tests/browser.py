"""ブラウザで確かめるパーツ（ui_*.py）の道具。ページを開き、触り、待つ"""
import contextlib, sys, time
from cdp import DOM, launch, quit_browser      # DOM は ui_page が使う
from wt import PORT, TOK, check, summary

# 画面とスクロールバックの文字を全部つないだもの（JS の式）
SCREEN = ("[...Array(term.buffer.active.length).keys()]"
          ".map(i=>term.buffer.active.getLine(i).translateToString(true)).join('\\n')")

@contextlib.contextmanager
def page(url=None, lang='en-US'):
    """ログイン済みのページを開いて WS を渡す。抜けるときに片付け、結果で終了する。
    url を渡したら、そこを開いただけ（ログイン画面）で渡す"""
    proc, ws, profile = launch(url or f'http://127.0.0.1:{PORT}/?t={TOK}', lang)
    try:
        ws.cmd('Runtime.enable'); ws.cmd('Page.enable')
        if url is None:
            check('ページが立ち上がり、サーバーと話し始める',
                  wait(ws, "typeof busy==='boolean' && off>0", 40))
            check('シェルのプロンプトまで進む', prompt(ws))
        yield ws
    finally:
        rc = summary()
        quit_browser(proc, profile)
    sys.exit(rc)

def prompt(ws):
    """MOTD を作り終えてプロンプトが出るまで待つ。先に触ると、テストが描いたものに
    混ざる（先に打ったものは、ログインの案内を出すプログラムが捨てることもある）"""
    ok = wait(ws, "/[$#] *$/.test((b=>b.getLine("
                  "b.baseY+b.cursorY).translateToString(true))(term.buffer.active))", 40)
    time.sleep(0.5)
    return ok

def ev(ws, expr):
    r = ws.cmd('Runtime.evaluate', expression=expr, returnByValue=True, awaitPromise=True)
    if 'exceptionDetails' in r: raise RuntimeError(r['exceptionDetails'].get('text'))
    return r.get('result', {}).get('value')

def key(ws, k, code=None, vk=None, shift=False, ctrl=False):
    p = dict(key=k, code=code or k, windowsVirtualKeyCode=vk or 0,
             nativeVirtualKeyCode=vk or 0,
             modifiers=(8 if shift else 0) | (2 if ctrl else 0))
    ws.cmd('Input.dispatchKeyEvent', type='keyDown', **p)
    ws.cmd('Input.dispatchKeyEvent', type='keyUp', **p)

def go(ws, path, sec=25):
    """OSC でファイラーを開き直し、描き終わるまで待つ。

    パスを見て待つだけだと、いま同じ場所に居るときに「もう真」で即座に
    抜けてしまい、古い一覧を掴む（実際にこれで不可解な失敗を踏んだ）。
    先に目印を潰してから待つ。"""
    ev(ws, "$('fpp').textContent='-'; rows=[]")
    ev(ws, f"term.write('\\x1b]9993;{path}\\x07')")
    return wait(ws, f"$('fpp').textContent==={path!r} && rows.length>0", sec)

def idle(ws, sec=15):
    """上りの列（pump）が空になるまで待つ。

    打鍵と貼り付けは onData → q → pump と非同期に流れるのに、テストが
    `api('/?cmd=w'...)` で送るものは直行する。**混ぜると追い越しが起きる** ——
    貼った文字列より先に ^C が着いて、貼ったものがプロンプトに残り、次に打った
    コマンドと繋がる（実際にこれで不可解な失敗を踏んだ）。直に送る前に通すこと"""
    return wait(ws, "!busy && q.length===0", sec)

def fake_once(ws, cmd, reply):
    """次に出る cmd=<cmd> の fetch を 1 本だけ reply（JS の式）にすり替える。
    式の中では a が fetch の引数。2 本目からは本物に通す。前段（プロキシ）の
    504 や、繋がらない・返ってこない接続を、サーバーに手を入れずに作るため"""
    ev(ws, """(()=>{const _f=window.fetch; let done=false;
       window.fetch=(...a)=>{ if(!done && String(a[0]).includes('cmd=%s')){ done=true;
         return %s; }
         return _f(...a); };})()""" % (cmd, reply))

def wait(ws, expr, sec=25, want=True):
    end = time.time() + sec
    while time.time() < end:
        try:
            if ev(ws, expr) == want: return True
        except Exception: pass
        time.sleep(0.2)
    return False

def click(ws, x, y, button='left', modifiers=0):
    for t in ('mousePressed', 'mouseReleased'):
        ws.cmd('Input.dispatchMouseEvent', type=t, x=x, y=y, button=button,
               clickCount=1, modifiers=modifiers)

def tap_input(ws):
    """端末から出て行く打鍵を window.__sent に貯める（onData は何本でも張れる）"""
    ev(ws, "window.__sent=''; term.onData(d=>window.__sent+=d); term.focus()")
sent = lambda ws: ev(ws, "JSON.stringify(window.__sent)")

# ---- IME ----
# 実機の IME は打鍵ごとに keyCode 229 の keydown を出してから変換を進める。
# CDP の imeSetComposition / insertText で compositionstart〜end を起こす
def key229(ws, type, code):
    ws.cmd('Input.dispatchKeyEvent', type=type, key='Process', code=code,
           windowsVirtualKeyCode=229, nativeVirtualKeyCode=229)

def k229(ws):
    key229(ws, 'rawKeyDown', 'KeyA')
    key229(ws, 'keyUp', 'KeyA')

def composing(ws, text):
    """変換を 1 段進める（確定しない）"""
    k229(ws)
    ws.cmd('Input.imeSetComposition', text=text, selectionStart=len(text), selectionEnd=len(text))

def compose(ws, steps, final):
    for s in steps: composing(ws, s)
    k229(ws); ws.cmd('Input.insertText', text=final)

def wide_space(ws, gap=0):
    """全角スペース（変換しない文字）。実機の順は keydown → input → keyup。
    gap は keydown から字が入るまでの間"""
    key229(ws, 'rawKeyDown', 'Space')
    if gap: time.sleep(gap)
    ws.cmd('Input.insertText', text='\u3000')
    key229(ws, 'keyUp', 'Space')
