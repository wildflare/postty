# 開発の手引き

コードを触る人のための手引き。設計の理由と実測値は `SPEC.md`、使い方は `README.md`（英語）と
`README.ja.md`（日本語）にある。

- **何ができているか**（現状）→ 1 章
- **どう動かすか**（ビルドとテスト）→ 2 章
- **どこに何があるか**（コードの地図）→ 3 章
- **触るときに気をつけること**（踏んだ罠）→ 4 章
- **次にやるなら**（残っている宿題）→ 5 章

---

## 1. 現状

WebSocket を使わず、HTTP の POST だけで PTY とブラウザを繋ぐ Web ターミナル。
**動いている。** PAM でログインし、xterm.js の画面で bash が使える。

| | |
|---|---|
| 認証 | PAM（SSH と同じシステムアカウント）。子プロセスで実行してループを止めない |
| 転送 | ロングポーリング。`cmd=r` の返事を保留し、PTY 出力が出た瞬間に返す |
| 並列 | `PT_WORKERS=N` でプロセス分割。既定は 1 |
| ファイラー | 端末に重ねるパネル。`,files` コマンドで開く（`PT_FILES` で変えられる）。閲覧・DL・UL のみ（DL のフォルダは zip、UL のフォルダは木のまま 1 ファイルずつ）。パスは制限しない（`SPEC.md` 10 章） |
| コピペ | `Ctrl-C`（選択があるとき）/ `Ctrl-V`。アプリからの `OSC 52` も受ける |
| 暗号化 | アプリ自身は平文 HTTP。TLS と HTTP/2 は前に立てる nginx に任せる（`nginx/postty.conf`、`SPEC.md` 12 章） |
| 通信量 | 放置中は `cmd=r` が 45 秒ごと。1 往復 653B、1 時間で約 52KB（`SPEC.md` 2 章に内訳と測り方）|

### いま分かっていないこと

- **平文 HTTP では `OSC 52` が「打鍵から 5 秒以内」しか通らない**（`execCommand` に
  transient user activation が要るため。LAN の IP で実測し、6 秒放置すると落ちた）。
  **HTTPS にすれば消える制限**で、nginx で HTTPS にしていれば起きない
  （`navigator.clipboard` は secure context でしか生えない）
- **カーソルが □（中抜きの枠）のまま残り、しばらくして勝手に ■ に戻る**（原因は
  まだ決まっていない）。仕組みと容疑は `SPEC.md` 9 章。□ が残ったら
  **戻る前に** Ctrl+Shift+L で入力の記録を取ってもらい、最後の `draw-hollow` の行
  （`ta` `xf` `has` `paused`）とその直前の行で引き金を決める。以前ここに置いていた
  コンソールの確かめ方（`.xterm-cursor` などを見るもの）は DOM の描き方の要素を
  見ており、WebGL では何も分からないので外した

---

## 2. ビルドとテスト

```sh
make          # postty を作る（web/ → build/page.h の変換を含む）
make test     # 受け入れテスト 232 項目（約 55 秒）
make stress   # 6 シェル並行 + 読み出しの 2 割を強制中断（約 5 秒）
make uitest   # ブラウザでの確認 337 項目（chromium が要る。test には含めない、約 2 分）
              # WebGL は SwiftShader で描く。WT_DOM=1 make uitest で DOM の描き方
make ubsan    # test と stress を UBSan（未定義動作）下で（約 55 秒）
make memcheck # test と stress を valgrind（メモリの誤りと漏れ）下で（約 60 秒）
make asan     # test と stress を ASan / UBSan 下で（カーネルによっては動かない。下記）
make clean

python3 tests/run.py files ime     # 名前で一部だけ（test_files.py と ui_ime.py）
```

**`make` を先に。** `tests/run.py` はビルドしない。直したあと `make` せずに流すと、
古い版を確かめることになる。

**テストの仕組み。** `tests/run.py` がパーツ（1 ファイル）ごとに実行ファイルを一時
フォルダへ写し、空きポートでサーバーを立て、並列に流す。本番の `PT_*` を継いだシェル
からでもそのまま流してよい（`run.py` が外す）。1 つのパーツは他のパーツを当てに
しないこと（順番も同時に何が動くかも決まっていない）。

**詰め込みすぎない。** `uitest` は chromium が重いので 3 つずつ。`uitest` と `memcheck` を
同時に流すと（4 コアの機械では）、時間で決まる項目が落ちる（実際に踏んだ）。落ちたら、まず
そのパーツだけを流し直して見分ける。

**Raspberry Pi では `make asan` の代わりに `make ubsan` と `make memcheck` を使う。**
`make asan` は起動直後に `sanitizer_allocator_primary64.h CHECK failed` で落ちる。
カーネルが `CONFIG_ARM64_VA_BITS=39` で、ASan のアロケータが決め打ちしている番地
（`0x500000000000`、48 ビット）を取れないため。コードとは無関係（手を入れる前の版でも
同じ）。試したこと:

