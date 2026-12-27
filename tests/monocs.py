#!/usr/bin/env python3
"""Monocs での試験。実機の Monocs に試験用の写しを入れて動かし、HTTP で確かめる。

  python3 tests/monocs.py 192.168.7.2 ~/dev/c/monocs

2 つ目の引数は Monocs のリポジトリ（tools/uart/nos.py で送る・コマンドを打つ）。ふだん動いている
postty には触らない: /tmp/wt_test に入れ、別のポートと、試験だけのユーザー（/tmp の中の
htdigest）を使い、終わったら止めて消す。コンソールを使うので、誰かが使っているときは流さない。"""
import hashlib, io, json, os, pathlib, re, shutil, subprocess, sys, tempfile, time, urllib.request, threading, zipfile

HOST, MONOCS = sys.argv[1], pathlib.Path(sys.argv[2]).expanduser()
ROOT = pathlib.Path(__file__).resolve().parent.parent
PORT, DIR, USER, PW = 22890, '/tmp/wt_test', 'tester', 'pass word'


def nos(*args, ok=True):
    p = subprocess.run([sys.executable, MONOCS / 'tools/uart/nos.py', *args], text=True, timeout=180,
                       env={**os.environ, 'NOS_HOST': HOST}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if ok and p.returncode: sys.exit(f'nos.py {args}: {p.stdout}')
    return p.stdout


def install():
    ha1 = hashlib.md5(f'{USER}:Monocs:{PW}'.encode()).hexdigest()
    with tempfile.TemporaryDirectory() as d:
        # Linux と同じフォルダをそのまま送り、向こうで作る（README の「Monocs で動かす」と同じ手順）
        for f in ('src', 'web', 'tools'): shutil.copytree(ROOT / f, f'{d}/{f}')
        mk = (ROOT / 'Makefile').read_text()
        open(f'{d}/Makefile', 'w').write(f'{mk}\nCFLAGS += -DMONOCS_AUTH_FILE=\'"{DIR}/htdigest"\'\n')
        open(f'{d}/htdigest', 'w').write(f'{USER}:Monocs:{ha1}\n')
        shutil.copy(f'{d}/tools/,files.c', f'{d}/files.c.txt')
        nos('pushdir', d, DIR)
    print(nos('cmd', f' cd {DIR} && sh tools/page.sh && make').strip())
    print(nos('cmd', f' svc start {DIR} -p {PORT}').strip())


def login(wt):
    print('== ページとログイン ==')
    st, b, _ = wt.req('/', None, 'GET', None)
    check('ページが出る', st == 200 and b'xterm' in b and b.rstrip().endswith(b'</html>'), (st, len(b)))
    st, b, _ = wt.req('/?cmd=cfg', tok=None)
    f = b.decode().split()
    check('cfg: 移らない・,files', st == 200 and f[0] == '-' and f[2:] == [',files'], f)
    check('トークンが無ければ 401', wt.raw('/?cmd=ls') == 401)
    check('違うパスワードは 401', wt.raw(f'/?cmd=login&u={USER}', body=b'wrong') == 401)
    check('違う名前は 401', wt.raw('/?cmd=login&u=root', body=PW.encode()) == 401)
    st, b, _ = wt.req(f'/?cmd=login&u={USER}', PW, tok=None)
    check('正しければトークンが返る', st == 200 and len(b) == 32, (st, b))


def files(wt):
    print('== ファイラー ==')
    data = os.urandom(3 << 20) + b'end'
    chunk = 1 << 20
    t = time.time()
    st = [wt.post(f'/?cmd=ul&p={DIR}&d=up/{wt.enc("日本語")}&n=big.bin&off={o}', data[o:o + chunk])[0]
          for o in range(0, len(data), chunk)]
    up = len(data) / (time.time() - t) / 1e6
    check('分けて上げられる（無いフォルダも作る）', set(st) == {200}, st)
    p = wt.enc(f'{DIR}/up/日本語/big.bin')
    t = time.time()
    st, b, h = wt.get(f'/?cmd=dl&p={p}')
    check('落とすと 1 バイトも変わらない', st == 200 and b == data, (st, len(b)))
    check('Content-Length が付く', h.get('Content-Length') == str(len(data)), h)
    print(f'       （上げる {up:.1f}MB/s、落とす {len(data) / (time.time() - t) / 1e6:.1f}MB/s）')
    st, b, h = wt.req(f'/?cmd=dl&p={p}', None, 'HEAD', wt.TOK, 5)
    check('HEAD は長さだけ返して終わる', (st, h.get('Content-Length')) == (200, str(len(data))), (st, b[:40]))
    wt.post(f'/?cmd=ul&p={DIR}&n=empty&off=0')
    check('空のファイル', wt.get(f'/?cmd=dl&p={DIR}/empty')[:2] == (200, b''))
    check('md は中身の無いフォルダを作る', wt.raw(f'/?cmd=md&p={DIR}&d=x/y', wt.TOK) == 200)
    t = time.time()
    st, b, h = wt.get(f'/?cmd=dz&p={DIR}/up')
    zf = zipfile.ZipFile(io.BytesIO(b)) if st == 200 else None
    check('フォルダを zip で落とせる', zf and zf.testzip() is None and zf.read('up/日本語/big.bin') == data, (st, len(b)))
    print(f'       （zip {len(data) / (time.time() - t) / 1e6:.1f}MB/s）')
    j = json.loads(wt.post(f'/?cmd=ls&p={DIR}')[1])
    e = {x['n']: x for x in j['e']}
    check('一覧に出る', j['path'] == DIR and j['up'] == '/tmp' and e['x']['d'] == 1 and e['empty']['s'] == 0, j)
    check('上へは抜けられない（d=..）', wt.raw(f'/?cmd=md&p={DIR}&d=../z', wt.TOK) == 400)
    check('無いもの 404・フォルダ 403・ファイルの zip 403',
          [wt.get(f'/?cmd={c}')[0] for c in ('dl&p=/nosuch', f'dl&p={DIR}', f'dz&p={DIR}/empty')] == [404, 403, 403])


class Term:
    def __init__(s, wt): s.wt, s.sid, s.off, s.buf, s.st, s.jump = wt, wt.newsid(), 0, b'', 200, 0
    def read(s, until, sec=15):
        """until が出るか、終わる（410）か、sec 秒たつまで読む"""
        end = time.time() + sec
        while time.time() < end and s.st == 200 and not re.search(until, s.buf):
            st, b, h = s.wt.r(s.sid, s.off, timeout=max(0.5, end - time.time()))
            if st == 0: break
            s.st = st
            if st == 200:
                n = int(h['X-Offset'])
                s.jump += n - len(b) - s.off if s.off else 0
                s.off, s.buf = n, s.buf + b
        got, s.buf = s.buf, b''
        return got
    def key(s, b, timeout=30): return s.wt.w(s.sid, b, timeout=timeout)[0]


def term(wt):
    print('== 端末 ==')
    a = Term(wt)
    wt.raw(f'/?cmd=z&sid={a.sid}&c=100&r=30', wt.TOK)
    check('プロンプトが出る', b'> ' in a.read(rb'> '), a.st)
    a.key(f' cd {DIR}; echo si""ze-$((6 * 7))\r')
    check('打ったものが動く', b'size-42' in a.read(rb'size-42'))
    a.read(rb'> ')
    st = [wt.raw(f'/?cmd=w&sid={a.sid}&n=aa.1', wt.TOK, b' echo tw""ice >> n.txt; echo wr""ote\r') for _ in range(2)]
    a.read(rb'wrote'); time.sleep(0.5)             # 2 回目があるなら、その間に書かれる
    got = wt.get(f'/?cmd=dl&p={DIR}/n.txt')[1]
    check('同じ番号で送り直しても 1 回だけ', st == [200, 200] and got == b'twice\n', (st, got))
    a.key(' mv files.c.txt ,files.c; ./,files.c x 2>/dev/null; run ,files.c x\r')
    check(',files が OSC 9993 でパスを吐く', f'\x1b]9993;{DIR}/x\x07'.encode() in a.read(rb'9993[^\x07]*\x07'))
    a.key(' seq 1 100000; echo fi""n\r')
    time.sleep(0.3)    # 窓（256KB）が埋まるまで読まない。Monocs は 0.5 秒読まれないと画面の写しを捨てる（ssh も同じ）
    out = a.read(rb'fin\r\n', 40)
    want = '\r\n'.join(map(str, range(1, 100001))).encode()
    check('窓より大きな出力も欠けない', want in out and a.jump == 0, (len(out), len(want), a.jump))
    text = ''.join(f'line {i} ' + 'x' * 60 + '\n' for i in range(3000))
    a.key(' cat > paste.txt\r')
    a.read(rb'paste.txt\r\n')
    raw = text.replace('\n', '\r').encode()
    st = {a.key(raw[i:i + 32768]) for i in range(0, len(raw), 32768)}
    a.key(b'\x04'); a.key(' echo pas""ted\r')
    a.read(rb'pasted', 40)
    check('大きな貼り付けも欠けない', st == {200} and wt.get(f'/?cmd=dl&p={DIR}/paste.txt')[1] == text.encode(), st)
    a.key(' while :; do sleep 1; done\r'); time.sleep(1)
    a.key(b'\x03'); a.key(' echo ba""ck\r')
    check('Ctrl-C で止まる', b'back' in a.read(rb'back'))

    b = Term(wt)
    check('使われていれば、引き継ぐかを聞く', b'Take it over?' in b.read(rb'\[y/N\]'))
    b.key('n')
    check('N なら終わる（410）', b.read(rb'(?!)', 3) is not None and b.st == 410, b.st)
    b = Term(wt); b.read(rb'\[y/N\]')
    told = []                                      # ブラウザと同じく、前の側はいつも次の出力を待っている
    old = threading.Thread(target=lambda: told.append(a.read(rb'(?!)', 10)))
    old.start(); time.sleep(0.3)
    b.key('y\r')
    b.read(rb'> ')
    b.key(' echo ne""w\r')
    check('y なら続きから使える', b'new' in b.read(rb'new'))
    old.join()
    check('前の側は知らされて終わる', b'took over' in told[0] and a.st == 410, (a.st, told[0][-80:]))
    b.key(' cd /; exit\r')
    b.read(rb'(?!)', 5)
    check('exit で終わる（410）', b.st == 410, b.st)
    c = Term(wt)
    check('その後、また始められる', b'> ' in c.read(rb'> '), c.st)
    c.key(' exit\r'); c.read(rb'(?!)', 5)
    # ssh で打ちかけの行を残して切り、つなぐ（つないだだけで動いてはいけない）
    key = os.environ.get('NOS_SSH_KEY', os.path.expanduser('~/.ssh/id_ecdsa_monocs'))
    p = subprocess.Popen(['ssh', '-tt', '-i', key, '-o', 'BatchMode=yes', f'monocs@{HOST}'],
                         stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(2); p.stdin.write(b' echo ha""lf'); p.stdin.flush(); time.sleep(1)
    p.kill(); p.wait(); time.sleep(1.5)
    d = Term(wt)
    got = d.read(rb'ha""lf|half', 5) + d.read(rb'(?!)', 1)
    check('打ちかけの行は、動かずに出し直される', b'ha""lf' in got and b'half' not in got, got)
    d.key('\r')
    check('Enter を押すと動く', b'half' in d.read(rb'half', 5))
    d.key(' exit\r'); d.read(rb'(?!)', 3)


install()
try:
    B = f'http://{HOST}:{PORT}'
    tok = urllib.request.urlopen(f'{B}/?cmd=login&u={USER}', PW.encode(), timeout=10).read().decode()
    os.environ.update(PT_PORT=str(PORT), PT_TOKEN=tok)      # wt.py は読み込んだときにここから取る
    import wt
    from wt import check, summary
    wt.B = B
    login(wt)
    files(wt)
    term(wt)
    print('== 総当たり ==')
    check('60 秒に 5 回まちがえると 429',
          [wt.raw(f'/?cmd=login&u={USER}', body=b'x') for _ in range(6)][-1] == 429)
finally:
    print(nos('cmd', f' cd /; svc; svc stop wt_test; rm -rf {DIR}', ok=False).strip())
sys.exit(summary())
