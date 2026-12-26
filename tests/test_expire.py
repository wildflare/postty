#!/usr/bin/env python3
"""ログインの期限（PT_EXPIRE）と、トークンの置き場が埋まったとき"""
import sys, tempfile, time
from spawn import fake_pam, spawn
from wt import check, newsid, req, summary

def on(port):
    """そのポートのサーバーへの (ログイン, 確かめ)"""
    base = f'http://127.0.0.1:{port}'
    def login(pw='ok'):
        st, b, _ = req('/?cmd=login&u=me', pw, tok=None, base=base)
        return b.decode() if st == 200 else st
    return login, lambda tok, path='/?cmd=ping': req(path, tok=tok, base=base)[:2]

with tempfile.TemporaryDirectory() as d:
    pam = fake_pam(d)

    print('== ログインの期限 ==')
    pr, port = spawn(PT_EXPIRE='3', PT_TOKEN='script-token', **pam)
    try:
        login, use = on(port)
        tok = login()
        check('ログインでトークンを貰える', isinstance(tok, str) and len(tok) == 32, tok)
        check('違うパスワードは断る', login('no') == 401)
        live = []
        for _ in range(5):                       # 期限の 3 秒を越えて使い続ける
            live.append(use(tok)[0]); time.sleep(1)
        check('使っている間は切れない', live == [200] * 5, live)
        idle = login()
        time.sleep(3.5)
        check('使わずに期限が過ぎたら 401', use(tok)[0] == 401)
        check('一度も使わなくても切れる', use(idle)[0] == 401)
        check('切れたものは、使おうとしても戻らない', use(tok)[0] == 401)
        check('入り直せば使える', use(login())[0] == 200)
        check('PT_TOKEN は切れない', use('script-token')[0] == 200)
    finally:
        pr.terminate(); pr.wait(timeout=5)

    print('== 置き場が埋まったとき ==')
    pr, port = spawn(**pam)
    try:
        login, use = on(port)
        busy, unused = login(), login()
        for _ in range(40):                      # MAX_TOKENS（32）より多く
            last = login()
            use(busy)
        check('使い続けているものは追い出されない', use(busy)[0] == 200)
        check('使っていないものから潰す', use(unused)[0] == 401)
        check('最後のログインは使える', use(last)[0] == 200)

        print('== シェルの番号（cmd=z の答え）==')
        z = lambda sid: use(last, f'/?cmd=z&sid={sid}&c=80&r=24')
        a, b = newsid(), newsid()
        first = z(a)
        check('番号が返る', first[0] == 200 and len(first[1]) == 8, first)
        check('同じシェルなら同じ番号', z(a) == first)
        check('別のシェルは別の番号', z(b)[1] != first[1])
    finally:
        pr.terminate(); pr.wait(timeout=5)

print('== PT_EXPIRE の誤り ==')
for bad in ['0', '-5', '12h', '99999999999']:
    pr, _ = spawn(PT_EXPIRE=bad)
    out = pr.communicate(timeout=10)[0]
    check(f'PT_EXPIRE={bad!r} は起動を断る', pr.returncode == 1 and 'PT_EXPIRE' in out,
          (pr.returncode, out[:60]))

sys.exit(summary())
