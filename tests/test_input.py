#!/usr/bin/env python3
"""上りの上限と背圧"""
import sys, threading, time
from wt import check, newsid, post, summary, w
from shell import boot, drain, sh

print('== 12.4 入力の検証 ==')
sidv = newsid()
w(sidv, ''); time.sleep(1.0)
st, _, _ = post(f'/?cmd=w&sid={sidv}', b'A'*65535)
check('64KB 未満の書き込みは通る', st == 200, st)
st, _, _ = post(f'/?cmd=w&sid={sidv}', b'A'*65536)
check('上限を超えたら 413（黙って切り詰めない）', st == 413, st)
st, _, _ = post(f'/?cmd=r&sid={"x"*20}&since=0', timeout=5)
check('長すぎる sid は 400', st == 400, st)
st, _, _ = post('/?cmd=r&since=0', timeout=5)
check('sid なしも 400', st == 400, st)

print('== 12.6 上りの背圧（PTY が受け取り切るまで返事を保留する）==')
# PTY マスタは非ブロッキング。tty の入力バッファが埋まると write は EAGAIN を
# 返す。以前はそこで諦めて残りを黙って捨てており、大きな貼り付けが 4096 バイト
# 単位で欠けた。捨てずに返事を保留すると、ブラウザ側に背圧が掛かる。
# 「3 秒読まない → そのあと全部読む」を 1 行で作り、保留と欠けの両方を見る
sidb = newsid(); ob = boot(sidb)
w(sidb, 'sleep 3; cat > /tmp/wt-back.txt\r'); time.sleep(0.8)
t0 = time.time(); stb = w(sidb, ('X' * 99 + '\n') * 600)[0]   # 60000B
el = time.time() - t0
check('読み手が居ない間は cmd=w の返事を保留する', stb == 200 and el > 1.0,
      (stb, f'{el:.1f}s'))
w(sidb, '\x04'); time.sleep(0.5)                              # cat を閉じる
outb, ob = sh(sidb, 'wc -c < /tmp/wt-back.txt; rm -f /tmp/wt-back.txt', ob, 10)
check('書いたぶんは 1 バイトも欠けない', '60000' in outb, outb[-60:])
# 上りは 1 本ずつ（SPEC 4 章）。書き終わる前に次が来たら断る —— 受け取ると
# 順序が入れ替わり、書き残しを上書きしてしまう
w(sidb, 'sleep 3; cat > /dev/null\r'); time.sleep(0.8)
th = threading.Thread(target=lambda: w(sidb, ('Z' * 99 + '\n') * 600))
th.start(); time.sleep(0.5)
check('保留中に来た 2 本目の cmd=w は 503', w(sidb, 'x')[0] == 503, '2 本目')
th.join(); w(sidb, '\x04'); time.sleep(0.5); ob = drain(sidb, ob, 1.0)

sys.exit(summary())
