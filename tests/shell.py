"""PTY の向こうのシェルを相手にするテストの道具"""
import secrets, time
from wt import clean, r, w

def drain(sid, off, sec=1.0):
    """出るだけ読んで捨てる。新しい offset を返す"""
    end = time.time() + sec
    while time.time() < end:
        st, b, h = r(sid, off, timeout=2)
        off = int(h.get('X-Offset', off))
        if not b: break
    return off

def boot(sid):
    """シェルを起こし、エコーとプロンプトを止めて offset を返す"""
    w(sid, '')                                  # セッション作成 = シェル起動
    off = drain(sid, 0, 1.5)
    w(sid, "stty -echo; PS1=''; PS2=''\r")
    return drain(sid, off, 1.0)

def run_marked(sid, cmd, off, sec):
    """コマンドの後ろに目印を付けて流し、それが出るまで読む。
    戻りは (生バイト, 目印, 新offset)"""
    mark = 'E' + secrets.token_hex(4)
    w(sid, f'{cmd}; echo {mark}\r')
    buf = b''
    end = time.time() + sec
    while time.time() < end:
        st, b, h = r(sid, off, timeout=6)
        off = int(h.get('X-Offset', off)); buf += b
        if mark.encode() in buf: break
    return buf, mark, off

def sh(sid, cmd, off, sec=8):
    """コマンドを実行し、(ANSI を落とした出力, 新offset) を返す"""
    buf, mark, off = run_marked(sid, cmd, off, sec)
    return clean(buf).split(mark)[0].strip(), off
