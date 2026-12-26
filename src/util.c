/* 小物。複数のファイルから使うものだけ置く。 */
#include "wt.h"
#include <pwd.h>

/* HOME。systemd から起動されると空のことがあるので passwd から引き直す */
const char *home_dir(void) {
    const char *h = getenv("HOME");
    if(h && h[0]) return h;
    struct passwd *pw = getpwuid(getuid());
    return pw && pw->pw_dir ? pw->pw_dir : "/";
}

/* path の親。"/" の親は "/"（上へ辿り続けても破綻しない）。
   path は realpath 済み＝絶対パスであることを前提にしている */
void parent_dir(const char *path, char *out, size_t n) {
    snprintf(out, n, "%s", path);
    char *slash = strrchr(out, '/');
    if(slash == NULL) return;
    if(slash == out) out[1] = 0;      /* "/foo" → "/" */
    else             *slash = 0;
}

/* path の末尾の要素。"/" なら空文字 */
const char *base_name(const char *path) {
    const char *slash = strrchr(path, '/');
    return slash ? slash + 1 : path;
}

/* 本文のある応答に共通のヘッダ。Content-Type は libevent の既定（46B）を避けるため、
   Cache-Control は中間キャッシュ避けのために付ける */
void add_hdrs(struct evhttp_request *req, const char *ctype) {
    evhttp_add_header(req->output_headers, "Content-Type", ctype);
    evhttp_add_header(req->output_headers, "Cache-Control", "no-store");
}

/* 本文の無い応答。コードと理由だけ返す。
   no-store は付けない —— 本文が無いので取っておかれても実害が無く、
   これを返す cmd=w は打鍵のたびに飛ぶ（25B が積み上がる） */
void reply_status(struct evhttp_request *req, int code, const char *reason) {
    evhttp_add_header(req->output_headers, "Content-Type", CTYPE);
    evhttp_send_reply(req, code, reason, NULL);
}

/* 相手が切ったときに fn を呼ばせる。fn が NULL なら外す。返事を保留する
   request はみなこれを通す（term.c の cmd=r と cmd=w、auth.c のログイン、
   zip.c の dz）。**保留していた request に返事をする前には必ず外すこと** ——
   外し忘れると、あとで接続が閉じたときに fn が解放済みのものを触って落ちる。

   受信も開け直す。libevent は本文を読み終えると受信を止めるので、そのままでは、本文のある
   request（cmd=w・ログイン）で相手が切っても気づかない */
void on_close(struct evhttp_request *req,
              void (*fn)(struct evhttp_connection *, void *), void *arg) {
    struct evhttp_connection *c = evhttp_request_get_connection(req);
    if(c == NULL) return;
    evhttp_connection_set_closecb(c, fn, arg);
    if(fn) bufferevent_enable(evhttp_connection_get_bufferevent(c), EV_READ);
}

/* on_close に渡した fn の中で、返事をしないまま終わる request を手放す。
   libevent は切れ方によって 2 通りの渡し方をする（2.1.12 で確認）:
     - まだ接続に繋がっている → 接続ごと libevent が解放する。触らない
     - 接続から外してある     → 解放は利用者の仕事。放っておくと 1 つずつ漏れる */
void drop_req(struct evhttp_request *req) {
    if(evhttp_request_get_connection(req) == NULL) evhttp_request_free(req);
}

/* 本文を読む。収まらなければ -1 を返す。黙って切り詰めない —
   切り詰めると大きな貼り付けが欠けたことに誰も気づけない */
ssize_t take_body(struct evhttp_request *req, char *out, size_t max) {
    struct evbuffer *in = evhttp_request_get_input_buffer(req);
    size_t n = evbuffer_get_length(in);
    if(n >= max) return -1;
    evbuffer_remove(in, out, n);
    out[n] = 0;
    return (ssize_t)n;
}

/* 通す先はページ本体・cfg・ping・ログインのトークンの 4 つで、どれも
   取っておかれると困る。ページを直してサーバーを入れ替えても、ブラウザが
   古いものを掴んだままだと「直したのに直らない」になる（実際に踏んだ）。
   トークンはそもそも保存させてはいけない */
void send_text(struct evhttp_request *req, const char *d, size_t n) {
    add_hdrs(req, CTYPE);
    struct evbuffer *b = evbuffer_new();
    evbuffer_add(b, d, n);
    evhttp_send_reply(req, HTTP_OK, "", b);
    evbuffer_free(b);
}

/* s[0] から始まる UTF-8 列の長さ。壊れていれば 0。
   ここを緩めると、壊れたバイト列がそのまま一覧に載り、本文全体が UTF-8 として壊れる */
size_t utf8_len(const unsigned char *s) {
    /* その長さで書いてよい最小の符号位置。下回るものは冗長な符号化 */
    static const unsigned least[] = { 0, 0, 0x80, 0x800, 0x10000 };
    size_t n;
    unsigned cp;
    if(s[0] < 0x80)                { return 1; }
    else if((s[0] & 0xE0) == 0xC0) { n = 2; cp = s[0] & 0x1F; }
    else if((s[0] & 0xF0) == 0xE0) { n = 3; cp = s[0] & 0x0F; }
    else if((s[0] & 0xF8) == 0xF0) { n = 4; cp = s[0] & 0x07; }
    else return 0;
    for(size_t i = 1; i < n; i++) {
        if((s[i] & 0xC0) != 0x80) return 0;         /* 終端の NUL もここで止まる */
        cp = cp << 6 | (s[i] & 0x3F);
    }
    int surrogate = cp >= 0xD800 && cp <= 0xDFFF;
    return cp < least[n] || cp > 0x10FFFF || surrogate ? 0 : n;
}