| | 結果 |
|---|---|
| gcc 14 の ASan | 落ちる（上記） |
| clang 19 の ASan | 同じ理由で落ちる |
| HWASan（gcc・clang とも） | 落ちる。アロケータが `0x40000000000`（42 ビット）決め打ち |
| UBSan だけ | **動く** → `make ubsan` |
| valgrind memcheck | **動く** → `make memcheck`（アドレス空間の広さを問わない） |
| Raspberry Pi OS と DietPi | 落ちる（39 ビットは Raspberry Pi 4 のカーネル `linux-image-*+rpt-rpi-v8` の設定） |

**わざと埋めた不具合で確かめてある**（解放後の読み出し → `memcheck` が `Invalid read`、
符号付きのあふれ → `ubsan` が `runtime error`）。ASan そのもので見たいときは x86_64 か
48 ビットのカーネルで `make asan`。

**サーバーのログはパーツごとの一時フォルダにあり、終わると消える。** 起動に失敗したときと、
`--detect` の正規表現（ubsan・memcheck）に当たったときは `run.py` が中身を出す。
テストの中からは環境変数 `LOG` で読める。

**ブラウザ側を触ったら `make uitest` まで流す。** キー操作とフォーカスの挙動は
`make test` からは見えない。

ブラウザ側の JS を変えたら、構文だけでなく**未定義参照も確認する**こと。
`node --check` は構文しか見ないので、変数の定義漏れを見逃す（実際に見逃した）。

```sh
for f in web/js/*.js; do node --check $f; done
# さらに、ブラウザ API をモックして new Function(src)() まで実行すると確実
```

---

## 3. コードの地図

```
src/      サーバー（C）
web/      ブラウザ側の原本。index.html に css/ と js/ が差し込まれて 1 枚になる
tests/    テスト
tools/    ビルドの道具と、ときどき流すスクリプト
build/    生成物。触らない（page.html・page.h・検査用の実行ファイル）
postty                   出来上がり。systemd がここから動かすので場所を変えない
postty.service           systemd の unit（ひな形。PT_HOST などは drop-in で足せる）
nginx/postty.conf        前に立てる nginx の設定の例
README.md / README.ja.md / SPEC.md / HACKING.md   文書
```

| `src/` | 中身 |
|---|---|
| `wt.h` | 定数・起動時の設定（`extern`）・ファイルをまたぐ宣言 |
| `route.c` | 冒頭のエンドポイント一覧、`handle_cfg` `cb`（振り分け） `srv_free` `srv_bind` |
| `main.c` ※ | `worker_port` `name_ok` `beside_exe` `local_ip` `wt_log` `read_env` `spawn_workers` `announce` `main` |
| `shell.c` ※ | `shell_exec` `shell_open` `shell_close` `shell_resize` |
| `shell_monocs.c` ※ | `struct con` `attach` `ask` `answer` `take_keys` `give_keys` `pump_out` `shell_pump` |
| `password.c` ※ | `pam_conv_fn` `pam_child` `check_password` |
| `util.c` | `home_dir` `parent_dir` `base_name` `add_hdrs` `reply_status` `on_close` `drop_req` `take_body` `send_text` `utf8_len` |
| `auth.c` | `now_ms` `token_live` `ct_eq` `issue_token` `auth_ok` `login_*` `login_start` `handle_login` |
| `term.c` | `struct sess` `wbuf` `rbuf` `send_data`／下りの保留 `take_pend` `reply_pend` `flush_pend` `tm_cb` `rclose_cb`／上りの保留 `take_wreq` `wq_flush` `wev_cb` `wclose_cb`／`hold_pty` `caught_up` `hold_cb`／`shell_stop` `pty_cb` `shell_start` `sess_get` `sess_end_all` `handle_write` `handle_resize` `handle_read` |
| `files.c` | 一覧（`ls`）。`json_str` `read_dir` `handle_ls` |
| `transfer.c` | 上げ下げ。`download_headers` `file_fill` `handle_dl` `rel_ok` `open_dest` `handle_md` `handle_ul` |
| `zip.c` | フォルダの zip。書庫の部品 `put_*`、中身 `entry_done` `add_stored` `add_more` `push_children` `add_item`、`zip_fill` `zip_end` `zip_new` `handle_dz` |
| `stream.c` | 少しずつ作って流す。`stream_step` `stream_closed` `stream_start` |

※ は OS に頼る部分で、`#ifdef __MONOCS__` を使ってよいのはここだけ（`SPEC.md` 8 章）。触ったら
`tests/monocs.py`（実機）でも確かめる。

JS は `web/index.html` に並んでいる順につながって 1 つの `<script>` になる
（`const` `let` は共通のスコープ。名前を隠さないこと。4 章）。

