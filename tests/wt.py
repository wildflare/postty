#!/usr/bin/env python3
"""テストで共有する道具（HTTP クライアント・ANSI 除去・check / summary）。

tests/run.py がサーバーを立て、ここの環境変数を渡してくる。HTTP の投げ方や
エラーの握り方はここだけに置く（パーツごとに持つと、片方だけ直る）。
"""
import os, re, secrets, socket, time, urllib.parse, urllib.request, urllib.error

PORT = os.environ.get('PT_PORT', '')         # run.py が選んだ空きポート
POLLSEC = 45                                 # wt.h の POLLSEC と合わせること
WAIT    = POLLSEC + 15                       # 保留を待ちきれる長さ
B    = f'http://127.0.0.1:{PORT}'
TOK  = os.environ.get('PT_TOKEN', '')
LOG  = os.environ.get('LOG', '')             # サーバーのログ

# OSC（ESC ] … BEL / ST）、CSI、文字集合指定。端末の出力を素のテキストに戻す
ANSI = re.compile(rb'\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[[0-9;?]*[a-zA-Z]|\x1b[()][B0]')

def clean(b):  return ANSI.sub(b'', b).replace(b'\r', b'').decode('utf-8', 'replace')
def newsid():  return secrets.token_hex(8)

def req(path, body=b'', method='POST', tok=TOK, timeout=WAIT, base=None):
    """HTTP を 1 本投げて (ステータス, 本文, ヘッダ) を返す。
    繋がらない・途中で切られたときは (0, 理由, {})。tok が偽ならヘッダを付けない。

    サーバーは返事を最大 POLLSEC 秒保留するので、タイムアウトは失敗ではなく
    ふつうに起こる。例外にせず (0, 理由) で返し、呼び手が判断する。"""
    if isinstance(body, str): body = body.encode()
    q = urllib.request.Request((base or B) + path, data=body, method=method,
                               headers={'X-Token': tok} if tok else {})
    try:
        with urllib.request.urlopen(q, timeout=timeout) as f:
            return f.status, f.read(), dict(f.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), dict(e.headers)
    except (urllib.error.URLError, ConnectionError, OSError) as e:
        return 0, str(e).encode(), {}

def post(path, body=b'', timeout=WAIT): return req(path, body, timeout=timeout)

# cmd=w / cmd=r。返す形は post と同じ (ステータス, 本文, ヘッダ) —— X-Offset そのものを
# 確かめているテストがあるので、ヘッダを隠さないこと
def w(sid, body=b'', timeout=WAIT): return post(f'/?cmd=w&sid={sid}', body, timeout=timeout)
def r(sid, off, timeout=WAIT):
    return post(f'/?cmd=r&sid={sid}&since={off}', timeout=timeout)

def raw(path, tok=None, body=b'', timeout=5):
    """ステータスだけ見る。tok を渡さなければトークン無し"""
    return req(path, body, tok=tok, timeout=timeout)[0]

def get(path, tok=TOK):
    """ダウンロードはブラウザからは <a> の GET で来る。同じ経路で試す"""
    return req(path, None, 'GET', tok, 20)

def enc(x): return urllib.parse.quote(x, safe='')

def free_port():
    """空きポートを 1 つ借りる。決め打ちにすると、他所のサービスや前回の残りに繋いで
    不可解に失敗する（どちらも実際に踏んだ）"""
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]

def listening(port, proc, sec=10):
    """proc が port で待ち始めるまで待つ。先に終わったら False"""
    end = time.time() + sec
    while time.time() < end and proc.poll() is None:
        with socket.socket() as s:
            if s.connect_ex(('127.0.0.1', port)) == 0: return True
        time.sleep(0.05)
    return False

_ok = _fail = 0
def check(name, cond, detail=''):
    global _ok, _fail
    if cond: _ok += 1;  print(f'  ok   {name}')
    else:    _fail += 1; print(f'  FAIL {name}  {detail}')

def summary():
    """結果を出して終了コードを返す"""
    print(f'=== {_ok} ok, {_fail} fail ===')
    return 1 if _fail else 0
