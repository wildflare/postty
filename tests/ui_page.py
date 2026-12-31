#!/usr/bin/env python3
"""ブラウザ: 起動・フォント・文字の幅・カーソル・焦点"""
import socket, subprocess, sys, time
from browser import DOM, click, ev, page, wait
from wt import check

with page() as ws:
    # WebGL なら canvas、DOM の描き方なら .xterm-rows
    check('端末が描画される',
          wait(ws, "!!document.querySelector('.xterm-screen canvas, .xterm-rows')"))
    # fit が見積もった端末がページからはみ出すと、スクロールバーが出て 1 行目が隠れる
    check('端末がページからはみ出さない',
          wait(ws, "document.documentElement.scrollHeight<=innerHeight"
                   "&&document.documentElement.scrollWidth<=innerWidth", 5),
          ev(ws, "[document.documentElement.scrollWidth, document.documentElement.scrollHeight,"
                 " innerWidth, innerHeight]"))
    check('?perf が無ければ、速さの表示は出ない', ev(ws, "document.getElementById('perf')") is None)
    check('裏の入力欄は、文章作成の補助を断る（Edge の青い点）',
          ev(ws, "[kbd.getAttribute('writingsuggestions'), kbd.spellcheck]") == ['false', False])
    check('WebGL で描いている' if not DOM else 'WebGL が無ければ DOM で描く',
          ev(ws, "!!document.querySelector('.xterm-rows')") is DOM)
    check('タイトルにサーバー名が入る',
          wait(ws, "document.title===%r+' \u2014 postty'" % socket.gethostname()),
          ev(ws, "document.title"))
    # データ URI の SVG は書き損じても表示が消えるだけで気づけない。実際に描かせて見る
    check('favicon が絵として読める',
          ev(ws, """new Promise(r=>{const i=new Image();
           i.onload=()=>r(i.width>0); i.onerror=()=>r(false);
           i.src=document.querySelector('link[rel=icon]').href;})""") is True)
    check('最初はパネルが閉じている', ev(ws, "!$('fp').open") is True)
    check('案内とヘルプに実際のコマンド名が入る',
          ev(ws, "fcmd") == ',files'
          and ev(ws, "[...document.querySelectorAll('.fcmd')].every(e=>e.textContent===',files')"),
          ev(ws, "fcmd"))

    # フォント欄を空にしてログインし直したら既定へ戻る。以前は前の指定が残った
    check('フォント欄を空にすると既定に戻る',
          ev(ws, "ff='serif'; fs='20'; applyFont(); ff=''; fs=''; applyFont();"
                 "term.options.fontFamily===FONT0.f && term.options.fontSize===FONT0.s") is True,
          ev(ws, "[term.options.fontFamily, term.options.fontSize]"))
    # 日本語フォントは ↓ などを全角で描き、1 マスと数える xterm.js では次の字が
    # 重なって消えたように見える。前に置いた wt-amb* で半角に描かれることを見る。
    # Noto Sans Mono CJK JP は ↓ を全角で描くので、付けないと 2 倍になる
    wid = """(async f=>{await document.fonts.load('14px '+f,'↓…').catch(()=>{});  // 無い書体は失敗する
      const w=t=>{const e=document.createElement('span');
       e.style.cssText='font:14px '+f+';white-space:pre;position:absolute';
       e.textContent=t; document.body.append(e);
       const x=e.getBoundingClientRect().width; e.remove(); return x;};
      return w('↓…')/w('MM');})"""
    cjk = "'Noto Sans Mono CJK JP'"
    check('（前提）日本語フォントは ↓ を全角で描く',
          ev(ws, f"{wid}({cjk!r})") > 1.5, ev(ws, f"{wid}({cjk!r})"))
    check('幅があいまいな記号は日本語フォントでも半角で描く',
          ev(ws, f"{wid}(AMB+{cjk!r})") < 1.3,       # 欧文の半角は 0.6em 前後と少し広い
          ev(ws, f"{wid}(AMB+{cjk!r})"))
    # ※ は欧文フォントに無いので全角のまま（重なる）。薄いので太らせた wt-amb3 で描く
    kome = """(async()=>{const f=[...document.fonts].find(f=>f.family==='wt-amb3');
      if(!f)return 'none'; await f.load().catch(()=>{});
      return [f.status, f.unicodeRange, AMB.includes('wt-amb3')];})()"""
    check('※ は太らせた 1 字のフォント（wt-amb3）で描く',
          ev(ws, kome) == ['loaded', 'U+203B', True], ev(ws, kome))

    print('-- 文字の幅 --')
    # 絵文字を wcwidth と同じ 2 マスに数える。Unicode 6 のままだと 1 マスと数えて、
    # 空白で桁を詰めるアプリ（mi のスクロールバー）が 1 マス左へずれる。
    # あいまい幅の記号は 1 マスのまま（wt-amb* の前提）。Unicode 12 以降の絵文字も 2 マス。
    # ❤️ と 👍🏽 は wcwidth どおり足し算のまま（1＋0、2＋2）、結合する濁点は 0
    wid = """(async()=>{const r=[];for(const s of ['\\u{1F629}','\\u2B50','\\u{1F972}','\\u{1FA96}','\\u{1FAE0}','\\u2191',
        '\\u2764\\uFE0F','\\u{1F44D}\\u{1F3FD}','\\u304B\\u3099']){
      await new Promise(f=>term.write('\\x1b[s\\x1b[1;1H'+s,f));
      r.push(term.buffer.active.cursorX);
      await new Promise(f=>term.write('\\x1b[u',f));}
      return r.join(',');})()"""
    check('絵文字は 2 マス、あいまい幅の記号は 1 マスで数える',
          ev(ws, "term.unicode.activeVersion") == 'wcwidth' and ev(ws, wid) == '2,2,2,2,2,1,1,4,2',
          ev(ws, wid))
    # glibc を上げて wcwidth が変わったら、ここで WIDE の作り直しに気づく
    wide = subprocess.run([sys.executable, 'tools/widetable.py', '--check'], capture_output=True, text=True)
    check('WIDE がこの機械の wcwidth と合っている', wide.returncode == 0, wide.stdout + wide.stderr)
    print('-- カーソルの点滅 --')
    # TUI は終了時に「通常のカーソル＝点滅しない」を出してくる。経路は terminfo の
    # cnorm（ESC[?12l）と DECSCUSR（ESC[Ps SP q）の 2 つで、xterm.js の cursorBlink
    # を書き換えるのもこの 2 つだけ。形と表示/非表示は通し、点滅だけこちらで守る
    def cur():
        # 描き方（WebGL／DOM）によらない状態を見る。?25 は coreService が持つ
        return ev(ws, """({blink:term.options.cursorBlink, style:term.options.cursorStyle,
                 shown:!term._core.coreService.isCursorHidden})""")
    def emit(seq, reset=True):
        """seq を流して、描き終わってからのカーソルの状態を返す"""
        if reset: ev(ws, "term.options.cursorBlink=true; term.options.cursorStyle='block'")
        ev(ws, f"new Promise(r=>term.write('{seq}\\x1b[?25h',r))")
        time.sleep(0.2)
        return cur()
    for name, seq in [('cnorm',              r'\x1b[?12l'),
                      ('連記の cnorm',        r'\x1b[?12;25l'),
                      ('DECSCUSR 2（非点滅）', r'\x1b[2 q'),
                      ('DECSCUSR 4（非点滅）', r'\x1b[4 q')]:
        d = emit(seq)
        check(f'{name} のあとも点滅が残る', d['blink'] is True, d)
    check('DECSCUSR の形は効く', emit(r'\x1b[4 q')['style'] == 'underline',
          ev(ws, "term.options.cursorStyle"))
    ev(ws, "term.options.cursorStyle='block'")
    # ?25 まで握り潰すと TUI の最中にカーソルが residue として残る。単体でも連記でも通す
    shown = "!term._core.coreService.isCursorHidden"
    for name, seq in [('単体 ESC[?25l', r'\x1b[?25l'), ('連記 ESC[?12;25l', r'\x1b[?12;25l')]:
        ev(ws, f"term.write('{seq}')")
        check(f'{name} でカーソルを隠せる', wait(ws, shown, 5, want=False), cur())
        ev(ws, r"term.write('\x1b[?25h')")
        check(f'{name} のあと戻せる', wait(ws, shown, 5), cur())

    print('-- 焦点が外れたまま戻らなくなる状態（これが「点滅しない」の正体）--')
    # 長く放置して戻ると、textarea に blur だけ来て focus が来ない状態に嵌まる。
    # activeElement は textarea のままなので打鍵は通るが、xterm は焦点が外れて
    # いると思ったままで、カーソルは点滅しない中抜きの枠から戻らない。
    # term.focus() は「すでに焦点がある」ので focus イベントを出さず、抜けられない
    def stuck():
        ev(ws, "kbd"
                ".dispatchEvent(new FocusEvent('blur'))")
        wait(ws, "!term.element.classList.contains('focus')", 5)
    def focused():
        return ev(ws, "term.element.classList.contains('focus')")
    def curcls():
        # 焦点が無いと xterm はカーソルを点滅しない中抜きの枠で描く（描き方によらない）
        return ev(ws, "term.element.className")

    stuck()
    check('嵌まった状態を作れた', focused() is False, curcls())
    check('それでも打鍵は通る（だから気づきにくい）',
          ev(ws, "document.activeElement.classList.contains('xterm-helper-textarea')") is True)
    # ここが肝。すでに焦点がある要素に focus() を当てても focus イベントは出ない
    ev(ws, "term.focus()"); time.sleep(0.3)
    check('term.focus() だけでは戻らない（一度外す必要がある理由）', focused() is False,
          curcls())
    # クリックで戻る
    click(ws, 300, 200)
    check('クリックすれば戻る', wait(ws, "term.element.classList.contains('focus')", 5),
          curcls())
    check('カーソルが点滅する形に戻っている',
          focused() is True and ev(ws, "term.options.cursorBlink") is True, curcls())
    # 窓が戻ってきたときにも戻る
    stuck()
    ws.cmd('Target.createTarget', url='about:blank')      # 別タブへ移る
    time.sleep(1)
    ws.cmd('Page.bringToFront')                           # 戻ってくる
    check('窓が戻ってきたときにも戻る',
          wait(ws, "term.element.classList.contains('focus')", 10), curcls())
    # □ が残る件の切り分け用の記録。xterm の中の名前に依るので、版を上げたら壊れうる
    if not DOM:
        # CPU で描く（cdp.py）ので毎秒 2 回ほどに落ちることがある。長めに待つ
        has = lambda w, v: f"recs.some(s=>s.includes(' {w} ')&&s.includes('{v}'))"
        ev(ws, "recs.length=0; kbd.blur()")
        check('□ を描いたら記録に残る（そのときの焦点の状態つき）',
              wait(ws, has('draw-hollow', 'xf=0'), 20), ev(ws, "recs.join('\\n')"))
        ev(ws, "term.focus()")
        check('■ に戻ったら記録に残る', wait(ws, has('draw-solid', 'xf=1'), 20),
              ev(ws, "recs.join('\\n')"))
        ev(ws, "term.options.cursorStyle='bar'; term.options.cursorStyle='block'")
        check('点滅の係を作り直したら記録に残る',
              wait(ws, has('blink-new', 'paused=0'), 20), ev(ws, "recs.join('\\n')"))