| `web/js/` | 中身 |
|---|---|
| `lang.js` | 画面の言葉。`T(日本語, 英語)` と `data-ja`（`index.html`）。ブラウザの言語で決まる |
| `dom.js` | `$` `nap` `setHost` |
| `links.js` | URL と OSC 8 のリンク。`openLink` `URLRE` `linkTip` `notice` |
| `width.js` | 文字の幅。`WIDE` `useWcwidth` |
| `term.js` | 端末を作る（`term` `fit` `kbd`）、`applyFont` |
| `image.js` | 画像（Sixel・iTerm2）。`images` `drawImage` |
| `sound.js` | 音（DECPS とベル）。`tone` `stopSound` |
| `reclog.js` | 入力の記録（Ctrl+Shift+L）と、カーソルの □ の切り分け。`rec` `ptlog` `recordCursor` |
| `ime.js` | 日本語入力の穴を塞ぐ `patchIme`（1〜5） |
| `keyup.js` | キーを放したことも送る状態（`ESC[?9001h`）。`keyup` `heldKeys` `keySeq` |
| `cursor.js` | 点滅を守る CSI のハンドラ |
| `session.js` | `sid` `tok`・cookie・`api`・`toWorker`（`cmd=cfg`） |
| `login.js` | ログイン画面、`show`（画面の切り替え）、`guard`、`refocus` |
| `search.js` | 端末の中の検索 |
| `clipboard.js` | キー操作 `onKey`、コピーと貼り付け、右クリック、OSC 52 |
| `transport.js` | 上り `pump`（`q` `out` `busy`）、ログインが切れたとき `expired` `release`（`held` `shell`）、下り `readLoop`（`off`） |
| `filer.js` | 一覧とキー操作、OSC 9993 |
| `upload.js` | 上げるものを集める `walk` `readable`、送る `put` `putFile` `sendAll` `fup` |
| `main.js` | `start` と、最初の 1 歩 |

`web/css/` は `base`（色の変数と共通のボタン・入力欄）・`fonts`（`wt-amb*`）・`terminal`
（端末・リンクの行き先・検索欄）・`login`・`filer`。

| `tests/` | 中身 |
|---|---|
| `run.py` | サーバーを立てて並列に流す |
| `wt.py` | 共有の道具（HTTP クライアント・ANSI 除去・`check` / `summary`） |
| `shell.py` / `spawn.py` | シェル相手の道具 / 設定を変えたサーバーをもう 1 つ立てる（`fakepam.c` でログインも通せる） |
| `cdp.py` / `browser.py` | CDP を直接叩く / ページを開いて触って待つ（IME の道具も） |
| `test_*.py` | `shell` `resend`（送り直し） `session`（切断・追い出し・fd の漏れ） `poll` `flow`（背圧） `input` `auth` `expire`（ログインの期限） `files` `zip` `config` |
| `ui_*.py` | `page`（フォント・幅・カーソル・焦点） `ime` `transport` `expire` `clipboard` `links` `image` `sound` `keyup` `search` `filer` `upload` |
| `stress.py` | 並行シェルでの欠落検査 |
| `monocs.py` | このフォルダを Monocs の実機に送り、向こうで作って確かめる（`run.py` は通らない。実機のアドレスを渡す） |

| `tools/` | 中身 |
|---|---|
| `bundle.awk` | `index.html` の `@include` をファイルの中身に置き換える |
| `page.sh` | ページを 1 枚にして（`build/page.html`）、C の文字列（`build/page.h`）にする。Linux では `make` が呼び、Monocs では手で打つ |
| `,files.c` | Monocs でファイラーを開くコマンド（Linux ではシェルに植える関数） |
| `komefont.py` | ※ を太らせた 1 字のフォント（`wt-amb3`）を作って `web/css/fonts.css` の `/* komefont */` の行へ埋める。太さを変えるときだけ。fontTools と brotli が要る（`python3-fonttools` `python3-brotli`） |
| `widetable.py` | `web/js/width.js` の `WIDE` を作り直す（glibc を上げて幅が変わったときだけ）。`--check` は比べるだけで、`make uitest` が流す。node と CDN が要る |

**テストの共通部分は `wt.py` に置く。** パーツごとに持つと、接続失敗を握り潰す版と例外に
する版が混ざる（以前そうだった）。**サーバーは返事を最大 `POLLSEC`（45）秒保留するので、
タイムアウトは失敗ではなくふつうに起こる** —— 例外にすると、正常系でテストが落ちる。

**`wt.h` に足すのは、複数のファイルが要るものだけ。** 1 つでしか使わないものは
その `.c` の中で `static` にする。`struct sess` の中身は `term.c` の外へ出さない
（`cb()` が見るのは `sess_done()` だけ）。`src/` の `.c` は `Makefile` が全部拾う。

**前方宣言は置かない。** 使う関数を先に定義する順に並べる。

**`cb()` は振り分けだけ**にしてある。1 つの巨大な if/else に戻さないこと
（認証の分岐と PTY の分岐が同居すると読めなくなる）。

