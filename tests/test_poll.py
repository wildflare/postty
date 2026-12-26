#!/usr/bin/env python3
"""静かなシェルの保留（POLLSEC 秒）"""
import sys, time
from wt import POLLSEC, check, newsid, r, summary
from shell import boot, drain

print(f'== 11. 静かなシェルでは {POLLSEC} 秒保留して空応答 ==')
q = newsid()
oq = boot(q)
oq = drain(q, oq, 1.0)
t0 = time.time()
st, b, h = r(q, oq)
el = time.time() - t0
check(f'約{POLLSEC}秒保留 ({el:.1f}s)', POLLSEC - 1 <= el <= POLLSEC + 2, f'{el:.1f}s')
check('空応答', st == 200 and b == b'', (st, b[:20]))
check('X-Offset は据え置き', h.get('X-Offset') == str(oq), h.get('X-Offset'))

sys.exit(summary())
