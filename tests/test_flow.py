#!/usr/bin/env python3
"""下りの背圧。読み手が遅くても欠けず、読み手が居なければ止まらない"""
import os, sys, tempfile, time
from wt import check, newsid, r, summary, w
from shell import boot

BUFSZ = 262144                                     # wt.h の BUFSZ
SIZE = 2_000_000
CMD = ("python3 -c \"import sys; sys.stdout.write(''.join('%07d,' % i for i in range("
       f"{SIZE // 8})))\"; echo END\r")
WANT = ''.join('%07d,' % i for i in range(SIZE // 8)).encode() + b'END'

print('== 窓（256KB）より大きな出力を、ゆっくり読む ==')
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

print('== 読むのをやめても、コマンドは最後まで進む ==')
with tempfile.TemporaryDirectory() as d:
    w(s, CMD.replace('echo END', f'touch {d}/done'))
    time.sleep(3)
    check('しばらくは読み手を待つ', not os.path.exists(f'{d}/done'))
    end = time.time() + 15
    while time.time() < end and not os.path.exists(f'{d}/done'): time.sleep(0.2)
    check('HOLDSEC（10 秒）で見切って流す', os.path.exists(f'{d}/done'))
    st, b, h = r(s, off, timeout=6)
    check('戻ってきたら最古から返る', st == 200 and int(h['X-Offset']) - len(b) > off)

sys.exit(summary())
