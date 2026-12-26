#!/usr/bin/env python3
"""ファイラー: 一覧・ダウンロード・アップロード"""
import json, os, secrets, shutil, sys, tempfile
from wt import TOK, check, enc, get, post, raw, req, summary

D = tempfile.mkdtemp(prefix='wt-filer-')
try:
    os.mkdir(f'{D}/sub')
    open(f'{D}/a.txt','w').write('hello')
    BIN_DATA = bytes(range(256)) * 400                     # 102400 バイト、全バイト値
    open(f'{D}/bin.dat','wb').write(BIN_DATA)
    open(f'{D}/日本語 名前.txt','w').write('utf8')
    open(f'{D}/empty','w').close()

    print('-- 一覧 --')
    st, b, h = post('/?cmd=ls')
    j = json.loads(b)
    check('p なしはホームを返す', st == 200 and j['path'] == os.path.expanduser('~'),
          (st, j.get('path')))
    check('Content-Type が JSON', 'json' in h.get('Content-Type',''), h.get('Content-Type'))

    st, b, _ = post(f'/?cmd=ls&p={enc(D)}')
    j = json.loads(b)
    names = [e['n'] for e in j['e']]
    check('作ったものが全部出る', st == 200 and sorted(names) ==
          sorted(['sub','a.txt','bin.dat','日本語 名前.txt','empty']), names)
    check('ディレクトリが先頭', names[0] == 'sub' and j['e'][0]['d'] == 1, names[:2])
    check('サイズが合う', [e['s'] for e in j['e'] if e['n']=='bin.dat'] == [len(BIN_DATA)])
    check('mtime が入っている', all(e['m'] > 0 for e in j['e']))
    check('親が取れる', j['up'] == os.path.dirname(D), j['up'])
    check('日本語のファイル名が壊れない', '日本語 名前.txt' in names)

    st, b, _ = post('/?cmd=ls&p=/')
    check('/ の親は / (上へ辿り続けても破綻しない)', json.loads(b)['up'] == '/')
    check('相対パスも realpath で正規化される',
          json.loads(post(f'/?cmd=ls&p={enc(D + "/sub/..")}')[1])['path'] == os.path.realpath(D))
    check('無いディレクトリは 404', post('/?cmd=ls&p=/no/such/dir/zzz')[0] == 404)
    check('ファイルを ls すると 403', post(f'/?cmd=ls&p={enc(D)}/a.txt')[0] == 403)
    check('トークン無しは 401', raw(f'/?cmd=ls&p={enc(D)}', None) == 401)

    # ファイル名は「NUL と / 以外なら何でも入る」ただのバイト列で、UTF-8 とは
    # 限らない。壊れたまま JSON に載せると本文全体が UTF-8 として壊れ、一覧が
    # まるごと開けなくなる。読めないバイトは '?' に落として、必ず開ける形にする
    print('-- 名前が UTF-8 として壊れているファイル --')
    BAD = tempfile.mkdtemp(prefix='wt-bad-')
    try:
        bad = [b'\xff\xfe',          # そもそも UTF-8 の開始バイトでない
               b'\xc3',               # 2 バイト目が足りない
               b'\xc0\xaf',          # 冗長な符号化（"/" を 2 バイトで書いたもの）
               b'\xed\xa0\x80',     # サロゲート（UTF-8 では書けない範囲）
               b'\xf4\x90\x80\x80']  # U+10FFFF より大きい
        for nm in bad:
            open(os.path.join(os.fsencode(BAD), nm), 'wb').close()
        st, body, _ = post(f'/?cmd=ls&p={enc(BAD)}')
        check('200 で返る', st == 200, st)
        try:
            body.decode()          # 厳密な UTF-8 として読めること
            j = json.loads(body)
        except (UnicodeDecodeError, ValueError) as e:
            j = None
            check('本文が正しい UTF-8 の JSON', False, e)
        if j is not None:
            check('本文が正しい UTF-8 の JSON', True)
            check('壊れた名前でも全部並ぶ', len(j['e']) == len(bad), j['e'])
            check('読めないバイトは ? に置き換わる',
                  all('?' in e['n'] for e in j['e']), [e['n'] for e in j['e']])
    finally:
        shutil.rmtree(BAD, ignore_errors=True)

    print('-- ダウンロード --')
    st, b, h = get(f'/?cmd=dl&p={enc(D)}/bin.dat')
    check('バイナリが 1 バイトも変わらない', st == 200 and b == BIN_DATA, (st, len(b)))
    check('Content-Length が付く', h.get('Content-Length') == str(len(BIN_DATA)))
    st, b, h = get(f'/?cmd=dl&p={enc(D + "/日本語 名前.txt")}')
    cd = h.get('Content-Disposition','')
    check('日本語名は filename* に載る',
          st == 200 and "filename*=UTF-8''%E6%97%A5%E6%9C%AC%E8%AA%9E%20%E5%90%8D%E5%89%8D.txt" in cd, cd)
    check('ASCII の控えも付く', 'filename="' in cd, cd)
    st, b, h = req(f'/?cmd=dl&p={enc(D)}/bin.dat', None, 'HEAD', TOK, 5)
    check('HEAD は長さだけ返して終わる', (st, b, h.get('Content-Length')) == (200, b'', str(len(BIN_DATA))), (st, b[:40]))
    check('空ファイルも 200 で返る', get(f'/?cmd=dl&p={enc(D)}/empty')[:2] == (200, b''))
    check('ディレクトリは 403', get(f'/?cmd=dl&p={enc(D)}')[0] == 403)
    check('無いファイルは 404', get(f'/?cmd=dl&p={enc(D)}/nope')[0] == 404)
    check('トークン無しは 401', get(f'/?cmd=dl&p={enc(D)}/a.txt', tok=None)[0] == 401)
    check('?t= でも通る (リンクはヘッダを付けられない)',
          get(f'/?cmd=dl&p={enc(D)}/a.txt&t={enc(TOK)}', tok=None)[:2] == (200, b'hello'))

    print('-- アップロード --')
    check('作られる', post(f'/?cmd=ul&p={enc(D)}&n=up.txt&off=0', b'written')[0] == 200)
    check('中身が合う', open(f'{D}/up.txt','rb').read() == b'written')
    post(f'/?cmd=ul&p={enc(D)}&n=up.txt&off=0', b'ab')
    check('off=0 は作り直し (前の中身が残らない)', open(f'{D}/up.txt','rb').read() == b'ab')

    CH = 1048576                                   # wt.h の ULCHUNK / web/js/upload.js の CHUNK
    big = bytes(secrets.token_bytes(1024)) * 2500   # 約 2.4MB = 3 かたまり
    for off in range(0, len(big), CH):
        st, _, _ = post(f'/?cmd=ul&p={enc(D)}&n=big.dat&off={off}', big[off:off+CH])
        if off == 0: check('かたまり off=0 が 200', st == 200, st)
    check('分割して送ったものが元通りに繋がる', open(f'{D}/big.dat','rb').read() == big,
          len(open(f'{D}/big.dat','rb').read()))
    check('空ファイルも上げられる',
          post(f'/?cmd=ul&p={enc(D)}&n=zero&off=0', b'')[0] == 200
          and os.path.getsize(f'{D}/zero') == 0)
    check('日本語のファイル名で上げられる',
          post(f'/?cmd=ul&p={enc(D)}&n={enc("あ い.txt")}&off=0', b'ok')[0] == 200
          and open(f'{D}/あ い.txt','rb').read() == b'ok')

    check('名前に / があると 400', post(f'/?cmd=ul&p={enc(D)}&n={enc("../evil")}&off=0', b'x')[0] == 400)
    check('.. そのものも 400', post(f'/?cmd=ul&p={enc(D)}&n=..&off=0', b'x')[0] == 400)
    check('名前が空だと 400', post(f'/?cmd=ul&p={enc(D)}&n=&off=0', b'x')[0] == 400)
    check('置き場が無ければ 404', post(f'/?cmd=ul&p=/no/such/dir/zzz&n=a&off=0', b'x')[0] == 404)
    check('負の off は 400', post(f'/?cmd=ul&p={enc(D)}&n=a.txt&off=-1', b'x')[0] == 400)
    check('トークン無しは 401', raw(f'/?cmd=ul&p={enc(D)}&n=a.txt&off=0', None) == 401)
    check('上限を超える本文は弾かれる (黙って切り詰めない)',
          post(f'/?cmd=ul&p={enc(D)}&n=huge&off=0', b'x' * (CH + 200000))[0] != 200)

    print('-- フォルダごと上げる（d と cmd=md）--')
    # ブラウザは木を辿って 1 ファイルずつ送ってくる。途中のフォルダはまだ無いので、
    # d を見て作りながら降りるところまでがサーバーの仕事
    check('d の途中を作りながら置く',
          post(f'/?cmd=ul&p={enc(D)}&d={enc("up/a/b")}&n=deep.txt&off=0', b'deep')[0] == 200
          and open(f'{D}/up/a/b/deep.txt','rb').read() == b'deep')
    check('2 本目は作らずに同じ場所へ',
          post(f'/?cmd=ul&p={enc(D)}&d={enc("up/a/b")}&n=two.txt&off=0', b'2')[0] == 200
          and sorted(os.listdir(f'{D}/up/a/b')) == ['deep.txt', 'two.txt'])
    check('分割して送っても d の下で繋がる',
          all(post(f'/?cmd=ul&p={enc(D)}&d=up&n=split.bin&off={o}', big[o:o+CH])[0] == 200
              for o in range(0, len(big), CH))
          and open(f'{D}/up/split.bin','rb').read() == big)
    check('cmd=md は中身の無いフォルダを作る',
          post(f'/?cmd=md&p={enc(D)}&d={enc("up/hollow")}')[0] == 200
          and os.path.isdir(f'{D}/up/hollow'))
    check('すでにあっても 200（同じものを二度作りにいく）',
          post(f'/?cmd=md&p={enc(D)}&d={enc("up/hollow")}')[0] == 200)
    check('日本語のフォルダ名で通る',
          post(f'/?cmd=ul&p={enc(D)}&d={enc("上げる/中")}&n=x.txt&off=0', b'x')[0] == 200
          and open(f'{D}/上げる/中/x.txt','rb').read() == b'x')

    # 置き場は p で明示させる約束。d で上へ抜けられては意味が無くなる
    for bad in ('../evil', 'a/../../evil', '/abs', 'a//b', '.', 'a/.'):
        _st = post(f'/?cmd=ul&p={enc(D)}&d={enc(bad)}&n=a.txt&off=0', b'x')[0]
        check(f'd={bad!r} は 400', _st == 400, _st)
        check(f'cmd=md でも d={bad!r} は 400', post(f'/?cmd=md&p={enc(D)}&d={enc(bad)}')[0] == 400)
    check('抜けようとしたものが外に出ていない', not os.path.exists(os.path.dirname(D) + '/evil'))
    check('cmd=md に d が無ければ 400', post(f'/?cmd=md&p={enc(D)}')[0] == 400)
    check('cmd=md の置き場が無ければ 404', post(f'/?cmd=md&p=/no/such/dir/zzz&d=a')[0] == 404)
    check('ファイルを跨ぐ d は 403（作れない）',
          post(f'/?cmd=ul&p={enc(D)}&d={enc("a.txt/x")}&n=b&off=0', b'x')[0] == 403)
    check('cmd=md もトークンが要る', raw(f'/?cmd=md&p={enc(D)}&d=zz', None) == 401)

    print('-- 名前付きパイプ --')
    # open が相手を待つと、単一スレッドのサーバーごと止まる
    os.mkfifo(f'{D}/pipe')
    for what, path, body in (('落とす', f'/?cmd=dl&p={enc(D)}/pipe', b''),
                             ('上げる', f'/?cmd=ul&p={enc(D)}&n=pipe&off=0', b'x')):
        _st = post(path, body, timeout=5)[0]
        check(f'{what}のは 403', _st == 403, _st)
        check(f'{what}ときにサーバーが止まらない', raw('/?cmd=ping', TOK) == 200)

    print('-- 往復 --')
    src = os.urandom(300000)
    post(f'/?cmd=ul&p={enc(D)}&n=round.bin&off=0', src)
    check('上げてから落とすと同じもの', get(f'/?cmd=dl&p={enc(D)}/round.bin')[1] == src)

finally:
    shutil.rmtree(D, ignore_errors=True)

sys.exit(summary())
