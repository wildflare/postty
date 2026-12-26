#!/usr/bin/env python3
"""切断・セッション上限・追い出し"""
import os, socket, subprocess, sys, threading, time
from wt import LOG, POLLSEC, PORT, TOK, WAIT, check, newsid, post, r, summary, w
from shell import boot, drain, sh

print('== fd が漏れない ==')
srv = os.environ['SRV_PID']
def fds(pid): return [os.readlink(f'/proc/{pid}/fd/{n}') for n in os.listdir(f'/proc/{pid}/fd')]

# forkpty は CLOEXEC を付けない。付け忘れると、あとから起きたシェルが先のセッションの
# PTY を握ったままになり、閉じても端末が消えない（前は漏れていた）
first, second = newsid(), newsid()
boot(first)
off = boot(second)
out, off = sh(second, 'readlink /proc/$$/fd/*', off)
check('シェルが他のセッションの PTY を継がない', '/dev/pts/' in out and 'ptmx' not in out, out)

def churn():
    """上限を超えるまでシェルを作り、使い終わった接続が閉じるのを待って fd を数える"""
    for _ in range(10): w(newsid(), '')
    time.sleep(1.0)
    return sorted(f for f in fds(srv) if not f.startswith('socket:'))
before = churn()
for _ in range(3): after = churn()
check('シェルを入れ替え続けても fd が増えない', len(after) == len(before), (len(before), len(after)))

# パスワードの照合は exec しない子がやる。継いだままだと、照合の間は誰かの接続や端末を
# 閉じても、子の写しで生き続ける（前はそうだった）
def children(): return set(subprocess.run(['pgrep', '-P', srv], capture_output=True, text=True).stdout.split())
shells = children()
busy = threading.Thread(target=post, args=('/?cmd=login&u=nosuchuser_zzz', b'x'))
busy.start()
time.sleep(0.5)
kid = children() - shells
std = [os.readlink(f'/proc/{srv}/fd/{n}') for n in (0, 1, 2)]
both = [set(fds(p)) - set(std) for p in [srv, *kid]]
held = [f for f in set.intersection(*both) if 'ptmx' in f or f.startswith('socket:')]
check('照合の子が、ほかの接続や端末を握らない', len(kid) == 1 and not held, held)
busy.join()

sid = newsid()
w(sid, '')

print('== 8. クライアント切断でサーバが落ちない ==')
# 返事を保留している 3 つ（read・write・ログイン）を抱えたまま TCP を切る。
# 後始末を誤ると落ちるか、request が 1 つずつ漏れる（漏れは make memcheck が見る）
def cut_off(path, body=b''):
    with socket.create_connection(('127.0.0.1', int(PORT))) as s:
        s.sendall(f'POST {path} HTTP/1.1\r\nHost: x\r\nX-Token: {TOK}\r\n'
                  f'Content-Length: {len(body)}\r\n\r\n'.encode() + body)
        time.sleep(0.3)
    time.sleep(0.3)
cut_off(f'/?cmd=r&sid={sid}&since=999999999')
w(sid, 'sleep 3; cat > /dev/null\r'); time.sleep(0.5)     # 3 秒は誰も読まない
cut_off(f'/?cmd=w&sid={sid}', b'X' * 60000)
cut_off('/?cmd=login&u=nosuchuser_zzz', b'x')
check('切断後もサーバ生存', post('/?cmd=ping')[1] == b'pong')

print('== 9. セッション上限を超えたら古いシェルを殺す ==')
for _ in range(12): w(newsid(), '')
time.sleep(0.8)
kids = subprocess.run(['pgrep','-P',srv,'bash'], capture_output=True, text=True).stdout.split()
check(f'シェルが MAXS=8 以下 ({len(kids)})', 0 < len(kids) <= 8, len(kids))

print('== 10. 元の cmd もそのまま動く ==')
check('cmd=ping -> pong', post('/?cmd=ping')[1] == b'pong')

# 知らない cmd で sess_get を呼ぶと、打ち間違いの 1 リクエストでシェルが 1 つ
# 起き、ついでに使用中のセッションを追い出してしまう。404 で止めること
ghost = newsid()
check('未知の cmd は 404', post(f'/?cmd=bogus&sid={ghost}')[0] == 404)
time.sleep(0.3)
check('未知の cmd はシェルを起こさない',
      f'[shell] {ghost}' not in open(LOG).read())

# 追い出しは、保留中の cmd=r を抱えたセッションにも起こる。手放す順序を
# 間違えると解放済みのタイマーを触る（ASan で出る）
print('-- 追い出し --')
victim = newsid()
w(victim, '')
time.sleep(1.0)
held = {}
th = threading.Thread(target=lambda: held.update(r=r(victim, 10**9, timeout=WAIT)))
th.start()
time.sleep(0.5)
for _ in range(12):                       # MAXS を超える数だけ作って押し出す
    w(newsid(), ''); time.sleep(0.05)
th.join(timeout=30)
check('保留中に追い出されても応答は返る', 'r' in held, held)
check('サーバーは生きている', post('/?cmd=ping')[1] == b'pong')

# 追い出されたあと（サーバーの入れ替え後も同じ）、クライアントは前の位置＝
# 大きな since のまま聞きにくる。新しいセッションは total=0 から始まるので、
# 保留に生の since を持つと flush_pend がいつまでも n=0 になり、新しいシェルの
# MOTD もプロンプトも届かない ＝ 画面が真っ白のまま固まる
print('-- 追い出されたあと、前の位置のまま聞きにこられるか --')
stale = newsid()
soff  = boot(stale)
w(stale, 'seq 1 900\r')
soff = drain(stale, soff, 3.0)
check('先に出力を溜めた（since が大きくなる）', soff > 3000, soff)
for _ in range(12):                       # この sid を押し出す
    w(newsid(), ''); time.sleep(0.05)
t0 = time.time()
st, b, h = r(stale, soff, timeout=WAIT)
el = time.time() - t0
check('前の位置のままでも新しいシェルの出力が届く',
      st == 200 and len(b) > 0 and el < POLLSEC - 5, (st, len(b), f'{el:.1f}s'))
check('返る位置は溜めた量まで巻き戻っている',
      int(h.get('X-Offset', -1)) < soff, (h.get('X-Offset'), soff))

sys.exit(summary())
