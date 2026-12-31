#!/usr/bin/env python3
"""ブラウザ: 上りと下り（ヘッダ・失敗からの立ち直り・大きな貼り付け）"""
import time
from browser import SCREEN, ev, fake_once, idle, page, wait
from wt import check

with page() as ws:
    print('-- 1 往復のヘッダ（通信量）--')
    # cmd=r は放置中も飛び続けるので、ヘッダ 1 行が積み上がる。実際にワイヤーへ
    # 出たものを見る。requestWillBeSentExtraInfo は fetch が足したぶんも含む
    ws.cmd('Network.enable')
    ws.ev.clear()
    ev(ws, "api('/?cmd=ping')")
    ws.drain(3)
    sent = [m['params']['headers'] for m in ws.ev
            if m.get('method') == 'Network.requestWillBeSentExtraInfo']
    got = [m['params']['headers'] for m in ws.ev
           if m.get('method') == 'Network.responseReceivedExtraInfo']
    low = [{k.lower(): v for k, v in h.items()} for h in sent]
    check('リクエストを捕まえた', len(low) > 0, len(ws.ev))
    # meta referrer=no-referrer で止めている
    check('Referer を送っていない', all('referer' not in h for h in low),
          [h.get('referer') for h in low])
    # 本文が無いときは body を渡さない（渡すと fetch が Content-Type を足す）
    check('本文が無い要求に Content-Type を付けていない',
          all('content-type' not in h for h in low),
          [h.get('content-type') for h in low])
    # libevent の既定は text/html; charset=ISO-8859-1（46B）。charset は BOM が担保
    ct = [{k.lower(): v for k, v in h.items()}.get('content-type') for h in got]
    check('応答の Content-Type に charset が付いていない',
          bool(ct) and all(c == 'text/html' for c in ct), ct)
    ws.cmd('Network.disable')

    print('-- 前段に切られたとき（504）--')
    # nginx などが proxy_read_timeout で保留を切ると 504 が返る。loop() が
    # 401/410 しか見ていなかった頃は、504 の本文を端末に書いたうえ off が NaN に
    # なり、次の since=NaN をサーバーが 0 と読んでバッファを丸ごと返していた。
    # 再送を捕まえるにはバッファに中身が要るので、先に出力を溜めてから試す
    SCREEN = ("[...Array(term.buffer.active.length).keys()]"
              ".map(i=>term.buffer.active.getLine(i).translateToString(true)).join('\\n')")
    # 溜め終わるまで待つ。off だけ見ると、MOTD などで先に 3000 を超えていて
    # seq の出力が数え始めたあとに届き、「丸ごと送り直した」と誤判定する
    ev(ws, "api('/?cmd=w&sid='+sid, 'seq 1 900; echo SEQ\"\"DONE\\n')")
    check('バッファに中身が溜まった',
          wait(ws, f"/^SEQDONE$/m.test({SCREEN}) && off>3000", 20), ev(ws, "off"))
    # ここから書き込まれたバイト数を数える
    ev(ws, """window.__nb=0; const _w=term.write.bind(term);
       term.write=(d,c)=>{window.__nb+=d.length||0; return _w(d,c);};""")
    fake_once(ws, 'r', "Promise.resolve(new Response('<html>504 Gateway Time-out</html>',"
                       "{status:504}))")
    # 保留中の 1 本を返させて、次の cmd=r を 504 に当てる
    ev(ws, "api('/?cmd=w&sid='+sid, 'echo ZZMARKER\\n')")
    check('504 のあとも読み出しが続く',
          wait(ws, f"/ZZMARKER/.test({SCREEN})", 20), ev(ws, SCREEN)[-160:])
    check('504 の本文を端末に書いていない', 'Gateway' not in ev(ws, SCREEN),
          ev(ws, SCREEN)[-160:])
    check('off が NaN になっていない', ev(ws, "Number.isFinite(off)") is True,
          ev(ws, "off"))
    # 直っていれば ZZMARKER の往復ぶんだけ。壊れていると溜めた 3KB 超が丸ごと来る
    check('バッファを丸ごと送り直させていない', ev(ws, "window.__nb") < 1000,
          ev(ws, "window.__nb"))

    # 上と同じ「位置を見失う」事故を、200 で起こす経路。前段が 200 のまま
    # X-Offset を落とす（ヘッダを削るプロキシ）と !r.ok では捕まらない。
    # headers.get は無いヘッダに null を返し、+null は NaN ではなく 0 になるので、
    # 数に直すだけだと off=0 に落ちてバッファを丸ごと送り直させてしまう
    print('-- 前段が X-Offset を落としたとき（200 なのに位置が無い）--')
    before = ev(ws, "off")
    ev(ws, "window.__nb=0")
    fake_once(ws, 'r', "Promise.resolve(new Response('', {status:200}))")
    ev(ws, "api('/?cmd=w&sid='+sid, 'echo YYMARKER\\n')")
    check('X-Offset が無い応答のあとも読み出しが続く',
          wait(ws, f"/YYMARKER/.test({SCREEN})", 20), ev(ws, SCREEN)[-160:])
    check('off が 0 に落ちていない', ev(ws, "off") >= before, (before, ev(ws, "off")))
    check('バッファを丸ごと送り直させていない', ev(ws, "window.__nb") < 1000,
          ev(ws, "window.__nb"))

    # ブラウザの接続は 1 オリジン 6 本まで。裏のタブが保留を持ったままだと、
    # 6 枚開いた時点で見ているタブの cmd=w が詰まり、打鍵が数十秒遅れる。
    # 裏へ回したら保留を切り、戻したら同じ位置から続けること
    print('-- 裏へ回したタブは保留を手放す（接続は 1 オリジン 6 本まで）--')
    ev(ws, """(()=>{const _f=window.fetch; window.__rin=0; window.__rn=0;
       window.fetch=(...a)=>{ if(!String(a[0]).includes('cmd=r')) return _f(...a);
         window.__rin++; window.__rn++;
         return _f(...a).finally(()=>window.__rin--); };})()""")
    vis = lambda h: ev(ws, "Object.defineProperty(document,'hidden',{configurable:true,"
                           f"get:()=>{'true' if h else 'false'}}});"
                           "document.dispatchEvent(new Event('visibilitychange'))")
    # いま保留中の 1 本は数える前に出たもの。出力を起こして張り直させる
    ev(ws, "api('/?cmd=w&sid='+sid, '\\n')")
    check('見えている間は保留が 1 本ある', wait(ws, "window.__rin===1", 10),
          ev(ws, "window.__rin"))
    vis(True)
    check('裏へ回すと保留を切る', wait(ws, "window.__rin===0", 5), ev(ws, "window.__rin"))
    n = ev(ws, "window.__rn")
    # 打った行のエコーで当たらないよう、シェルに繋がせる
    ev(ws, "api('/?cmd=w&sid='+sid, 'echo HIDDEN\\\"\\\"MARK\\n')")
    time.sleep(2)
    check('裏にいる間は聞き直さない', ev(ws, "window.__rn") == n and
          ev(ws, "window.__rin") == 0, (n, ev(ws, "window.__rn"), ev(ws, "window.__rin")))
    vis(False)
    check('戻したら裏にいた間の出力を取りに行く',
          wait(ws, f"/HIDDENMARK/.test({SCREEN})", 10), ev(ws, SCREEN)[-160:])
    check('戻したあとも保留は 1 本だけ', wait(ws, "window.__rin===1", 5),
          ev(ws, "window.__rin"))
    ev(ws, "delete document.hidden")                 # 本物の getter に戻す

    print('-- 大きな貼り付け（1 回の cmd=w の上限を超える）--')
    # サーバーは RDMAX（64KB）を超える本文を 413 で断り、pump() はそれを捨てる。
    # 切らずに投げていた頃は、大きな貼り付けが**黙って消えていた**
    ev(ws, "window.__big=Array.from({length:1000},(_,i)=>"
           "'L'+String(i).padStart(4,'0')+'X'.repeat(90)).join('\\n')+'\\n'")
    big = ev(ws, "window.__big.length")
    check('64KB を超える貼り付けを用意した', big > 65536, big)
    def paste_to_cat(var, nbytes, sent, arrived):
        """window[var] を貼って cat でファイルに受け、wc -c が nbytes になるか。
        bash ではなく cat に受けさせる（読み込み中は bracketed paste が off になり、
        貼った長さがそのままファイルの大きさになる）"""
        ev(ws, r"api('/?cmd=w&sid='+sid,'cat > /tmp/wt-paste.txt\n')")
        time.sleep(1.5)
        ev(ws, f"term.paste(window.{var})")
        check(sent, idle(ws, 20), ev(ws, "[busy,q.length]"))
        ev(ws, r"api('/?cmd=w&sid='+sid,'\x04')")        # cat を閉じる
        time.sleep(1)
        ev(ws, r"api('/?cmd=w&sid='+sid,'wc -c < /tmp/wt-paste.txt; rm -f /tmp/wt-paste.txt\n')")
        check(arrived, wait(ws, "/(^|\\D)%d(\\D|$)/.test(%s)" % (nbytes, SCREEN), 15),
              (nbytes, ev(ws, SCREEN)[-120:]))
    paste_to_cat('__big', big, '貼り付けを送り切る', '貼り付けた全部が届く（欠けない）')

    # 切れ目（16384 文字目）がサロゲートペアの真ん中に来る形。片割れだけを送ると
    # fetch が U+FFFD（3B）へ潰すので、絵文字 4B のはずが 6B になり数が合わなくなる。
    # 行は短く保つこと —— tty は canonical mode で 1 行 4095 バイトまでしか受けない
    ev(ws, r"window.__emo=('L'+'A'.repeat(98)+'\n').repeat(163)+'C'.repeat(83)"
           r"+'\u{1F600}'+'D'.repeat(50)+'\n'")
    nb = ev(ws, "new TextEncoder().encode(window.__emo).length")
    check('サロゲートペアが切れ目に来る形を作れた',
          ev(ws, "(c=>c>=0xD800&&c<=0xDBFF)(window.__emo.charCodeAt(16383))") is True,
          ev(ws, "window.__emo.charCodeAt(16383).toString(16)"))
    paste_to_cat('__emo', nb, '絵文字入りも送り切る', '切れ目のサロゲートペアが壊れない')

    print('-- 上りが失敗しても打鍵を捨てない --')
    # 以前は pump() が失敗を握り潰しており、接続が一瞬切れると
    # その 1 本に載っていた打鍵が黙って消えていた。打鍵と同じ道（q → pump）で送る
    idle(ws)
    fake_once(ws, 'w', "Promise.reject(new TypeError('Failed to fetch'))")
    ev(ws, r"q.push('echo ZZRE\"\"SEND\n'); void pump()")
    check('通信が失敗した打鍵も届く',
          wait(ws, f"/^ZZRESEND$/m.test({SCREEN})", 10), ev(ws, SCREEN)[-160:])
    check('送り直しで二重にならない',
          ev(ws, f"({SCREEN}).match(/^ZZRESEND$/mg).length") == 1, ev(ws, SCREEN)[-160:])

    print('-- 届いたのに返事だけが失われた --')
    # 送り直すしかないが、サーバーはもう書いている。番号が無いと二重になる
    idle(ws)
    fake_once(ws, 'w', "_f(...a).then(()=>{throw new TypeError('lost')})")
    ev(ws, r"q.push('echo ZZLO\"\"ST\n'); void pump()")
    check('返事を失っても続きが送れる', wait(ws, f"!busy && /^ZZLOST$/m.test({SCREEN})", 10),
          ev(ws, SCREEN)[-160:])
    time.sleep(0.5)
    check('返事を失った打鍵が二重にならない',
          ev(ws, f"({SCREEN}).match(/^ZZLOST$/mg).length") == 1, ev(ws, SCREEN)[-160:])

    print('-- 上りが返ってこないときは時間で切って送り直す --')
    # 接続が裏で死ぬと fetch は TCP のタイムアウトまで返らない。その間に打った
    # ぶんが溜まり続け、最後にまとめて消えていた。abort されるまで返らない 1 本で再現する
    idle(ws)
    fake_once(ws, 'w', "new Promise((_,no)=>a[1].signal.addEventListener('abort',"
                       "()=>no(new DOMException('aborted','AbortError'))))")
    t0 = time.time()
    ev(ws, r"q.push('echo ZZHA\"\"NG\n'); void pump()")
    time.sleep(1)
    ev(ws, r"q.push('echo ZZAF\"\"TER\n'); void pump()")      # 掛かっている間に打ったぶん
    check('掛かっている間の打鍵は列に溜まる', ev(ws, "busy && q.length===1") is True,
          ev(ws, "[busy,q.length]"))
    check('時間切れのあと両方届く',
          wait(ws, f"/^ZZHANG$[\\s\\S]*^ZZAFTER$/m.test({SCREEN})", 20),
          ev(ws, SCREEN)[-200:])
    el = time.time() - t0
    check('時間切れは WTMO（10 秒）前後', 9 < el < 16, f'{el:.1f}s')
    check('時間切れの送り直しで二重にならない',
          ev(ws, f"[({SCREEN}).match(/^ZZHANG$/mg).length,({SCREEN}).match(/^ZZAFTER$/mg).length]")
          == [1, 1], ev(ws, SCREEN)[-200:])

    print('-- 端末が読み終わらない間、先に取るのは少しだけ --')
    # 取り続けると、大きな出力が xterm の中に溜まり続けて、シェルを待たせる仕組みが効かない
    idle(ws)
    ev(ws, """(()=>{ window.__in=[]; window.__held=[]; window.__hold=true; window.__got=0;
       const _w=term.write.bind(term), _f=window.fetch;
       term.write=(d,c)=>{ if(typeof d!=='string') window.__in.push(d.slice());
         _w(d, ()=>{ if(window.__hold&&c) window.__held.push(c); else c&&c(); }); };
       window.fetch=async(...a)=>{ const r=await _f(...a);
         if(String(a[0]).includes('cmd=r')) window.__got+=(await r.clone().arrayBuffer()).byteLength; return r; }; })()""")
    ev(ws, r"api('/?cmd=w&sid='+sid,'seq 100000 299999; echo ZZHO\"\"LD\n')")
    wait(ws, "window.__in.length>0", 10); time.sleep(2)
    check('書いているのは 1 本', ev(ws, "window.__in.length") == 1, ev(ws, "window.__in.length"))
    check('先に取ったのは、1 本ぶんと 64KB まで', ev(ws, "window.__got") <= 262144 + 2 * 65536, ev(ws, "window.__got"))
    ev(ws, "window.__hold=false; window.__held.forEach(c=>c())")
    check('続きが流れる', wait(ws, f"/^ZZHOLD$/m.test({SCREEN})", 30), ev(ws, SCREEN)[-160:])
    check('順番どおりで、1 行も欠けない', ev(ws, """(async()=>{
       const t=await new Blob(window.__in).text(), m=t.match(/^\\d{6}(?=\\r$)/mg)||[];
       return m.length===200000 && m.every((x,i)=>+x===100000+i); })()""") is True,
       ev(ws, "window.__in.length"))

    print('-- 読み込み直したとき、出し直しの終わりを見分ける --')
    # 前の出力が窓（512KB）より多いと、出し直しは 1 回の上限ちょうどで終わる。次の出力が来なくても、そこで終わりとする
    idle(ws)
    ev(ws, r"""api('/?cmd=w&sid='+sid,'seq 1 110000; printf "\\033[c"; sleep 3; echo ZZRE""PLAY; exec sleep 60\n')""")
    wait(ws, f"/^ZZREPLAY$/m.test({SCREEN})", 30); time.sleep(1)
    ev(ws, "window.__old=1"); ws.cmd('Page.navigate', url=ev(ws, "location.origin+'/?t='+tok+'&sid='+sid"))
    wait(ws, f"!window.__old && typeof replay==='boolean' && off>0 && /^ZZREPLAY$/m.test({SCREEN})", 30); time.sleep(1)
    check('打たなくても、出し直しが終わる', ev(ws, "replay") is False, ev(ws, "[replay,off,count]"))
    check('出し直しの中の問い合わせには答えない', ev(ws, "count") == 0, ev(ws, "count"))
    ev(ws, "term.write('\\x1b[5n')"); time.sleep(1)
    check('その後の問い合わせには答える', ev(ws, "count") == 1, ev(ws, "count"))
