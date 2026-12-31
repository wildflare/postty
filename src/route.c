// postty : POST だけで動く Web ターミナル。WebSocket は使わない。
// ビルドは make（ソースの分け方は wt.h の冒頭）
//
//   cmd=cfg   : 担当ワーカーのポート・ホスト名・ファイラーのコマンド名
//               （認証不要）
//   cmd=login : パスワードを照合し、トークンを発行（認証不要）
//   cmd=r     : PTY の出力を取りに来る。無ければ返事をせず最大 POLLSEC 秒保留する
//   cmd=w     : 打鍵を PTY へ流す。n= は送り直しを見分ける番号
//   cmd=z     : 端末サイズの変更。答えはシェルの番号
//   cmd=ls    : ディレクトリの一覧（JSON）
//   cmd=dl    : ファイルを送る（evbuffer_add_file で流す）
//   cmd=dz    : フォルダを zip にして流す
//   cmd=ul    : ファイルを受け取る（ブラウザが分割して送ってくる）
//   cmd=md    : フォルダを作る（フォルダごと上げるときだけ使う）
//   cmd=ping  : 疎通確認
//
// 「返事を保留する」だけがプッシュの仕掛けで、あとは普通の POST。
// PTY の fd はイベントループに直接載せるので、読み取り用のスレッドは要らない。
// 詳しい設計と根拠は SPEC.md を見ること。

#include "wt.h"
#include <netinet/in.h>
#include <netinet/tcp.h>

/* スクリプト用の固定トークン（PT_TOKEN）。空なら使わない（auth.c の auth_ok）*/
char g_token[TOKEN_MAX];

int g_expire = EXPIRE;

/* ファイラーを開くコマンド名。シェルに関数として植える（PT_FILES で変えられる）。
   先頭のカンマは衝突避け —— 標準のコマンドでカンマから始まるものは無く、
   「,」+Tab で即座に補完される。個人用コマンドの命名としては知られた流儀 */
char g_files[64] = ",files";

struct event_base *base;

/* web/ から生成した HTML_MSG（Makefile）。先頭に UTF-8 BOM が付いている。
   おかげで Content-Type に charset を書かなくて済み、libevent の既定
   （text/html; charset=ISO-8859-1、46B）ではなく CTYPE の text/html を
   出せる。BOM を外すなら charset を書き足すこと */
#include "page.h"

/* ポート・ホスト名・ファイラーのコマンド名。空白区切りの 3 つ。
   ホスト名にもコマンド名にも空白は入らないので、split(' ') で足りる。
   - ポート: ワーカーが 1 つなら "-"（移らなくてよい）。数を返すとページは自分の
     ポートと比べて違えば移るので、nginx の裏（ブラウザから見えるのは 22888、
     アプリは 22889）に置いた途端、繋がらない :22889 へ飛ばしてしまう */
static void handle_cfg(struct evhttp_request *req, const char *sid) {
    char host[64] = "", out[192];
    gethostname(host, sizeof host - 1);
    char port[16] = "-";
    int own = worker_port(sid);                                 /* sid は NULL でもよい */
    if(own) snprintf(port, sizeof port, "%d", own);
    int n = snprintf(out, sizeof out, "%s %s %s", port, host, g_files);
    send_text(req, out, (size_t)n);
}

/* 振り分けだけ。認証を通す順序がここで一目で分かるようにしてある。
   実体は各 .c の handle_* にある（wt.h）。1 つの巨大な if/else に戻さないこと */
static void cb(struct evhttp_request *req, void *arg) {
    (void)arg;
    struct evkeyvalq keys;
    evhttp_parse_query(req->uri, &keys);
    const char *cmd = evhttp_find_header(&keys, "cmd");
    const char *sid = evhttp_find_header(&keys, "sid");

    if(cmd == NULL)                    /* ページ自体に秘密は無いので誰でも取れる */
        send_text(req, HTML_MSG, strlen(HTML_MSG));
    else if(strcmp(cmd, "cfg")   == 0) handle_cfg(req, sid);
    else if(strcmp(cmd, "login") == 0) handle_login(req, &keys);
    else if(!auth_ok(req, &keys))      reply_status(req, 401, "Unauthorized");
    else if(strcmp(cmd, "ping")  == 0) send_text(req, "pong", 4);
    /* ファイラーはセッションに紐付かない。sid が要らないのでここで捌く */
    else if(strcmp(cmd, "ls")    == 0) handle_ls(req, &keys);
    else if(strcmp(cmd, "dl")    == 0) handle_dl(req, &keys);
    else if(strcmp(cmd, "dz")    == 0) handle_dz(req, &keys);
    else if(strcmp(cmd, "ul")    == 0) handle_ul(req, &keys);
    else if(strcmp(cmd, "md")    == 0) handle_md(req, &keys);
    /* ここから先はセッションが要る。知っている cmd だと分かってから sess_get を
       呼ぶこと —— 先に呼ぶと、打ち間違いや悪戯の 1 リクエストでシェルが 1 つ
       起き、ついでに使用中のセッションを追い出してしまう */
    else if(strcmp(cmd, "w") == 0 || strcmp(cmd, "z") == 0 || strcmp(cmd, "r") == 0) {
        struct sess *s = sess_get(sid);
        if(s == NULL)                  reply_status(req, 400, "Bad sid");
        else if(sess_done(s))          reply_status(req, 410, "Gone");
        else if(strcmp(cmd, "w") == 0) handle_write(req, s, &keys);
        else if(strcmp(cmd, "z") == 0) handle_resize(req, s, &keys);
        else                           handle_read(req, s, &keys);
    }
    else reply_status(req, 404, "Not Found");
    evhttp_clear_headers(&keys);
}

static struct evhttp *evh;

/* 畳む。プロセスごと終わる Linux では要らないが、Monocs のサービスは自分で返さないと残る */
void srv_free(void) {
    sess_end_all();
    evhttp_free(evh);
    event_base_free(base);
}

/* 待ち受けまで。0 なら成功（失敗なら畳んである）。案内より先に呼ぶ —— 順序が逆だと
   「listening on ...」を出したあとに bind の失敗を出すことになり、読む側に嘘をつく */
int srv_bind(const char *host, int port) {
    base = event_base_new();
    evh = evhttp_new(base);
    struct evhttp_bound_socket *b = evhttp_bind_socket_with_handle(evh, host, port);
    if(b == NULL) { srv_free(); return -1; }
    /* 返事の終わりの切れ端を、すぐ送る。付けないと、切れ端は前のぶんの受け取りの知らせを待ち（Nagle）、
       相手はその知らせを約 40ms 遅らせるので、大きな出力が 1 往復ごとに 44ms 止まる（1.5MB/s で頭打ち）。
       Linux では、受け付けた接続が待ち受けの設定を受け継ぐ。Monocs の TCP はもともと待たない */
    int on = 1;
    setsockopt(evhttp_bound_socket_get_fd(b), IPPROTO_TCP, TCP_NODELAY, &on, sizeof on);
    /* 既定は無制限。libevent は本文を全部メモリに載せてからコールバックを呼ぶので、
       ここが実質のメモリ上限になる。cmd=w は take_body 側が RDMAX で弾く */
    evhttp_set_max_body_size(evh, BODYMAX);
    evhttp_set_gencb(evh, cb, NULL);
    return 0;
}