### ファイラーで踏むと痛いところ

**単一スレッドなので、ここで固まると全セッションのターミナルが止まる。**
だから `dl` と `dz` は 1 かたまり（64KB）ずつ作っては送り（`stream.c`）、`ul` は
ブラウザに 1MB ずつ切らせている。**libevent は本文を全部メモリに載せてからコールバックを呼ぶ**ので、
`evhttp_set_max_body_size` を上げるだけでは大きなファイルで RAM を使い切る。
`web/js/upload.js` の `CHUNK` と `wt.h` の `ULCHUNK` は必ず揃えること。

**フォルダのアップロードは、ブラウザが木を辿って 1 ファイルずつ送る。**
`dataTransfer.files` にはフォルダが**中身の無い 1 個の File** として入っているので、
それだけを見ていると空のファイルが 1 つ出来て終わる（実際にそうなっていた）。
入口は `webkitGetAsEntry()`。`readEntries` は 1 回に 100 件ほどしか返さないので
**空が来るまで呼び続けること** —— 1 回で済ませると大きなフォルダが黙って途中までになる。
サーバー側は `ul` の `d`（置き場からの相対フォルダ）を辿って無いところを作る。
ファイルが 1 つも無いフォルダには `md` を投げる（無いと空のフォルダだけが消える）。
`entry` が取れない相手向けの控えは、送る前に 1 バイト読んで**フォルダなら断る**
（`readable`）。`make uitest` は `webkitGetAsEntry` を潰してこの経路を通している。

**`dl` と `dz` は `stream.c` の上で流している。** 1 かたまり渡したら
`evhttp_send_reply_chunk_with_cb` の完了を待ってから次を作る（背圧）。作れるだけ作って積むと、
相手が遅いときにメモリを食い潰す。相手が切った場合は `stream_closed` → `end` で片付ける。
**この経路は `make memcheck` の「途中で切る」テストが見ている**ので、触ったら必ず流すこと。
1 かたまりを大きくすると、作っている間、全員の端末が待たされる。

**ブラウザ側を触ったら `make uitest` も流すこと。** xterm.js は自分が扱うキーを
`preventDefault` + `stopPropagation` するので、キー操作は `make test` では
見えない。「端末にフォーカスが残っていると Escape で閉じない」不具合は、これでしか
捕まらなかった（いまはモーダルの `<dialog>` なので、端末に焦点が残らない）。

**`page.h` の生成は行末の `\n` を保つこと。** 落とすと配信 HTML が 1 行に潰れ、
JS の `//` コメントが以降を全部飲み、折り返した文の単語が繋がる。**原本を見ても
気づけない**ので、`make test` が配信 HTML と `build/page.html` を丸ごと突き合わせている。

**`,files` コマンドはファイラーを開く唯一の経路**で、`shell_exec`（`shell.c`）と `filer.js` の
対で成立している。サーバーが
`export -f` でシェルに関数を植え、それが OSC 9993 を吐き、ブラウザの
`registerOscHandler(9993)` が拾う。**片方だけ直すと黙って効かなくなる**（エラーも
出ない。シェルは吐くだけ、ブラウザは知らないシーケンスを捨てるだけなので）。

**ファイル名は任意のバイト列で、UTF-8 とは限らない。** `json_str` が壊れたバイトを
`?` に落としているのは、そのまま出すと `JSON.parse` が一覧ごと落ちるため。
ブラウザ側でも行は `createElement` で組む（`innerHTML` に混ぜない）。

### ブラウザ側で覚えておくこと

**`Ctrl-C` / `Ctrl-V` は `attachCustomKeyEventHandler` 1 つで決まる。**
選択があるときの `Ctrl-C` はコピー、無ければ `^C`。`Ctrl-V` は `false` を返して
**ブラウザ既定の貼り付けに任せる**（xterm の paste ハンドラが端末へ流すので、
クリップボードの読み取り権限が要らない）。打鍵のたびに選択を消すのも同じ場所。
選択があるときの右クリックは、その下の `mousedown`（capture）で先に拾い、裏の textarea を
マウスの下へ移して選択の文字を全選択で入れる（メニューの「コピー」がそれを写す）。
その文字を残したままにすると次の入力に混ざるので、`copy` と次の `keydown` で空に戻す
（`SPEC.md` 9 章）。
選択が無いまま、マウスを取るアプリの中での右クリックは、`contextmenu`（capture）で
ブラウザのメニューを止める（アプリが自分のメニューを出す。`SPEC.md` 9 章）。

**`OSC 52` はこちらで受けている。** xterm.js は 52 を実装していない
（0/1/2/4/8/10/11/12/104/110/111/112 だけ）。自前でコピーを持つ TUI はこれしか
手段が無いので、受けないと**黙って捨てられる**。読み出し要求（`?`）には答えない。

