#!/usr/bin/env python3
"""ファイラー: フォルダのダウンロード（cmd=dz）"""
import io, os, shutil, socket, stat, subprocess, sys, tempfile, threading, time, zipfile
from wt import PORT, TOK, check, enc, get, post, req, summary

def dz(path):
    """path（バイト列でもよい）のフォルダを落として、書庫として開く"""
    st, b, _ = get('/?cmd=dz&p=' + enc(path))
    return st, b, zipfile.ZipFile(io.BytesIO(b)) if zipfile.is_zipfile(io.BytesIO(b)) else None

D = tempfile.mkdtemp(prefix='wt-zip-')
try:
    open(f'{D}/a.txt','w').write('hello')

    print('-- フォルダのダウンロード --')
    os.makedirs(f'{D}/tree/inner')
    open(f'{D}/tree/one.txt','w').write('1')
    INNER = os.urandom(5000)
    open(f'{D}/tree/inner/two.bin','wb').write(INNER)

    st, b, h = get(f'/?cmd=dz&p={enc(D)}/tree')
    check('200 で返る', st == 200, st)
    check('Content-Type が zip', h.get('Content-Type') == 'application/zip', h.get('Content-Type'))
    check('.zip の名前が付く', 'filename="tree.zip"' in h.get('Content-Disposition',''),
          h.get('Content-Disposition'))
    check('大きさ不明なので Content-Length は付かない', 'Content-Length' not in h, h.get('Content-Length'))
    zf = zipfile.ZipFile(io.BytesIO(b))
    nm = sorted(n.rstrip('/') for n in zf.namelist())
    check('フォルダ名で始まる (展開しても散らばらない)',
          all(n == 'tree' or n.startswith('tree/') for n in nm), nm)
    check('中身が全部入る',
          sorted(n[5:] for n in nm if n != 'tree') == ['inner','inner/two.bin','one.txt'], nm)
    check('ファイルの中身が 1 バイトも変わらない',
          zf.read('tree/inner/two.bin') == INNER)
    check('CRC が全部合う', zf.testzip() is None, zf.testzip())
    st, b, h = req(f'/?cmd=dz&p={enc(D)}/tree', None, 'HEAD', TOK, 5)
    check('HEAD は本文なしで終わる', (st, b) == (200, b''), (st, b[:40]))
    for name in ('-foo', '[ab]*', '日本語 と空白'):
        os.mkdir(f'{D}/{name}')
        open(f'{D}/{name}/in.txt','w').write(name)
        st, b, zf = dz(f'{D}/{name}')
        check(f'{name} という名前のフォルダも落とせる',
              zf and zf.read(f'{name}/in.txt') == name.encode(), (st, len(b)))

    print('-- いろいろなもの --')
    M = f'{D}/mix'
    os.makedirs(f'{M}/empty')
    open(f'{M}/zero', 'w').close()
    text = b'the same line again\n' * 200000             # 4MB。よく縮む
    open(f'{M}/text', 'wb').write(text)
    open(f'{M}/run.sh', 'w').write('#!/bin/sh\n')
    os.chmod(f'{M}/run.sh', 0o755)
    os.utime(f'{M}/run.sh', (1700000000, 1700000000))
    os.symlink('text', f'{M}/link')
    os.symlink('..', f'{M}/loop')                         # 追いかけると終わらない
    os.mkfifo(f'{M}/fifo')                                # 開くと待たされる
    open(f'{M}/secret', 'w').write('x')
    os.chmod(f'{M}/secret', 0)
    open(f'{M}'.encode() + b'/\xff\xfe', 'w').write('bad name')
    for i in range(300): open(f'{M}/empty/../n{i:03}', 'w').write(str(i))
    st, b, zf = dz(M)
    n = {i.filename: i for i in zf.infolist()} if zf else {}
    check('空のフォルダと空のファイル', 'mix/empty/' in n and n['mix/zero'].file_size == 0, list(n)[:9])
    check('大きなテキストは縮んで、中身は同じ',
          zf.read('mix/text') == text and n['mix/text'].compress_size < len(text) // 50)
    check('権限が残る', stat.S_IMODE(n['mix/run.sh'].external_attr >> 16) == 0o755)
    check('日時が残る', n['mix/run.sh'].date_time == time.localtime(1700000000)[:6], n['mix/run.sh'].date_time)
    check('リンクはリンクのまま', all(stat.S_ISLNK(n[k].external_attr >> 16) and zf.read(k) == to
                                     for k, to in (('mix/link', b'text'), ('mix/loop', b'..'))))
    check('パイプは入れない', 'mix/fifo' not in n)
    check('読めないファイルがあっても残りは入る',
          (os.getuid() == 0 or 'mix/secret' not in n) and all(zf.read(f'mix/n{i:03}') == b'%d' % i for i in range(300)))
    # UTF-8 の印が無い名前を、zipfile は cp437 として読む
    check('UTF-8 でない名前は、元のバイト列のまま入る',
          any(i.orig_filename.encode('cp437', 'replace') == b'mix/\xff\xfe' for i in n.values()))
    check('CRC が全部合う', zf.testzip() is None)
    if shutil.which('unzip'):
        open(f'{D}/mix.zip', 'wb').write(b)
        os.mkdir(f'{D}/out')
        r = subprocess.run(['unzip', '-q', '../mix.zip'], cwd=f'{D}/out', capture_output=True)
        check('unzip で開ける', r.returncode == 0, (r.returncode, r.stderr[-200:]))
        check('unzip した日時と権限が同じ', os.stat(f'{D}/out/mix/run.sh').st_mtime == 1700000000
              and os.access(f'{D}/out/mix/run.sh', os.X_OK))
    check('ファイルを dz すると 403', get(f'/?cmd=dz&p={enc(D)}/a.txt')[0] == 403)
    check('無いフォルダは 404', get('/?cmd=dz&p=/no/such/dir/zzz')[0] == 404)
    check('トークン無しは 401', get(f'/?cmd=dz&p={enc(D)}/tree', tok=None)[0] == 401)
    check('?t= でも通る', get(f'/?cmd=dz&p={enc(D)}/tree&t={enc(TOK)}', tok=None)[0] == 200)

    print('-- 途中で切る (ブラウザを閉じた場合) --')
    os.mkdir(f'{D}/big')
    for i in range(6):
        open(f'{D}/big/{i}.bin','wb').write(os.urandom(5*1024*1024))   # 圧縮の効かない 30MB
    c = socket.create_connection(('127.0.0.1', int(PORT)), timeout=10)
    c.sendall(f'GET /?cmd=dz&p={enc(D)}/big HTTP/1.1\r\nHost: x\r\nX-Token: {TOK}\r\n\r\n'.encode())
    head = c.recv(4096)
    c.close()                                    # 流れている最中に切る
    check('切るまでのぶんは届いている', head.startswith(b'HTTP/1.1 200'), head[:40])
    time.sleep(2.0)
    check('サーバーは生きている', post('/?cmd=ping')[1] == b'pong')
    print('-- 縮めている間も、ほかの端末は待たされない --')
    th = threading.Thread(target=dz, args=(f'{D}/big',))
    th.start()
    slow = n = 0
    while th.is_alive():
        t = time.time(); post('/?cmd=ping'); slow = max(slow, time.time() - t); n += 1
        time.sleep(0.005)
    check('ping がいつも 0.1 秒以内に返る', n > 5 and slow < 0.1, (n, round(slow, 3)))
    check('切ったあとも普通に使える', get(f'/?cmd=dz&p={enc(D)}/tree')[0] == 200)

finally:
    shutil.rmtree(D, ignore_errors=True)

sys.exit(summary())
