/* postty 共通ヘッダ。

   ファイルは機能で分けてある:
     route.c  リクエストの振り分け（cb）と待ち受け
     auth.c   ログインとトークン
     term.c   セッション（出力の窓・保留・背圧）
     files.c  ファイラーの一覧（ls）
     transfer.c  ファイルの上げ下げ（dl / ul / md）
     zip.c    フォルダを zip にして流す（dz）
     stream.c  少しずつ作って流す（上の 2 つが使う）
     util.c   どこからも使う小物
   Linux でも Monocs でも、このフォルダのまま動く。土台（OS）で変わるのは次の所だけで、#ifdef は
   ここ以外に持ち込まないこと:
     main.c      起動・設定・ワーカー（Linux は main、Monocs は service_*）
     shell.c     PTY の先で bash を起こす（Linux）
     shell_monocs.c   同じ関数を、コンソールの写しで（Monocs）
     password.c  パスワードの照合（PAM か /etc/htdigest）

   ここに置くのは「複数のファイルが要るもの」だけ。1 つでしか使わないものは
   その .c の中で static にしておくこと。 */
#ifndef WT_H
#define WT_H

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <event.h>
#include <evhttp.h>

/* ---- 調整できる値 ---- */
#define HOST "0.0.0.0"   // 既定。PT_HOST で上書きできる
/* 既定。PT_PORT で上書きできる。nginx の裏に置くときは
   22888 を nginx に譲り、アプリは 22889 で待つ（nginx/postty.conf）——
   どちらの置き方でもブラウザで開くのは 22888 になる */
#define PORT 22888
#define TOKEN_LEN 32   // 発行するトークンの hex 桁数
#define TOKEN_MAX 128  // PT_TOKEN で渡せる最大長
#define MAX_TOKENS 32  // ログインで発行したトークンの保持数
#define EXPIRE 604800  // ログインの期限の既定。最後に使ってからの秒数（7 日）。PT_EXPIRE で変えられる
#define AUTHSEC 30     // パスワードの照合を待つ上限（秒）

#define MAXS    8       // 1 ワーカーあたりの同時シェル数
#define MAXW    16      // ワーカー数の上限
#define BUFSZ   524288  // セッションごとの出力バッファ（512KB × MAXS = 4MB）。OUTMAX の 2 倍（下）
/* 読み手が追いつくまでシェルの出力を止めておく秒数の上限。過ぎたら読み手は
   居ないとみなし、溢れるに任せて流す（タブを閉じてもコマンドは進む） */
#define HOLDSEC 10
/* 1 回の cmd=r で返す上限（web/js/transport.js の OUTMAX と合わせる）。端末のゲームの絵は 1 枚 200KB ほど
   あり、64KB では 1 枚に 3〜4 往復かかって、Wi-Fi の遅れのぶんだけコマが飛んだ */
#define OUTMAX  262144
/* ブラウザは、OUTMAX までを受け取っている途中で次を頼む（transport.js の readLoop）。そのとき返すものが
   必ず残っているように、窓は 2 倍要る。同じ大きさだと、窓が埋まって PTY を止めたまま両方が待ち合う */
_Static_assert(BUFSZ >= 2 * OUTMAX, "BUFSZ");
/* cmd=w の本文の上限。超えたら 413 で断る（transport.js は WCHUNK でこれより小さく切って送る）*/
#define RDMAX   65536
/* 返事を保留する秒数。長いほど放置中の通信が減るが、前段のプロキシが
   「上流が黙っている」と見なす時間より短くないと切られる。既定値は
   nginx の proxy_read_timeout が 60 秒、Apache の ProxyTimeout も 60 秒、
   Debian が配る haproxy.cfg の timeout server が 50 秒。45 ならどれにも
   設定なしで収まり、いちばん厳しい 50 秒に対しても 5 秒の余裕が残る。
   60 秒まで伸ばしても減るのは 1 時間あたり 10KB 程度で、割に合わない。
   伸ばすときは SPEC 12 章の nginx 設定例も一緒に見直すこと */
#define POLLSEC 45
#define ULCHUNK 1048576            // アップロード 1 回分の上限（web/js/upload.js の CHUNK と合わせる）
#define BODYMAX (ULCHUNK + 65536)  // 本文の上限。ヘッダぶんの余裕を足す
#define LSMAX   4000               // 1 回の cmd=ls で返すエントリ数の上限
#define ZIP_LEVEL 6                // zip の縮め方（1 速い〜9 小さい。0 は縮めない）

