#!/usr/bin/env python3
"""認証・ページの配信・cmd=cfg・PAM のログイン"""
import glob, os, socket, sys, time, urllib.request
from wt import B, TOK, check, newsid, post, raw, req, summary

print('== 12. 認証 ==')
check('トークン無しは 401', raw('/?cmd=ping', None) == 401)
check('誤ったトークンは 401', raw('/?cmd=ping', 'wrong') == 401)
check('同じ長さで1文字違いも 401', raw('/?cmd=ping', 'X'+TOK[1:]) == 401)
check('正しいトークンは 200', raw('/?cmd=ping', TOK) == 200)
check('クエリ ?t= でも通る', post(f'/?cmd=ping&t={TOK}')[1] == b'pong')
check('シェル操作も認証必須', raw(f'/?cmd=w&sid={newsid()}', None) == 401)
check('ページ自体は認証不要', raw('/', None) == 200)
# build/page.h は sed で build/page.html を C の文字列に変換したもの。行末の \n を落とすと
# 配信 HTML が 1 行になり、JS の // コメントが以降を飲み、折り返した文の単語が
# 繋がる。原本を見ても気づけないので、丸ごと突き合わせて固定しておく
_served = urllib.request.urlopen(B+'/', timeout=10).read().removeprefix(b'\xef\xbb\xbf')
_src = open('build/page.html','rb').read()
check('配信 HTML が build/page.html と 1 バイトも違わない', _served == _src,
      f'配信 {len(_served)}B / 原本 {len(_src)}B')
# 直してサーバーを入れ替えても、ブラウザが古いページを掴んだままだと直らない
for _n, _p in [('ページ', '/'), ('cfg', '/?cmd=cfg&sid=x'), ('ping', '/?cmd=ping')]:
    _cc = req(_p, tok=TOK)[2].get('Cache-Control')
    check(f'{_n} は取っておかせない (no-store)', _cc == 'no-store', _cc)
# css と js は build の時に差し込まれる。index.html への書き忘れと、古い build を見つける
_parts = sorted(glob.glob('web/css/*.css') + glob.glob('web/js/*.js'))
_lost = [p for p in _parts if open(p,'rb').read() not in _served]
check('web/ の css と js が全部ページに入っている', len(_parts) > 10 and not _lost, _lost)
check('cmd 無しは HTML', b'xterm' in _served)
check('フォント指定の入力欄がある', b'id="ff"' in _served and b'id="fs"' in _served)

print('== 12.5 ワーカーの振り分け (cmd=cfg) ==')
st, p, _ = post(f'/?cmd=cfg&sid={newsid()}')
parts = p.decode().strip().split()
check('cfg はポート・ホスト名・コマンド名を返す',
      st == 200 and len(parts) == 3 and (parts[0].isdigit() or parts[0] == '-'),
      (st, p[:40]))
check('ホスト名が一致', parts[1] == socket.gethostname(), parts[1:])
check('ファイラーのコマンド名が載る', parts[2] == ',files', parts[2:])
s1 = newsid()
check('同じ sid は常に同じポート',
      post(f'/?cmd=cfg&sid={s1}')[1] == post(f'/?cmd=cfg&sid={s1}')[1])
# 数を返すと、nginx の裏（ブラウザから見えるポートが違う）でページが :22889 へ飛ぶ
check('ワーカー1個なら "-"（移らなくてよい）',
      post(f'/?cmd=cfg&sid={newsid()}')[1].decode().split()[0] == '-')
check('認証なしでも答える', raw('/?cmd=cfg&sid=x', None) == 200)

print('== 16. ログイン (PAM) ==')
def login(u, pw):                         # PAM は失敗に 3 秒前後かかる
    return raw(f'/?cmd=login&u={u}', body=pw, timeout=30)

check('ユーザー名なしは即 401', raw('/?cmd=login', body=b'x', timeout=30) == 401)
t0 = time.time()
check('誤ったパスワードは 401', login(os.environ.get('USER', 'user'), b'definitely-wrong-xyz') == 401)
el = time.time() - t0
check(f'PAM の遅延ぶん時間がかかる ({el:.1f}s)', el > 1.0, f'{el:.1f}s')
check('存在しないユーザーも 401', login('nosuchuser_zzz', b'x') == 401)
# 5 回失敗すると 429。PAM が 1 回 3 秒前後かかるので時間がかかる
for _ in range(4): login('nosuchuser_zzz', b'x')
check('連続失敗で 429', login('nosuchuser_zzz', b'x') == 429)

sys.exit(summary())
