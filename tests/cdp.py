"""Chrome DevTools Protocol を直接叩く最小のクライアント。

ブラウザ自動化のライブラリを増やしたくないので、WebSocket のハンドシェイクと
フレームだけ自前で書いてある。"""
import base64, json, os, shutil, signal, socket, struct, subprocess, tempfile, time
import urllib.request
from wt import free_port

class WS:
    def __init__(self, url):
        hostport, path = url[5:].split('/', 1)
        host, port = hostport.split(':')
        self.s = socket.create_connection((host, int(port)), timeout=30)
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall((f'GET /{path} HTTP/1.1\r\nHost: {hostport}\r\n'
                        f'Upgrade: websocket\r\nConnection: Upgrade\r\n'
                        f'Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n').encode())
        buf = b''
        while b'\r\n\r\n' not in buf: buf += self.s.recv(4096)
        assert b'101' in buf.split(b'\r\n')[0], buf[:200]
        self.buf = buf.split(b'\r\n\r\n', 1)[1]
        self.id = 0
        self.ev = []                   # id の付かない通知（Network.* など）を貯める
    def _rd(self, n):
        while len(self.buf) < n:
            d = self.s.recv(65536)
            if not d: raise EOFError('closed')
            self.buf += d
        out, self.buf = self.buf[:n], self.buf[n:]
        return out
    def send(self, obj):
        data = json.dumps(obj).encode()
        h = bytearray([0x81]); n = len(data)
        if n < 126: h.append(0x80 | n)
        elif n < 65536: h.append(0x80 | 126); h += struct.pack('>H', n)
        else: h.append(0x80 | 127); h += struct.pack('>Q', n)
        m = os.urandom(4); h += m
        self.s.sendall(bytes(h) + bytes(b ^ m[i % 4] for i, b in enumerate(data)))
    def recv(self):
        while True:
            b0, b1 = self._rd(2)
            ln = b1 & 0x7f
            if ln == 126: ln = struct.unpack('>H', self._rd(2))[0]
            elif ln == 127: ln = struct.unpack('>Q', self._rd(8))[0]
            pay = self._rd(ln)
            if b0 & 0x0f == 1: return json.loads(pay)      # text 以外は読み飛ばす
    def cmd(self, method, **params):
        self.id += 1
        self.send({'id': self.id, 'method': method, 'params': params})
        while True:
            m = self.recv()
            if m.get('id') == self.id:
                if 'error' in m: raise RuntimeError(f'{method}: {m["error"]}')
                return m.get('result', {})
            if 'method' in m: self.ev.append(m)
    def drain(self, sec):
        """通知だけを sec 秒ぶん受け取る。要求と応答が非同期なので明示的に回す"""
        end = time.time() + sec
        while time.time() < end:
            self.s.settimeout(0.3)
            try: m = self.recv()
            except Exception: continue
            if 'method' in m: self.ev.append(m)
        self.s.settimeout(30)

# 本番のブラウザと同じく WebGL で描かせる。ただし CPU で（SwiftShader）——
# Pi 4 に GPU はあるが、ドライバ（vc4-kms-v3d）を有効にしておらず /dev/dri が無い。
# WT_DOM=1 なら GPU を切り、WebGL が無いときの DOM の描き方を見る
DOM = os.environ.get('WT_DOM') == '1'
GPU = ['--disable-gpu'] if DOM else ['--enable-unsafe-swiftshader', '--use-angle=swiftshader']

def launch(url, lang='en-US'):
    """chromium を起こしてページを開く。lang はブラウザの言語（ページの言葉が決まる）。戻りは (プロセス, WS, プロファイルの置き場)"""
    profile = tempfile.mkdtemp(prefix='wt-chromium-')
    port = free_port()
    # password-store: デスクトップのある環境では、最初の通信の前に鍵束（keyring）の返事を
    # 待ち続けて、どのページも開けなくなる
    p = subprocess.Popen(['chromium', '--headless', '--no-sandbox', '--password-store=basic', *GPU,
                          f'--remote-debugging-port={port}', f'--user-data-dir={profile}',
                          '--window-size=1200,800', f'--accept-lang={lang}', url],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, env={**os.environ, 'TMPDIR': profile})
    for _ in range(120):
        try:
            j = json.load(urllib.request.urlopen(f'http://127.0.0.1:{port}/json/list', timeout=2))
            t = [x for x in j if x.get('type') == 'page' and x.get('webSocketDebuggerUrl')]
            if t: return p, WS(t[0]['webSocketDebuggerUrl']), profile
        except Exception: pass
        time.sleep(0.25)
    quit_browser(p, profile)
    raise SystemExit('chromium が起動しない')

def quit_browser(p, profile):
    """chromium を子プロセスごと止めて、置き場を消す。親だけを止めると、残った子が
    まだ書いていて消し損ね、/tmp に溜まっていく"""
    os.killpg(p.pid, signal.SIGKILL)
    p.wait(timeout=10)
    for _ in range(20):
        shutil.rmtree(profile, ignore_errors=True)
        if not os.path.exists(profile): return
        time.sleep(0.1)
