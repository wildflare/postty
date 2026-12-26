#!/usr/bin/env python3
"""音（DECPS とベル）。シェルから本物の経路で流して、いつ・どの高さの音を並べたかを見る"""
import time
from browser import check, click, ev, key, page, wait

# 並べた音 [高さ, 始まり, 終わり] を window.__tones に貯める
SPY = """(()=>{window.__tones=[]; const P=AudioContext.prototype, make=P.createOscillator;
  P.createOscillator=function(){const o=make.call(this), t=[0,0,0]; const {start,stop}=o;
    o.start=a=>{t[0]=Math.round(o.frequency.value); t[1]=a; __tones.push(t); start.call(o,a);};
    o.stop=a=>{if(a!==undefined)t[2]=a; stop.call(o,a);}; return o;};})()"""
sh = lambda ws, s: ev(ws, f"term.paste({s!r}); q.push('\\r'); pump()")
count = lambda ws, n: wait(ws, f"__tones.length==={n}", 10)
clear = lambda ws: ev(ws, "__tones.length=0; stopSound()")

with page() as ws:
    ev(ws, SPY)
    print('== 触る前 ==')
    sh(ws, r"printf '\033[7;8;1;3,~\a'; echo A''B")
    wait(ws, "term.buffer.active.getLine(term.buffer.active.baseY+term.buffer.active.cursorY-1)"
             ".translateToString(true).endsWith('AB')", 10)
    check('ページを触る前の音は捨てる', ev(ws, "__tones.length===0 && audio===null") is True)

    print('== DECPS ==')
    click(ws, 300, 300)
    ev(ws, "term.focus()")
    check('触ると鳴らせる', wait(ws, "navigator.userActivation.hasBeenActive", 5))
    sh(ws, r"printf '\033[5;8;1;0;10;25;99,~'")
    count(ws, 4)
    t = ev(ws, "__tones")
    check('1〜25 が C5〜C7。大きすぎる数は C7', [x[0] for x in t] == [523, 880, 2093, 2093], t)
    near = lambda a, b: abs(a - b) < 0.001
    check('長さは 1/32 秒ごと。0 は休みで、その分だけ間があく',
          near(t[0][2] - t[0][1], 0.25) and near(t[1][1] - t[0][2], 0.25) and near(t[2][1], t[1][2]), t)
    check('音の機能が動いている', wait(ws, "audio.state==='running'", 5))
    sh(ws, r"printf '\033[5;8;3,~'")
    count(ws, 5)
    check('後から届いた音は、前の曲の後ろに続く', near(ev(ws, "__tones[4][1]"), t[3][2]))
    check('鳴り終わったら止めておく', wait(ws, "sounding.size===0 && audio.state==='suspended'", 5))
    clear(ws)
    sh(ws, r"printf '\033[0;8;1,~\033[5;0;1,~\033[5;8,~\033[,~'; printf '\033[5;1;8,~'")
    check('音量 0・長さ 0・音なしは鳴らない', count(ws, 1) and ev(ws, "__tones[0][0]") == 784)

    print('== 止める ==')
    clear(ws)
    sh(ws, r"printf '\033[5;64;1;3;5;6;8,~'")
    count(ws, 5)
    key(ws, 'c', 'KeyC', 67, ctrl=True)
    check('Ctrl-C で、まだ鳴っていない分も止まる', wait(ws, "sounding.size===0", 3))
    sh(ws, r"printf '\033[5;8;1,~'")
    check('止めた後の音は、すぐ鳴る', count(ws, 6) and ev(ws, "__tones[5][1]-audio.currentTime") < 0.1)

    print('== ベル ==')
    time.sleep(0.5)
    clear(ws)
    sh(ws, r"printf '\a\a\a\033]0;title\a'")
    time.sleep(1)
    check('続けて届いたベルは 1 つ。タイトルの終わりの BEL は数えない',
          ev(ws, "__tones.map(t=>t[0]).join()") == '800', ev(ws, "__tones"))

    print('== 鳴らす時を過ぎたもの ==')
    clear(ws)
    ev(ws, "replay=true; term.write('\\x1b[5;8;1,~\\x07', ()=>{replay=false})")
    time.sleep(0.3)
    ev(ws, "document.dispatchEvent(new Event('visibilitychange'))")
    ev(ws, "term.write('\\x1b[5;8;1,~')")
    time.sleep(0.3)
    check('出し直しの分と、裏から戻った直後の分は鳴らない', ev(ws, "__tones.length") == 0)
    time.sleep(1)
    ev(ws, "term.write('\\x1b[5;8;1,~')")
    check('その後は鳴る', count(ws, 1))
