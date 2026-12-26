#!/usr/bin/env python3
"""ブラウザ: アップロード（ボタン・ドロップ・フォルダごと）"""
import os, shutil, subprocess, tempfile, time
from browser import ev, go, page, wait
from wt import check

def drop(ws, path):
    """本物のフォルダ/ファイルをファイラーのパネルへドロップする。

    CDP の Input.dispatchDragEvent は実体のパスを受け取れるので、ブラウザが
    組み立てた本物の DataTransfer が飛ぶ。JS で File を作る方法では entry が
    生えず、フォルダごとの経路を通せない"""
    box = ev(ws, "(()=>{const r=$('fp').getBoundingClientRect();"
                 "return {x:r.x+r.width/2,y:r.y+r.height/2}})()")
    data = {'items': [], 'files': [path], 'dragOperationsMask': 1}
    for t in ('dragEnter', 'dragOver', 'drop'):
        ws.cmd('Input.dispatchDragEvent', type=t, x=box['x'], y=box['y'], data=data)
        time.sleep(0.3)


with page() as ws:
    print('-- アップロードすると、上げたファイルが選ばれる --')
    D = tempfile.mkdtemp(prefix='wt-up-')
    open(D + '/a.txt', 'w').write('a'); open(D + '/b.txt', 'w').write('b')
    check('置き場を開く', go(ws, D), ev(ws, "$('fpp').textContent"))
    # File を組み立てて change を起こす。1.5MB なので分割送信の経路も通る
    ev(ws, """(()=>{const dt=new DataTransfer();
     dt.items.add(new File([new Uint8Array(1500000)],'zz-uploaded.bin'));
     $('fin').files=dt.files; $('fin').dispatchEvent(new Event('change'));})()""")
    check('アップロードが終わる',
          wait(ws, "$('fst').textContent.startsWith('Uploaded')", sec=40),
          ev(ws, "$('fst').textContent"))
    check('サーバーに 1.5MB 届いている',
          os.path.exists(D + '/zz-uploaded.bin')
          and os.path.getsize(D + '/zz-uploaded.bin') == 1500000,
          os.path.getsize(D + '/zz-uploaded.bin') if os.path.exists(D + '/zz-uploaded.bin') else None)
    check('上げたファイルが選ばれている（先頭に戻らない）',
          ev(ws, "rows[sel]&&rows[sel].name") == 'zz-uploaded.bin',
          ev(ws, "rows[sel]?rows[sel].name:null"))
    check('先頭ではないことの確認', ev(ws, "sel") > 0, ev(ws, "sel"))
    shutil.rmtree(D, ignore_errors=True)

    print('-- フォルダごとドロップすると、木のまま上がる --')
    # フォルダは dataTransfer.files に「中身の無い 1 個の File」として現れる。
    # files だけを見ていた頃は、それを 1 ファイルとして送って中身が 1 つも
    # 上がらなかった。entry から辿れているかは、実際に落として見るしかない
    S, DD = tempfile.mkdtemp(prefix='wt-src-'), tempfile.mkdtemp(prefix='wt-dst-')
    os.makedirs(S + '/sub/deep'); os.makedirs(S + '/hollow'); os.makedirs(S + '/many')
    open(S + '/one.txt', 'w').write('one')
    open(S + '/sub/two.txt', 'w').write('two')
    open(S + '/sub/deep/zero', 'w').write('')          # 空ファイル
    open(S + '/sub/deep/big.bin', 'wb').write(os.urandom(1500000))   # 分割送信の経路
    # readEntries は 1 回に 100 件ほどしか返さない。空が来るまで呼べているか
    for i in range(250): open('%s/many/f%03d.txt' % (S, i), 'w').write(str(i))
    check('置き場を開く', go(ws, DD), ev(ws, "$('fpp').textContent"))
    drop(ws, S)
    check('アップロードが終わる',
          wait(ws, "$('fst').textContent.startsWith('Uploaded')", sec=90),
          ev(ws, "$('fst').textContent"))
    # 中身の無いフォルダも数に入れる（「0 file(s)」だけだと何も起きなかったように読める）
    check('254 ファイル + 空フォルダ 1 つと報告する（100 件で切れていない）',
          ev(ws, "$('fst').textContent") == 'Uploaded 254 file(s) + 1 folder(s)',
          ev(ws, "$('fst').textContent"))
    check('木がそのまま届いている',
          subprocess.run(['diff', '-r', S, DD + '/' + os.path.basename(S)]).returncode == 0)
    check('中身の無いフォルダも残る', os.path.isdir(DD + '/' + os.path.basename(S) + '/hollow'))
    check('置き場には落としたフォルダ 1 つだけが増える', os.listdir(DD) == [os.path.basename(S)])
    check('落としたフォルダが選ばれている',
          ev(ws, "rows[sel]&&rows[sel].name") == os.path.basename(S),
          ev(ws, "rows[sel]?rows[sel].name:null"))

    print('-- entry を取れないブラウザの控え（黙って空を置かない）--')
    # webkitGetAsEntry を消すと、entry の無いブラウザと同じ経路に落ちる。そこは
    # dataTransfer.files しか無く、フォルダは「中身の無い File」として入っている。
    # 直す前はそれを 1 ファイルとして送り、空を置いて Uploaded と言っていた
    shutil.rmtree(DD, ignore_errors=True); os.makedirs(DD)
    check('置き場を開き直す', go(ws, DD))
    ev(ws, "window.__ge=DataTransferItem.prototype.webkitGetAsEntry;"
           "DataTransferItem.prototype.webkitGetAsEntry=()=>null")
    drop(ws, S)
    check('フォルダだと言って断る',
          wait(ws, "$('fst').textContent.indexOf('is a folder')>0", sec=20),
          ev(ws, "$('fst').textContent"))
    check('空のファイルを置いていない', os.listdir(DD) == [], os.listdir(DD))
    ev(ws, "DataTransferItem.prototype.webkitGetAsEntry=window.__ge")   # 戻す
    drop(ws, S)
    check('戻したら通る（この経路を壊していない）',
          wait(ws, "$('fst').textContent.startsWith('Uploaded')", sec=90),
          ev(ws, "$('fst').textContent"))

    print('-- Folder… ボタン --')
    shutil.rmtree(DD, ignore_errors=True); os.makedirs(DD)
    check('置き場を開き直す', go(ws, DD))
    # webkitdirectory の input には、フォルダをそのまま渡せる（ブラウザが中身を
    # webkitRelativePath 付きの File に展開する）
    nid = ws.cmd('DOM.getDocument')['root']['nodeId']
    fid = ws.cmd('DOM.querySelector', nodeId=nid, selector='#fdi')['nodeId']
    ws.cmd('DOM.setFileInputFiles', files=[S], nodeId=fid)
    ev(ws, "$('fdi').dispatchEvent(new Event('change'))")
    check('アップロードが終わる',
          wait(ws, "$('fst').textContent.startsWith('Uploaded')", sec=90),
          ev(ws, "$('fst').textContent"))
    tree = lambda root: sorted(
        (os.path.relpath(os.path.join(d, f), root), os.path.getsize(os.path.join(d, f)))
        for d, _, fs in os.walk(root) for f in fs)
    check('ボタン経由でもファイルは木のまま届く',
          tree(S) == tree(DD + '/' + os.path.basename(S)),
          tree(DD + '/' + os.path.basename(S)))
    # <input webkitdirectory> が渡してくるのはファイルだけ。中身の無いフォルダは
    # ブラウザの時点で見えないので、ここだけはドロップと違って落ちる（SPEC 10 章）
    check('中身の無いフォルダはボタンでは来ない（ブラウザが渡さない）',
          not os.path.exists(DD + '/' + os.path.basename(S) + '/hollow'))
    for d in (S, DD): shutil.rmtree(d, ignore_errors=True)

    # 送っている間に別のフォルダへ移っても、残りは始めた場所へ入る
    print('-- 上げている間に別のフォルダを開く --')
    A, Z = tempfile.mkdtemp(prefix='wt-from-'), tempfile.mkdtemp(prefix='wt-other-')
    check('置き場を開く', go(ws, A))
    ev(ws, """(()=>{const f=window.fetch; let n=0;          // 2 本目の手前で移る
      window.fetch=async(...a)=>{ if(String(a[0]).includes('cmd=ul')&&++n===2) await fls(%r);
        return f(...a); };
      const dt=new DataTransfer();
      for(const name of ['p1','p2','p3']) dt.items.add(new File([name],name));
      $('fin').files=dt.files; $('fin').dispatchEvent(new Event('change'));})()""" % Z)
    check('アップロードが終わる', wait(ws, "$('fst').textContent==='Uploaded 3 file(s)'", 20),
          ev(ws, "$('fst').textContent"))
    check('3 つとも始めた場所に入る', (sorted(os.listdir(A)), os.listdir(Z)) == (['p1', 'p2', 'p3'], []),
          (os.listdir(A), os.listdir(Z)))
    for d in (A, Z): shutil.rmtree(d, ignore_errors=True)