**上りは `WCHUNK`（16384 文字）ごと。** サーバーは 64KB 超の本文を 413 で断り、
`pump()` は 413 を送り直しても通らないものとして捨てる。切らずに投げると大きな貼り付けが黙って消える。

### 3 つの中心的な仕掛け

**① 返事を保留する** — `handle_read` が `s->pend = req` して返事をしない。
PTY が出力すると `pty_cb` → `flush_pend` → `reply_pend` でその保留に返る。
これだけがサーバープッシュの正体。

**② 非破壊読み出し** — 出力は 1 本のバイト列で、`total`（総出力バイト数）だけが
目印。読んでも消えないので、応答が届く前に接続が死んでも同じ `since` で
読み直せる。POST ではこれが要る。

**③ セッションはプロセスに閉じている** — 1 リクエストは 1 セッションしか触らず、
セッション間で状態を共有しない。だから `PT_WORKERS` で分割してもロックが要らない。
**この性質を壊すとマルチワーカーが壊れる。**

---

## 4. 触るときに気をつけること

実際に踏んだものだけを挙げる。どれも一度は動かして初めて分かった。

### C 側

| 罠 | 症状 |
|---|---|
| **`closecb` を外さずに返事を送る** | あとで接続が閉じたとき解放済みの request を触って落ちる。付け外しは `util.c` の `on_close()` 1 箇所（`fn` が NULL で外す）。`term.c` は `take_pend` / `take_wreq` で取り出すと外れる形。`auth.c` の `login_done`、`stream.c` の `stream_step` も同じ関数で外す |
| **切断のコールバックで request を放っておく** | libevent は切れ方によって request を手放し、解放を利用者に任せる。放っておくと 1 つずつ漏れる。`closecb` の関数は必ず `drop_req()` を通す（`SPEC.md` 5 章） |
| **fd に `CLOEXEC` を付け忘れる** | あとから起きたシェルが継いで、閉じたはずの PTY やパイプが生き続ける。`forkpty` は付けてくれない。`pipe` ではなく `pipe2(…, O_CLOEXEC)` |
| **`exec` しない子を `fork` する** | `CLOEXEC` は `exec` のときにしか効かない。その子が動いている間、全員の接続と PTY が写しで生き続け、閉じても相手に伝わらない。最初に `close_range` で閉じる（`pam_child`） |
| **外のコマンドに名前をそのまま渡す** | `-` で始まる名前がオプションに読まれる（前に使っていた `zip` は空の書庫を返した）。名前の前に `--` を置く |
| **利用者の指すパスを `O_NONBLOCK` 無しで `open` する** | 名前付きパイプだと相手が現れるまで返らず、全員の端末が止まる。種類を `fstat` で見るのは開いた後なので間に合わない |
| **イベントループをブロックする処理を足す** | 全セッションのターミナルが固まる。PAM は同期だと 2.8〜3.5 秒止まるので子プロセスに逃がしてある |
| **本文を黙って切り詰める** | 大きな貼り付けが欠けたことに誰も気づけない。`take_body()` は収まらなければ `-1` を返し、呼び出し側が 413 にする |
| **LRU に `time(NULL)` を使う** | 秒単位では同じ秒に作られたセッションの順序が付かず、常に同じスロットだけ潰す。通し番号を使うこと |
| **子プロセスで `SIGCHLD` を戻し忘れる** | 親の `SIG_IGN` が exec を越えて継承され、`apt` など孫の `waitpid` が `ECHILD` で壊れる |
| **`bash --login` に任せる** | ログイン用の設定を読むだけで `chdir` はしない。明示しないとサーバーの cwd を引き継ぐ |
| **知らない `cmd` で `sess_get()` を呼ぶ** | 打ち間違いや悪戯の 1 リクエストでシェルが 1 つ起き、ついでに使用中のセッションを追い出す。知っている `cmd` だと確かめてから呼ぶ |
| **追い出しで `tm` を先に `event_free` する** | `reply_pend()` が `take_pend()` 経由で解放済みの `tm` を触る。**ASan では出ない**（読むのが未計装のシステム libevent の中なので）。順序は「保留を返す → free」 |
| **`shell_start()` の失敗を握り潰す** | セッションは出来ているのにシェルが無い状態になり、`cmd=r` が永久に保留されてブラウザが黙って待ち続ける。失敗したら `done` にする |
| **保留に生の `since` を持つ** | サーバーを入れ替えたり追い出されたりすると、クライアントは前の位置（大きな `since`）のまま来る。新しいセッションは `total=0` から始まるので、生の値で保留すると `flush_pend` がいつまでも `n=0` になり、**画面が真っ白のまま固まる**。`rbuf` が切り下げた `next` を持つこと |
| **未使用のスロットに `shell_stop()` を掛ける** | `pty` が 0 のままなので「シェル無し」の `-1` と区別が付かず、**標準入力を閉じる**。後始末は `sid[0]` を見て、使用中のときだけ |
| **案内を bind より先に出す** | 「listening on ...」のあとに bind 失敗が出て、読む側に嘘をつく。`srv_bind` → `announce` → `event_base_dispatch` の順 |
| **PTY への `write` が返さなかったぶんを捨てる** | PTY マスタは非ブロッキング。tty の入力バッファが埋まると `EAGAIN` を返す。`break` して残りを捨てていたので、**大きな貼り付けが 4096 バイト単位で欠けた**（96000B → 91904B）。`take_body` が「黙って切り詰めない」ために 413 を返しているのと矛盾していた。書き切るまで返事を保留する（`wq_flush`）|
| **上りの保留に打ち切りを付ける** | 読まないコマンドが前面に居る間 `cmd=w` が返らないのは正しい（実機の端末が詰まるのと同じ）。途中まで書いたものは取り返せないので、時間で切ると**どこまで入ったか分からなくなる** |
| **送り直しを、続きの打鍵と混ぜる** | サーバーは番号（`n=`）が同じなら書かずに 200 を返す。同じ番号で中身を変えると、増えたぶんが消える。返事を貰うまで `out` をそのまま送る |
| 出力バッファを小さくする | 64KB だと `find /usr \| head -30000` で 10.3% 欠けた。256KB で 0% |

