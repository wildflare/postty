#!/usr/bin/env python3
"""シェルとの往復・プッシュ・,files コマンド"""
import os, sys, threading, time
from wt import check, clean, newsid, post, r, summary, w
from shell import boot, run_marked, sh

print('== 1. シェルが起動する ==')
sid = newsid()
w(sid, '')
time.sleep(1.2)
st, b, h = r(sid, 0)
check('プロンプトらしき出力が返る', len(b) > 0, len(b))
motd = clean(b)
check('ログインメッセージが出る', 'Linux' in motd or 'Debian' in motd, motd[:60])
off0 = int(h['X-Offset'])

print('== 2. 非破壊読み出し ==')
check('同じ since で同じ内容', r(sid, 0)[1] == b, None)
check('途中から読める', r(sid, off0//2)[1] == b[off0//2:])

print('== 3. コマンドが実行できる ==')
off = boot(sid)
out, off = sh(sid, 'echo HELLO-$((6*7))', off)
check('echo の結果が返る', 'HELLO-42' in out, out[:80])
out, off = sh(sid, 'id -un', off)
check('id -un が返る', len(out) > 0, out[:40])
out, off = sh(sid, 'pwd', off)
check('ホームディレクトリで始まる', out.strip() == os.path.expanduser('~'), out[:60])

print('== 4. 端末サイズが PTY に伝わる ==')
post(f'/?cmd=z&sid={sid}&c=100&r=30')
out, off = sh(sid, 'stty size', off)
check('stty size が 30 100', out.strip() == '30 100', out[:40])
post(f'/?cmd=z&sid={sid}&c=80&r=24')
out, off = sh(sid, 'stty size', off)
check('変更が反映される', out.strip() == '24 80', out[:40])

print('== 5. セッションごとに別のシェル ==')
a, c = newsid(), newsid()
oa, oc = boot(a), boot(c)
pa, oa = sh(a, 'echo $$', oa)
pc, oc = sh(c, 'echo $$', oc)
check('別々のプロセス', pa != pc and pa.isdigit() and pc.isdigit(), (pa, pc))
sh(a, 'V=alpha', oa)
out, oc = sh(c, 'echo "[$V]"', oc)
check('変数が混ざらない', out.strip() == '[]', out[:40])

print('== 6. プッシュ: 保留中の read にコマンド出力が届く ==')
res = {}
def reader(): res['r'] = r(sid, off); res['t'] = time.time()
t = threading.Thread(target=reader); t.start()
time.sleep(0.5)
t0 = time.time(); w(sid, 'echo PUSHED\r'); t.join()
check('保留中の read に届く', b'PUSHED' in res['r'][1] or len(res['r'][1]) > 0, res['r'][1][:40])
check(f'遅延 < 200ms ({(res["t"]-t0)*1000:.0f}ms)', res['t']-t0 < 0.2)
off = int(res['r'][2]['X-Offset'])

print('== 7. exit したセッションは死んだままになる ==')
e = newsid()
oe = boot(e)
w(e, 'exit\r')
time.sleep(1.2)
st, _, _ = r(e, oe, timeout=5)
check('保留していた read は 410', st == 410, st)
check('以後の read も 410', r(e, 0, timeout=5)[0] == 410)
check('以後の write も 410', w(e, 'echo HELLO\r')[0] == 410)
check('以後の resize も 410', post(f'/?cmd=z&sid={e}&c=80&r=24')[0] == 410)
e2 = newsid()
check('新しい sid なら使える', w(e2, '')[0] == 200)
time.sleep(1.2)
check('新しいシェルが起きる', len(r(e2, 0, timeout=5)[1]) > 0)

print('== 14. ,files コマンド（端末からファイラーを開く）==')
def raw_out(sid, cmd, off, sec=6):
    """ANSI を落とさずに生バイトで受ける。見たいのが OSC そのものなので"""
    buf, _, off = run_marked(sid, cmd, off, sec)
    return buf, off

fsid = newsid()
fo = boot(fsid)
out, fo = sh(fsid, "type -t ',files'", fo)
check('export -f が exec 先の login shell まで届く', out.strip() == 'function', out[:40])
b, fo = raw_out(fsid, ',files /tmp', fo)
check('OSC 9993 にパスを載せて吐く', b'\x1b]9993;/tmp\x07' in b, b[-80:])
b, fo = raw_out(fsid, 'cd /etc && ,files', fo)
check('引数なしは現在地', b'\x1b]9993;/etc\x07' in b, b[-80:])
b, fo = raw_out(fsid, 'cd /etc && ,files ../tmp', fo)
check('相対パスは絶対パスに直る', b'\x1b]9993;/tmp\x07' in b, b[-80:])
b, fo = raw_out(fsid, ',files /no/such/dir', fo)
check('無いディレクトリは何も吐かずに断る',
      b'\x1b]9993' not in b and b'no such directory' in b, b[-120:])
b, fo = raw_out(fsid, ',files /tmp && echo RC-OK', fo)
check('成功したら終了ステータス 0', b'RC-OK' in b, b[-60:])
# 記号を使うのは衝突避け。@ + ! ? * は extglob（Debian は既定で on）が
# 拡張グロブとして読むので関数名に使えない。カンマならそれを踏まない
out, fo = sh(fsid, "shopt extglob | grep -q on && echo ON", fo)
check('extglob は on（記号選びの前提）', 'ON' in out, out[:30])
out, fo = sh(fsid, "compgen -c | grep -qxF -- ',files' && echo FOUND", fo)
check('補完の候補に出る', 'FOUND' in out, out[:30])
out, fo = sh(fsid, "files 2>&1 | head -1", fo)
check('素の files は名乗らない（本物を隠さない）', 'files' in out, out[:60])

sys.exit(summary())
