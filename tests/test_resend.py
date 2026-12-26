#!/usr/bin/env python3
"""上りの通し番号（cmd=w の n=）。送り直しても、二重にも欠けもしないこと"""
import os, sys, time
from wt import check, newsid, post, summary, w
from shell import boot, sh

TEXT = ('X' * 99 + '\n') * 600                  # 60000B。tty が一度に受け取るのは 4096B まで
F = f'/tmp/wt-resend-{os.getpid()}.txt'

def nw(sid, n, body, timeout=60):
    """番号付きの cmd=w。戻りはステータス（時間切れで切ったら 0）"""
    return post(f'/?cmd=w&sid={sid}&n={n}', body, timeout=timeout)[0]

print('== 同じ番号は 1 回だけ ==')
sid = newsid(); off = boot(sid)
st = [nw(sid, 'aa.1', f'echo a >> {F}\r') for _ in range(3)]
check('何度送っても 200', st == [200] * 3, st)
nw(sid, 'aa.2', f'echo b >> {F}\r')
check('遅れて着いた古い番号も 200', nw(sid, 'aa.1', f'echo a >> {F}\r') == 200)
nw(sid, 'bb.1', f'echo c >> {F}\r')             # 読み込み直したページは 1 から数え直す
w(sid, f'echo d >> {F}\r'); w(sid, f'echo d >> {F}\r')
out, off = sh(sid, f'tr -d "\\n" < {F}; rm -f {F}', off)
check('書いたのは 1 回ずつ（番号が無ければ、そのつど）', out == 'abcdd', out)
for bad in ['1', '.1', 'aa.', 'aa.x', 'a b.1', 'x' * 40 + '.1']:
    st = nw(sid, bad.replace(' ', '%20'), 'x')
    check(f'n={bad[:10]!r} は 400', st == 400, st)

print('== 読まない相手に大きく貼り、返事を待ちきれずに送り直す ==')
w(sid, f'sleep 4; cat > {F}\r'); time.sleep(0.5)
st = [nw(sid, 'bb.2', TEXT, timeout=1) for _ in range(2)]
check('読み手が居ない間は返事が無い', st == [0, 0], st)
check('送り直すと、書き終わったところで 200', nw(sid, 'bb.2', TEXT) == 200)
nw(sid, 'bb.3', '\x04'); time.sleep(0.5)
out, off = sh(sid, f'wc -c < {F}; rm -f {F}', off, 10)
check('二重にも欠けもしない', out == '60000', out)

print('== 送り主が消えた ==')
w(sid, f'sleep 3; cat > {F}\r'); time.sleep(0.5)
check('切っても、受け取ったぶんは書き切る', nw(sid, 'bb.4', TEXT, timeout=1) == 0)
check('同じページの次の番号は、書き終わるまで 503', nw(sid, 'bb.5', 'x') == 503)
time.sleep(4)
check('書き終わったら次が通る', nw(sid, 'bb.5', '\x04') == 200); time.sleep(0.5)
out, off = sh(sid, f'wc -c < {F}; rm -f {F}', off, 10)
check('欠けない', out == '60000', out)
w(sid, 'sleep 3; cat > /dev/null\r'); time.sleep(0.5)
nw(sid, 'bb.6', TEXT, timeout=1); time.sleep(0.3)     # 切れたことが伝わるまで（ブラウザは 503 なら 1 秒おく）
t0 = time.time(); st = nw(sid, 'cc.1', '\n', timeout=10); el = time.time() - t0
check('別のページが来たら、前のページの残りは捨てて受け取る', st == 200, (st, f'{el:.1f}s'))
nw(sid, 'cc.2', '\x04')

sys.exit(summary())
