#!/usr/bin/env python3
"""下りの背圧。読み手が遅くても欠けず、読み手が居なければ止まらない"""
import base64, http.client, os, re, socket, sys, tempfile, time, zlib
from wt import PORT, TOK, check, newsid, post, r, summary, w
from shell import boot

BUFSZ = 524288                                     # wt.h の BUFSZ
SIZE = 2_000_000
CMD = ("python3 -c \"import sys; sys.stdout.write(''.join('%07d,' % i for i in range("
       f"{SIZE // 8})))\"; echo END\r")
WANT = ''.join('%07d,' % i for i in range(SIZE // 8)).encode() + b'END'

print('== 窓（512KB）より大きな出力を、ゆっくり読む ==')
s = newsid(); off = boot(s)
w(s, CMD)
time.sleep(1.5)                                    # 窓が埋まりきるまで読まない
buf = b''; jumps = 0; end = time.time() + 40
while time.time() < end and b'END' not in buf[-20:]:
    st, b, h = r(s, off, timeout=6)
    nxt = int(h.get('X-Offset', off))
    jumps += nxt - len(b) != off
    off = nxt; buf += b
    time.sleep(0.03)
check('位置が 1 度も飛ばない', jumps == 0, jumps)
check('2MB が 1 バイトも欠けない', WANT in buf, (len(buf), len(WANT)))

print('== 大きな出力を 1 本の接続で取り続けて、1 往復ごとに止まらない ==')
# 返事の切れ端が相手の受け取りの知らせ（約 40ms 遅れる）を待つと、1 往復が 44ms になる（TCP_NODELAY。route.c）
c = http.client.HTTPConnection('127.0.0.1', int(PORT), timeout=20)
w(s, 'head -c 3000000 /dev/zero | tr "\\0" x; echo\r')
took = []; most = 0; end = time.time() + 20; got = 0
while got < 3_000_000 and time.time() < end:
    t = time.time()
    c.request('POST', f'/?cmd=r&sid={s}&since={off}', headers={'X-Token': TOK})
    h = c.getresponse(); b = h.read(); off = int(h.headers['X-Offset'])
    took.append(time.time() - t); got += len(b); most = max(most, len(b))
    time.sleep(0.02)                               # 次までに出力をためさせて、返事を大きくする
took.sort()
check('1 往復の中央値が 20ms より短い', len(took) > 5 and took[len(took) // 2] < 0.02,
      (len(took), took[len(took) // 2]))
check('1 回に 64KB より多く返る', most > 65536, most)

print('== 前の返事を受け取り終わる前に次を頼む（got= は受け取り終えた位置） ==')
w(s, CMD); time.sleep(1.5)                         # 窓が埋まる
first = off; buf = b''; short = 0; end = time.time() + 20
while time.time() < end and b'END' not in buf[-20:]:
    st, b, h = post(f'/?cmd=r&sid={s}&since={off}&got={max(first, off - 262144)}', timeout=3)
    if st != 200: short += 1; break                # 窓が埋まったまま待たされた
    off = int(h['X-Offset']); buf += b
check('窓が埋まっていても待たされず、欠けない', short == 0 and WANT in buf, (short, len(buf)))

print('== 回線が遅ければ、大きな返事を縮めて送る ==')
def slow_read(n, rate, gz=True):
    """n バイト出させ、毎秒 rate バイトで受け取る。(中身, 縮めた返事の数, そのままの大きな返事の数)"""
    global off
    w(s, f'head -c {n} /dev/urandom | base64 -w0; echo; echo EN""D\r')
    data = b''; zipped = plain = 0; end = time.time() + 40
    while b'\nEND' not in data[-40:] and time.time() < end:
        k = socket.socket(); k.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 16384)
        k.setsockopt(socket.IPPROTO_TCP, socket.TCP_MAXSEG, 1400)      # ループバックの 64KB では、送る側が全部ためてしまう
        k.settimeout(5); k.connect(('127.0.0.1', int(PORT)))
        k.sendall(f'POST /?cmd=r&sid={s}&since={off} HTTP/1.0\r\nX-Token: {TOK}\r\nContent-Length: 0\r\n'
                  f'{"Accept-Encoding: gzip" if gz else "X-A: b"}\r\n\r\n'.encode())
        raw = b''
        while part := k.recv(16384):
            raw += part; time.sleep(len(part) / rate)
        k.close()
        head, body = raw.split(b'\r\n\r\n', 1)
        off = int(re.search(rb'X-Offset: (\d+)', head)[1])
        if b'Content-Encoding: gzip' in head: zipped += 1; body = zlib.decompress(body, 31)
        elif len(body) > 32768: plain += 1
        data += body
    return data, zipped, plain
data, zipped, plain = slow_read(1_500_000, 2e6)
got = re.search(rb'([A-Za-z0-9+/=]{1000000,})', data)
check('遅い相手には、途中から縮めて送る', zipped > 0, (zipped, plain))
check('中身は同じ', got and len(base64.b64decode(got[1])) == 1_500_000, len(data))
data, zipped, plain = slow_read(600_000, 2e6, gz=False)
check('読めない相手には縮めない', zipped == 0 and b'\nEND' in data, (zipped, plain))

print('== 上限で切れたときだけ、終わりの位置を知らせる ==')
w(s, "seq 1 110000; echo ''QQ\r"); time.sleep(2)
st, b, h = r(s, 0, timeout=6); first = int(h['X-Offset']); end1 = int(h.get('X-End', 0))
check('続きがあるときは付く', len(b) == 262144 and end1 > first, (len(b), first, end1))
st, b, h = r(s, end1 - 100, timeout=6)
check('終わりまで返したときは付かない', int(h['X-Offset']) == end1 and 'X-End' not in h, (end1, h.get('X-Offset'), h.get('X-End')))
off = end1

print('== 読むのをやめても、コマンドは最後まで進む ==')
with tempfile.TemporaryDirectory() as d:
    w(s, CMD.replace('echo END', f'touch {d}/done'))
    time.sleep(3)
    check('しばらくは読み手を待つ', not os.path.exists(f'{d}/done'))
    end = time.time() + 15
    while time.time() < end and not os.path.exists(f'{d}/done'): time.sleep(0.2)
    check('HOLDSEC（10 秒）で見切って流す', os.path.exists(f'{d}/done'))
    st, b, h = r(s, off, timeout=6)
    check('戻ってきたら最古から返り、飛んだことを知らせる',
          st == 200 and int(h['X-Offset']) - len(b) == int(h.get('X-From', 0)) > off, h)

sys.exit(summary())
