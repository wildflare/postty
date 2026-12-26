#!/usr/bin/env python3
"""ブラウザ: 日本語入力（web/js/ime.js の 1〜5）。

時間の巡り合わせで出たり出なかったりする穴なので、詰まりが要るものは 3 回ずつ流す。"""
import time
from browser import compose, composing, ev, k229, key, page, wide_space
from wt import check

def clog(ws):
    """画面の描き直しで 400ms 詰まった状態を作る（評価を待たずに返る）"""
    ws.cmd('Runtime.evaluate', expression=
           "setTimeout(()=>{const t=Date.now();while(Date.now()-t<400);},0)")

def got_after(ws, typing):
    """typing() で打ってから Enter まで押し、端末から出て行った文字を返す"""
    ev(ws, "imeGot=''")
    typing()
    key(ws, 'Enter', 'Enter', 13); time.sleep(0.8)
    return ev(ws, "imeGot")

with page() as ws:
    ev(ws, "term.focus(); window.imeGot=''; term.onData(d=>imeGot+=d)")

    # 詰まっている間に「確定 → すぐ Enter」。ブラウザは打鍵をタイマーより先に捌く
    # ので、xterm が setTimeout(0) で記録する end が古いまま切り出される。
    # 修正前は 3 回とも '' か '日' だけになった
    def right_after():
        compose(ws, ['に'], 'に'); time.sleep(0.2)
        clog(ws)
        compose(ws, ['ほ', 'ほん', 'ほんご', '日本語'], '日本語')
    got = [got_after(ws, right_after) for _ in range(3)]
    check('詰まっていても確定した文字は Enter より先に全部届く', got == ['に日本語\r'] * 3, got)

    # 変換の途中で焦点が外れる。xterm は blur で textarea を空にするので、
    # 修正前は確定ぶん（う）が消えた
    def blurred():
        compose(ws, ['あい'], 'あい'); time.sleep(0.2)
        composing(ws, 'う')
        ev(ws, "kbd.blur(); term.focus()")
    got = got_after(ws, blurred)
    check('変換中に焦点が外れても消えない', got == 'あいう\r', got)

    # 詰まっている間に確定を 2 つ重ねて、3 つめを変換中のまま。xterm の送信待ちの
    # 旗と位置は 1 組しかないので、修正前は間の確定が消えた（'書毛'）。旗だけ
    # 直すと、古いタイマーや 229 の差分が確定ぶんを二重に送った（'書書句毛'）
    def overlapped():
        clog(ws)
        compose(ws, ['か', '書'], '書')
        compose(ws, ['く', '句'], '句')
        composing(ws, 'け'); time.sleep(0.8)
        k229(ws); ws.cmd('Input.insertText', text='毛'); time.sleep(0.3)
    got = [got_after(ws, overlapped) for _ in range(3)]
    check('確定が重なっても途中のぶんが消えない', got == ['書句毛\r'] * 3, got)

    # 確定の直後に、変換せずに入る文字（229 の keydown のあと直接 textarea へ）
    def space_between():
        clog(ws)
        compose(ws, ['あ'], 'あ')
        wide_space(ws)
        compose(ws, ['い'], 'い'); time.sleep(0.8)
    got = [got_after(ws, space_between) for _ in range(3)]
    check('確定の直後の変換しない文字も一度だけ届く', got == ['あ\u3000い\r'] * 3, got)

    # keydown と字が別のタスクで来る（実機の IME は WM_KEYDOWN と字が別のメッセージ）。
    # 間にタイマーが入ると、差分が空のまま終わるか（確定を送ったあと）、送信待ちの
    # 旗のせいで差分の道へ回らず切り出しにも間に合わない（確定を送る前）
    def late_space(gap_before):
        compose(ws, ['あ'], 'あ')
        time.sleep(gap_before)
        wide_space(ws, gap=0.1)                            # タイマーが先に走る
        compose(ws, ['い'], 'い'); time.sleep(0.8)
    for name, gap in [('確定を送ったあと', 0.3), ('確定を送る前', 0)]:
        got = [got_after(ws, lambda: late_space(gap)) for _ in range(3)]
        check(f'keydown より字が遅れても消えない（{name}）', got == ['あ\u3000い\r'] * 3, got)

    # 右クリック（メニュー用）は選択の文字を textarea に入れて全選択したまま残す。
    # そこで変換すると選択を置き換えて頭から入るが、xterm は start を古い長さに
    # するので、修正前は確定が空で消えた（10/10 の記録。commit 23 5）
    def over_selection():
        ev(ws, "kbd.value='普通にドラッグ → 反転したところを右クリック'; kbd.select()")
        compose(ws, ['の', 'のな', 'のなか', 'のなかで', 'のなかでは'], 'のなかでは')
        time.sleep(0.5)
    got = got_after(ws, over_selection)
    check('textarea に選択が残っていても確定した文字が届く', got == 'のなかでは\r', got)