### ブラウザ側

| 罠 | 症状 |
|---|---|
| **`@xterm/addon-image` の版を上げる** | `image.js` は内部の `_handlers` `_renderer` `_ctx` に触っている（`_renderer` の差し替えは 0.10 で要らなくなる見込み）。`make uitest` の `ui_image` で確かめる |
| **端末に重ねる canvas を `desynchronized` で作る** | 環境によっては透明にならず、下の文字が全部隠れる。画像アドオン 0.9.0 がこれで、`image.js` が差し替えている。手元の Chromium（GPU を使わず CPU で描く）では再現しない |
| **`term.write` を待たずに次の `cmd=r` を出す** | サーバーの背圧が効かなくなり、xterm.js の中に溜まる（`SPEC.md` 3 章） |
| **CSS の `font` の一括指定に `inherit` を混ぜる** | `font:1.2em/1 inherit` は `inherit` を他の値と並べられないので**宣言ごと捨てられる**。エラーも出ず、ボタンや入力欄がブラウザ既定（Arial 13px）のまま気づけなかった。`font:inherit;font-size:1.2em` と分けて書く |
| **`web/css/fonts.css` の `/* komefont */` の行を手で直す** | base64 のフォントが 1 行に入っている（`wt-amb3`）。`komefont.py` が丸ごと書き換えるので手で直しても消える |
| **`web/js/width.js` の `WIDE` を手で直す** | `make uitest` の「WIDE がこの機械の wcwidth と合っている」が落ちる。`python3 tools/widetable.py` で作り直し、`make` する |
| **裏のタブにも `cmd=r` を保留させておく** | ブラウザは HTTP/1.1 の接続を 1 オリジン 6 本まで（タブ共有）。同じサーバーのタブが 6 枚あると保留で埋まり、見ているタブの `cmd=w` が最大 `POLLSEC` 秒待たされて、打鍵が遅れてまとめて出る。`ss -tn state established '( sport = :22888 )'`（nginx を通さず直に繋いでいるとき） で 1 クライアントから 6 本ちょうどなら疑う。`visibilitychange` で切っている |
| **上りの POST を並行させる** | 到着順が入れ替わり `ls` が `sl` になる。送信中は 1 本に絞ること |
| **`localStorage` / `sessionStorage` はオリジン単位** | ポートが変わると別物。ワーカー移動で `sid` を失い、ポート間をさまよう（実測で平均 3.9 回、最大 14 回リダイレクト）。`sid` は URL で引き継いでいる |
| **`term.focus()` で焦点が戻ると思う** | 中身は `textarea.focus()`。すでに焦点がある要素に当てても `focus` イベントは出ないので、xterm の内部フラグは false のまま。放置後に「打鍵は通るのにカーソルが中抜きの枠のまま」になったらこれ。一度 `blur()` してから当て直す |
| **xterm のオプションを焦点の無い瞬間に変える** | `term.options` を変えるたび（`theme` などオブジェクトは同じ中身でも毎回）、WebGL の描き方は点滅の係を作り直し、そのとき焦点が無いと**点滅が止まったまま**生まれる。カーソルが □ で残り、その行に出力が来るまで戻らない。「□ が残る」の容疑の 1 つ（`SPEC.md` 9 章） |
| **`cmd=r` の応答を 401/410 だけで場合分けする** | 504 など前段が返したものを取りこぼす。本文（HTML のエラーページ）が端末に書かれ、位置も見失う。`r.ok` と `Number.isFinite` の両方を見ること |
| **`+r.headers.get('X-Offset')` で位置を取る** | `headers.get` は無いヘッダに `null` を返し、**`+null` は `NaN` ではなく `0`**。`Number.isFinite` は `0` を通すので、ヘッダを削るプロキシが `200` を返した瞬間に `off=0` へ落ち、バッファを丸ごと送り直させる（避けたかったことがそのまま起きる）。空でないことを見てから数に直すこと |
| **応答ヘッダを各所で直接書く** | `Cache-Control` と `Content-Type` が 4 箇所に散り、片方だけ直る事故になる。本文のある応答は `add_hdrs(req, ctype)` を通すこと。本文の無い `reply_status` だけは `no-store` を付けない（実害が無く、`cmd=w` は打鍵のたびに飛ぶ） |
| **`Content-Type` を空にして削る** | libevent は「無ければ足す」ので空で先に置けば抑えられるが、ブラウザが HTML と判定せずページが真っ白になる。`charset` だけ落として `text/html` にすること（BOM が charset を担保している）。`Date` を空にするのも同じ手で通るが HTTP 違反なのでやらない |
| **`fetch` に `body:''` を渡す** | 本文が無くても `Content-Type: text/plain;charset=UTF-8`（38B）が付く。`cmd=r` は放置中も飛び続けるので効く。渡さないこと |
| **ページ本体を素で返す（キャッシュ指定なし）** | ブラウザが古いページを掴んだままになり、直してサーバーを入れ替えても直らない。`send_text` が `Cache-Control: no-store` を付けている |
| **cookie に秘密を置く** | 毎リクエストのヘッダに載る。`cmd=r` は 45 秒ごと、`cmd=w` は打鍵のたびなので 1 時間に数百回流れる。パスワードは `localStorage`（サーバーへ送られない）。`HttpOnly` は JS から付けられず `Secure` は HTTPS が要るので、cookie にしても防御は増えない |
| `crypto.subtle` を使う | HTTPS か localhost でしか有効にならない。平文 HTTP では `undefined` |
| **カーソルの点滅を端末に決めさせる** | `cursorBlink` を書き換えるのは `CSI ?12` と `CSI Ps SP q`（DECSCUSR）の 2 経路。terminfo の `cnorm` が「通常のカーソル＝点滅しない」なので `nano`・`htop` を抜けると、DECSCUSR の偶数指定なら `vim` の類で点滅が戻らない。両方とも握り潰してある（`?12` は `\E[?12;25l` の連記もある）。`?25` と DECSCUSR の「形」は通すこと |
| **`start()` の中でハンドラを張る** | `start()` はログインのたびに呼ばれる。`term.onResize` をここに置くと、ログインし直すたびハンドラが増えて `cmd=z` が二重三重に飛ぶ。1 度でいいものはモジュール直下へ |
| **既存の名前を隠す** | `term.onResize(({cols,rows})=>…)` の `rows` がファイラーの `rows` を、アップロードの `off` が端末の読み出し位置 `off` を隠していた。IME の対策を足したときも、列を `q`（打鍵の待ち行列）、送る関数を `send`（アップロード）と名付けて隠した（いまは `commits` / `emit`）。どれも当時は無害だったが、次に触る人が踏む |
| **IME の確定を xterm.js に任せる** | 確定した文字は textarea から `setTimeout(0)` の中で切り出される。描き直しで詰まっている間（Claude Code の応答中）は打鍵がタイマーを追い越すので、古い位置で切る・旗が 1 本しかなくて確定が消える・差分が確定をまたいで二重になる、が起きる。`web/js/ime.js` が塞いでいる（右クリックのメニューが残した選択で起きる 5 つめも含めて 5 つ）。keydown と字は別のタスクで来うるので、差分を取るタイマーが字より先に走っても消えないようにしてある（`SPEC.md` 9 章）。**`uitest` の IME の項目は時間の巡り合わせで出たり出なかったりするので、各 3 回回している**。1 回通っただけで直ったと思わないこと |
| **1 回の `cmd=w` に上限があることを忘れる** | サーバーは `RDMAX`（64KB）超を 413 で断り、`pump()` はそれを捨てる（送り直しても通らない）。`WCHUNK`（16384 文字）で切ること。UTF-8 は 1 単位あたり最悪 3 バイトなので 64KB に必ず収まる |
| **xterm にフォーカスが残る** | xterm は自分が扱うキーを `preventDefault` + `stopPropagation` するので、bubble のハンドラに届かない。ファイラーはモーダルの `<dialog>` で開き、後ろの端末に焦点を残さない |

