CC = gcc

CFLAGS  = -std=gnu2x -D_GNU_SOURCE -Wall -Wextra -Ibuild
LDFLAGS = -levent -lutil -lpam -lz
DEBUG   = -O1 -g -fno-omit-frame-pointer

# どれを使うかはソースの #ifdef が決める（src/wt.h の頭）。Monocs の make もこのファイルを読む
SRC = $(wildcard src/*.c)
HDR = src/wt.h build/page.h
WEB = $(wildcard web/css/*.css web/js/*.js)

RUN = python3 tests/run.py

.PHONY: all run test stress uitest asan ubsan memcheck clean

all: postty

postty: $(SRC) $(HDR)
	$(CC) $(CFLAGS) -O2 -o $@ $(SRC) $(LDFLAGS)

build/page.h: web/index.html $(WEB) tools/bundle.awk tools/page.sh
	@sh tools/page.sh

run: postty
	./postty

# ---- テスト ----
# どれも tests/run.py がパーツごとに自分のサーバーを（空きポートで）立て、並列に流す。
# 1 つだけ流すなら python3 tests/run.py files

# 受け入れテスト
test: postty
	@$(RUN) test

# 並行シェルで出力が欠けないかを見る
stress: postty
	@$(RUN) stress

# ブラウザでの確認。Escape やキー操作は実機でないと見られない。
# chromium が要るので test には含めない。重いので 3 つずつ（詰めると時間で決まる項目が揺れる）
uitest: postty
	@$(RUN) -j3 ui

# ---- メモリと未定義動作 ----
# test と stress を検査つきで流し、サーバーのログに検出が出たら失敗にする

# ASan / UBSan。カーネルの仮想アドレスが 48 ビット要るので、Raspberry Pi 4（39 ビット）では
# 起動直後に落ちる。ここでは下の 2 つを使う
asan: build/wt_asan
	@$(RUN) --bin $< --detect 'ERROR|runtime error' test stress

# 未定義動作だけ。影のメモリを使わないので 39 ビットのカーネルでも動く
ubsan: build/wt_ubsan
	@$(RUN) --bin $< --detect 'runtime error' test stress

# fork した子（PAM の照合・exec 前のシェル）は見ない
VALGRIND = valgrind -q --child-silent-after-fork=yes --leak-check=full \
  --show-leak-kinds=definite,indirect

# メモリの誤り（解放後の使用・範囲外・未初期化）と漏れを valgrind で見る。
# アドレス空間の広さを問わない。-q なので、==PID== の行が出ればそれが検出
memcheck: build/wt_debug
	@$(RUN) --bin $< --detect '^==[0-9]+==' --wrap '$(VALGRIND)' test stress

build/wt_asan:  FLAGS = -fsanitize=address,undefined
build/wt_ubsan: FLAGS = -fsanitize=undefined
build/wt_asan build/wt_ubsan build/wt_debug: $(SRC) $(HDR)
	$(CC) $(CFLAGS) $(DEBUG) $(FLAGS) -o $@ $(SRC) $(LDFLAGS)

clean:
	rm -rf build postty