/* libevent は Content-Type が無いと text/html; charset=ISO-8859-1（46B）を足す。
   charset はページ先頭の BOM が担保しているので要らない。type だけ自分で置く。
   空にしてはいけない —— ブラウザが HTML と判定せず、ページが真っ白になる */
#define CTYPE "text/html"

/* ---- 起動時に決まるもの。実体は route.c ---- */
extern struct event_base *base;
extern char g_token[TOKEN_MAX];   /* PT_TOKEN（auth.c が見る） */
extern int  g_expire;             /* ログインの期限（auth.c が見る） */
extern char g_files[64];          /* ファイラーを開くコマンド名（term.c が植える） */

/* ---- route.c : 振り分けと待ち受け ---- */
int  srv_bind(const char *host, int port);      /* 0 なら成功 */
void srv_free(void);

/* ---- main.c : 起動 ---- */
int  worker_port(const char *sid);   /* sid を受け持つポート。移らなくてよければ 0 */
void wt_log(const char *fmt, ...) __attribute__((format(printf, 1, 2)));   /* 1 行の記録（改行は要らない）*/

/* ---- shell.c : シェルを起こす。返す fd に書けば打鍵、読めば出力、終われば EOF か EIO ---- */
int  shell_open(pid_t *pid);         /* 待たない（O_NONBLOCK）fd。失敗は -1 */
void shell_close(int pty, pid_t pid);
void shell_resize(int pty, pid_t pid, int rows, int cols);
int  shell_pump(void);               /* Monocs だけ: コンソールとの間を運ぶ。何か運んだら 1 */

/* ---- password.c : 照合を始め、結果の 1 バイト（1 なら合った）を読める fd を返す。失敗は -1 ---- */
int  check_password(const char *user, const char *pw);

/* ---- stream.c : 少しずつ作って流す。ヘッダは先に足しておく。fill は out に続き（1 かたまり
   ほど）を足して、まだあるか・終わりか・だめになったかを返す。end は最後に必ず 1 回呼ばれる ---- */
enum { STREAM_FAIL = -1, STREAM_DONE, STREAM_MORE };
void stream_start(struct evhttp_request *req, int (*fill)(void *arg, struct evbuffer *out),
                  void (*end)(void *arg), void *arg);

/* ---- util.c : 応答とパスの小物 ---- */
void        add_hdrs(struct evhttp_request *req, const char *ctype);
void        reply_status(struct evhttp_request *req, int code, const char *reason);
void        send_text(struct evhttp_request *req, const char *d, size_t n);
ssize_t     take_body(struct evhttp_request *req, char *out, size_t max);
void        on_close(struct evhttp_request *req,
                     void (*fn)(struct evhttp_connection *, void *), void *arg);
void        drop_req(struct evhttp_request *req);
const char *home_dir(void);
void        parent_dir(const char *path, char *out, size_t n);
const char *base_name(const char *path);
size_t      utf8_len(const unsigned char *s);

/* ---- auth.c : ログインとトークン ---- */
int  auth_ok(struct evhttp_request *req, struct evkeyvalq *keys);
void handle_login(struct evhttp_request *req, struct evkeyvalq *keys);

/* ---- term.c : セッション ---- */
struct sess;                      /* 中身は term.c だけが知っていればよい */
struct sess *sess_get(const char *sid);
int  sess_done(const struct sess *s);
void sess_end_all(void);
void handle_write(struct evhttp_request *req, struct sess *s, struct evkeyvalq *keys);
void handle_resize(struct evhttp_request *req, struct sess *s, struct evkeyvalq *keys);
void handle_read(struct evhttp_request *req, struct sess *s, struct evkeyvalq *keys);

/* ---- files.c / transfer.c / zip.c : ファイラー ---- */
void handle_ls(struct evhttp_request *req, struct evkeyvalq *keys);
void handle_dl(struct evhttp_request *req, struct evkeyvalq *keys);
void handle_ul(struct evhttp_request *req, struct evkeyvalq *keys);
void handle_md(struct evhttp_request *req, struct evkeyvalq *keys);
void handle_dz(struct evhttp_request *req, struct evkeyvalq *keys);
void download_headers(struct evhttp_request *req, const char *name, const char *ctype);

#endif