### セキュリティ

`SPEC.md` 12 章に現在地をまとめてある。要点だけ再掲する。

- **アプリ自身は平文 HTTP。** そのまま晒すとパスワードもトークンも打鍵も画面も
  流れる。TLS は nginx で終端する（`nginx/postty.conf`）。
  勘所は `proxy_read_timeout` と `PT_HOST=127.0.0.1`（アプリを LAN に直接出さない）の 2 つ
- `localStorage` の平文パスワードは HTTPS でも残る。ブラウザのパスワード
  マネージャに任せる形も試したが、自前で持つ形に戻した

### 運用

| 罠 | 症状 |
|---|---|
| **テストが本番の生成物を潰す** | サーバーは起動時に実行ファイルの隣へ `postty.url` を書く。以前はテストが本番の案内を上書きしていた。`tests/run.py` は実行ファイルを一時フォルダへ写してから動かす |
| **テストのポートを決め打ちにする** | 本番を追い出してログインできなくなる事故が起き、ポートを分けたあとも、別のサービスが先に使っていて流せなくなった。空きポートを借りる（`wt.free_port`） |
| **`pkill -f <パターン>`** | 自分のシェルのコマンドラインにも一致して自分ごと殺す。2 回踏んだ。PID を直接指定する（`pkill -x postty` は本番まで殺す） |
| **`api()` で直に打鍵を送る（uitest）** | 打鍵と貼り付けは `onData` → `q` → `pump` と非同期に流れるのに、`api('/?cmd=w'…)` は直行するので**追い越す**。貼った文字列より先に `^C` が着き、貼ったものがプロンプトに残って次のコマンドと繋がる。混ぜる前に `idle(ws)` で列を空にすること |
| **テスト側で `urlopen` の例外を握らない** | 保留（最大 `POLLSEC` 秒）が来ただけで落ちる。`wt.req()` は `(0, 理由, {})` で返すので、呼び手が判断する |
| `pgrep -x <15 文字超>` | プロセス名は `comm` が 15 文字までしか保持しないので見つからない |
| **`pgrep -x postty` でテスト用サーバーを探す** | 本番も同じ名前なので両方拾う。`tests/run.py` が `SRV_PID` で PID を渡している |
| **Makefile の変数の行末にコメントを書く** | `make` は `#` の前の空白まで値に含める |
| 測定中に別のサーバーが動いている | 古いバイナリの応答を見て「変更が反映されない」と誤診する |
| **ビルド後に restart を忘れる** | systemd が動かしているのは古いバイナリのまま。上と同じ誤診をする |
| **入れ替えたのにブラウザを再読み込みしない** | 開いていたタブは 401 → `showLogin()` で**その場でログイン画面に差し替わる**だけ。ログインし直しても JS は古いままなので、直した症状がそのまま再現する。配信側は `Cache-Control: no-store` なのでサーバーは新しい。**Ctrl+Shift+R で読み直すこと** |

