/* 認証。入り口は 2 つ（ログインと PT_TOKEN）で、通行証は 1 つ。
   どちらもトークンに引き換わり、以後は X-Token か ?t= で送られてくる。 */
#include "wt.h"
#include <time.h>

/* ログインで発行したもの。最後に使ってから g_expire 秒で切れる */
static struct token { char s[TOKEN_LEN + 1]; long long used; } g_tokens[MAX_TOKENS];

/* ミリ秒。時計合わせで飛ばない（Monocs は起動のあと、推定の時刻から本当の時刻へ飛ぶ） */
static long long now_ms(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000LL + t.tv_nsec / 1000000;
}

static int token_live(const struct token *t, long long now) {
    return t->s[0] && now - t->used < g_expire * 1000LL;
}

/* トークンの比較。必ず最後まで回して、長さ以外を漏らさない */
static int ct_eq(const char *a, const char *b) {
    size_t n = strlen(b);
    if(strlen(a) != n) return 0;
    unsigned char d = 0;
    for(size_t i = 0; i < n; i++) d |= (unsigned char)(a[i] ^ b[i]);
    return d == 0;
}

/* 新しいトークンを 1 つ発行して覚える。返すのはその中の文字列。置き場は、空きか切れたもの、
   無ければ**いちばん長く使われていないもの**。発行の古い順に潰すと、開きっぱなしで
   使っている最中のタブが、ほかのタブのログインで追い出される */
static const char *issue_token(void) {
    long long now = now_ms();
    struct token *t = &g_tokens[0];
    for(int i = 0; i < MAX_TOKENS; i++) {
        if(!token_live(&g_tokens[i], now)) { t = &g_tokens[i]; break; }
        if(g_tokens[i].used < t->used) t = &g_tokens[i];
    }
    unsigned char r[TOKEN_LEN/2];
    evutil_secure_rng_get_bytes(r, sizeof r);
    for(size_t i = 0; i < sizeof r; i++) snprintf(t->s + 2*i, 3, "%02x", r[i]);
    t->used = now;
    return t->s;
}

/* X-Token（ヘッダ）か ?t=（クエリ）。ダウンロードは素の <a> で来るので
   クエリの口が要る。通ったら、そこから期限を数え直す（見えているタブは cmd=r を
   出し続けるので切れない。切れるのは裏に回したままのタブと、閉じたタブのぶん） */
int auth_ok(struct evhttp_request *req, struct evkeyvalq *keys) {
    const char *t = evhttp_find_header(req->input_headers, "X-Token");
    if(t == NULL) t = evhttp_find_header(keys, "t");
    if(t == NULL) return 0;
    if(g_token[0] && ct_eq(t, g_token)) return 1;
    long long now = now_ms();
    for(int i = 0; i < MAX_TOKENS; i++)
        if(token_live(&g_tokens[i], now) && ct_eq(t, g_tokens[i].s)) {
            g_tokens[i].used = now;
            return 1;
        }
    return 0;
}

/* ログインの照合は時間がかかりうるので、結果の 1 バイトが読めるようになる fd を
   受け取ってイベントループに載せる（check_password。password.c） */
struct login { struct evhttp_request *req; struct event *ev; int fd; char user[64]; };

static int g_fails; static long long g_fail_t;

static void login_free(struct login *l) {
    event_free(l->ev); close(l->fd); free(l);
}

static void login_done(evutil_socket_t fd, short what, void *arg) {
    struct login *l = arg;
    char ok = 0;
    if(what & EV_READ) read(fd, &ok, 1);        /* タイムアウトなら 0 のまま */
    /* 返す前に closecb を外す。外し忘れると、このあと接続が閉じたときに
       login_closed が解放済みの l を触る */
    on_close(l->req, NULL, NULL);
    if(ok) {
        const char *tok = issue_token();
        wt_log("[auth] ログイン成功: %s", l->user);
        send_text(l->req, tok, strlen(tok));
    } else {
        g_fails++;
        reply_status(l->req, 401, "Unauthorized");
    }
    login_free(l);
}

static void login_closed(struct evhttp_connection *c, void *arg) {
    (void)c;                                    /* 相手が切った */
    struct login *l = arg;
    drop_req(l->req);
    login_free(l);
}

/* 認証を始める。返事はここではせず、照合の結果を待って login_done が返す。
   始められなければ 0 を返し、呼び手が 401 を返す */
static int login_start(struct evhttp_request *req, const char *user, const char *pw) {
    if(user == NULL || user[0] == 0) return 0;
    struct login *l = calloc(1, sizeof *l);
    if(l == NULL) return 0;
    int fd = check_password(user, pw);
    if(fd < 0) { free(l); return 0; }

    evutil_make_socket_nonblocking(fd);
    l->req = req; l->fd = fd;
    snprintf(l->user, sizeof l->user, "%s", user);
    l->ev = event_new(base, fd, EV_READ, login_done, l);
    struct timeval tv = { AUTHSEC, 0 };          /* 照合が固まっても放置しない */
    event_add(l->ev, &tv);
    on_close(req, login_closed, l);
    return 1;
}

void handle_login(struct evhttp_request *req, struct evkeyvalq *keys) {
    long long now = now_ms();
    if(now - g_fail_t > 60000) { g_fails = 0; g_fail_t = now; }
    if(g_fails >= 5) {                       /* 総当たり対策。待たせずに断る */
        reply_status(req, 429, "Too Many Requests");
        return;
    }
    char pw[256];
    if(take_body(req, pw, sizeof pw) < 0) { reply_status(req, 413, "Payload Too Large"); return; }
    if(!login_start(req, evhttp_find_header(keys, "u"), pw)) {
        g_fails++;                           /* 名前が空。照合はしない */
        reply_status(req, 401, "Unauthorized");
    }
    /* 成功時はここで返事をしない。照合の結果を待って login_done が返す */
}
