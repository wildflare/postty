#!/usr/bin/env python3
"""並行シェルで出力が1行も欠けず順序も保たれることを確認する。
   読み出しを2割の確率で強制中断し、同じ since から読み直しても壊れないかを見る。"""
import threading, time, sys, socket, random
from wt import PORT, TOK, clean, newsid, w, r

CLIENTS=6; LINES=60      # MAXS=8 未満にする

results={}
def client(idx):
    sid=newsid()
    w(sid)                                           # シェル起動
    time.sleep(1.2)
    off=int(r(sid,0,timeout=5)[2].get('X-Offset',0))
    w(sid, "stty -echo; PS1=''\r")
    time.sleep(0.5)
    off=int(r(sid,off,timeout=5)[2].get('X-Offset',off))

    w(sid, f'for i in $(seq 1 {LINES}); do echo "C{idx}-$i"; sleep 0.03; done\r')
    buf=b''; aborted=0; deadline=time.time()+40
    while time.time()<deadline:
        if random.random()<0.2:                      # 応答を受け取らずに切る
            try:
                s=socket.create_connection(('127.0.0.1',int(PORT)),timeout=5)
                s.sendall(f'POST /?cmd=r&sid={sid}&since={off} HTTP/1.1\r\n'
                          f'Host: x\r\nX-Token: {TOK}\r\nContent-Length: 0\r\n\r\n'.encode())
                time.sleep(0.02); s.close(); aborted+=1
            except OSError: pass
            continue
        st,b,h=r(sid,off,timeout=30)
        if st!=200: results[idx]=(f'status {st}',None); return
        buf+=b; off=int(h.get('X-Offset',off))
        if f'C{idx}-{LINES}\n' in clean(buf): break

    got=[l for l in clean(buf).split('\n') if l.startswith(f'C{idx}-')]
    want=[f'C{idx}-{i}' for i in range(1,LINES+1)]
    results[idx]=('ok' if got==want else '不一致', f'{len(got)}/{LINES}行 abort={aborted}')

print(f'{CLIENTS} シェル並行 × {LINES}行出力（読み出しを2割の確率で強制中断）')
t0=time.time()
ts=[threading.Thread(target=client,args=(i,)) for i in range(CLIENTS)]
for t in ts: t.start()
for t in ts: t.join()
el=time.time()-t0

bad=0
for i in sorted(results):
    st,d=results[i]
    print(f'  shell{i}: {st}  {d}')
    if st!='ok': bad+=1
print(f'{el:.1f}s')
print('=== ' + ('全シェルで出力が完全一致' if not bad else f'{bad} 件 NG') + ' ===')
sys.exit(1 if bad else 0)