---

## 5. 次にやるなら

`SPEC.md` の「制限」と同じ。優先度の高い順。

| | 内容 | 目安 |
|---|---|---|
| 1 | **複数ビューア**。保留がセッションあたり 1 本なので、同じ `sid` を 2 画面で開くと空応答の取り合いになる。複数持てるようにすれば画面共有になる | 中 |
| 2 | **アップロードの再開**。サーバーは `off` を指定して書けるので**受け側は既にできている**が、ブラウザは同じファイルを選び直すと `off=0` から上書きする。中断したファイルの大きさを `ls` で見て続きから送ればよい | 小 |
| 3 | xterm.js の CDN 依存をやめる（オフラインで動かない）。上げるなら IME の対策（内部の名前に触っている）を `uitest` で確かめる | — |

TLS は nginx に任せる（`nginx/postty.conf`、`SPEC.md` 12 章）。アプリに TLS を持たせる版も
作ったが、libevent が HTTP/2 を話せないので採らなかった。

### 測って「やらない」と決めたこと

同じ検討を繰り返さないために残してある。詳細は `SPEC.md`。

- **userspace の最適化** — PTY 読み取りを 4KB→64KB にしても CPU は 53.7%→50.0%。
  `wbuf` を memcpy にしても 50.7%。CPU の 6 分の 5 がカーネル側なので効かない
- **貼り付けの上限を上げる** — 改行の無い長い 1 行は 4095 バイトで切れるが、
  **これは tty の行規律（canonical mode）で、こちらでは直せない**。postty を
  通さない素の PTY でも同じ:

  ```
  改行なし 10000B: 送った 10001 → 着いた 4096
  100B の行 × 100: 送った 10000 → 着いた 10000
  ```

  効くのは `cat` `wc` `read` など canonical mode で読むアプリだけ。実測では
  990,000B（100B の行 × 10000）を `cat` へ貼って全部着き（`cmd=w` 61 本・0.2 秒）、
  60000 文字の 1 行をプロンプトへ貼っても `${#V}` は 60000 だった（readline は
  raw mode なので行の上限が無い）。**同じ調査を繰り返さないこと**
- **ふつうの出力のために、1 回に返す上限を上げる** — 16KB→64KB にしても 1 回あたり 16KB→17KB で
  ほとんど変わらない。`flush_pend` が出力の到着と同時に返すため、1 回で返る量は
  上限ではなく RTT のあいだにシェルが出した量で決まる。**絵の続くプログラム（ゲーム）だけは別**で、
  2026-12-30 に 256KB（`OUTMAX`）へ上げた（`SPEC.md` 3 章）
