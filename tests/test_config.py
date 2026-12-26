#!/usr/bin/env python3
"""起動時の設定（PT_FILES・PT_HOST・ポートの衝突）"""
import sys
from wt import PORT, check, req, summary
from spawn import spawn

print('== 15. PT_FILES（コマンド名を変える）==')
pr, port = spawn(PT_FILES='fm')
try:
    got = req('/?cmd=cfg&sid=x', tok=None, timeout=5,
              base=f'http://127.0.0.1:{port}')[1].decode().split()
    check('cfg が新しい名前を返す', got[2] == 'fm', got)
finally:
    pr.terminate(); pr.wait(timeout=5)

# 使えない文字は起動時に断る。黙って直したり切り詰めたりしない
for bad in ['files@', 'a;rm -rf /', 'x y']:
    pr, _ = spawn(PT_FILES=bad)
    out = pr.communicate(timeout=10)[0]
    check(f'PT_FILES={bad!r} は起動を断る',
          pr.returncode == 1 and 'PT_FILES' in out, (pr.returncode, out[:60]))
pr, _ = spawn(PT_FILES='')
check('PT_FILES が空なら「未設定」と同じで起動する', pr.poll() is None, pr.returncode)
pr.terminate(); pr.wait(timeout=5)

# PT_HOST を指定したらその値で案内する。localhost に置き換えていた頃は、
# LAN の IP を指定した人に「他所からは開けない URL」を渡していた
pr, port = spawn(PT_HOST='127.0.0.1')
pr.terminate()
out = pr.communicate(timeout=5)[0]
check('PT_HOST を指定したらその値で案内する', f'http://127.0.0.1:{port}/' in out, out[:120])

# 待ち受けに失敗したときは案内を出さないこと。順序が逆だと
# 「listening on ...」のあとに Error! が出て、読む側に嘘をつく
pr, _ = spawn(int(PORT))                     # テスト用サーバーが握っているポート
out = pr.communicate(timeout=10)[0]
check('使用中のポートなら起動を断る', pr.returncode == 1 and 'Error!' in out,
      (pr.returncode, out[:60]))
check('その場合 listening を出さない', 'listening on' not in out, out[:80])

sys.exit(summary())
