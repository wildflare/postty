/* セッションと PTY。1 リクエストは 1 セッションしか触らず、セッション間で
   状態を共有しない —— だから PT_WORKERS で分割してもロックが要らない。
   この性質を壊すとマルチワーカーが壊れる。 */
#include "wt.h"
#include <errno.h>
#include <time.h>
#include <zlib.h>

/* ===== セッション =====
   ブラウザごとの出力バッファ。ID はクライアントが作って毎回送ってくるので、
   発行用のエンドポイントは要らない。 */
struct sess {
    char sid[17];
    char buf[BUFSZ];                    // 直近 BUFSZ バイトの窓
    unsigned long long total;           // 出した総バイト数（単調増加）
    struct evhttp_request *pend;        // 返事を保留中の cmd=r
    unsigned long long since;           // その保留が欲しがっている位置
    struct event *tm;                   // 保留の打ち切り用
    unsigned long long ack;             // 読み手が受け取り終えた位置
    int   live;                         // 読み手が居る（HOLDSEC 以内に聞きに来ている）
    struct event *hold;                 // 出力を止めている間だけ動くタイマー
    unsigned long long seq;             // 最後に使われた順番（0 = 未使用）
    int   pty;                          // PTY マスタ側の fd（-1 = シェル無し）
    pid_t pid;                          // シェルのプロセス ID
    char  id[9];                        // シェルの番号。作り直すたびに変わる（cmd=z が返す）
    struct event *ev;                   // PTY 読み取りイベント
    int   zip;                          // 回線が遅いので、大きな返事は縮めて送る
    int   done;                         // シェルが終わった。もう何もできない
    /* 上り。PTY が受け取り切れなかったぶんと、その返事を待たせている cmd=w。
       下りの pend / since と同じ形にしてある */
    struct evhttp_request *wreq;        // 返事を保留中の cmd=w
    char   wq[RDMAX];                   // まだ PTY へ入っていないぶん
    size_t wqoff, wqlen;                // その未書き込み区間（全部入ったら 0, 0）
    char   wpage[17];                   // 最後に受け取った cmd=w の n=。どのページの…
    unsigned long long wnum;            // …何番目か（番号なしなら wpage が空）
    struct event *wev;                  // PTY が書けるようになったら続きを流す
};

static struct sess ss[MAXS];

static unsigned long long tick;         // seq を振るための通し番号

/* シェルが終わったか。struct sess の中身は term.c の外へ見せない */
int sess_done(const struct sess *s) { return s->done; }

// 書き込み位置は total から決まるので、読み書きの目印は total ひとつで足りる
static void wbuf(struct sess *s, const char *d, size_t n) {
    while(n) {
        size_t at = s->total % BUFSZ, k = n < BUFSZ - at ? n : BUFSZ - at;
        memcpy(s->buf + at, d, k);
        s->total += k; d += k; n -= k;
    }
}

// since から読めるだけ読む。溢れて消えた分は諦めて最古から返す
static size_t rbuf(struct sess *s, unsigned long long since,
                   char *out, size_t max, unsigned long long *next) {
    unsigned long long oldest = s->total > BUFSZ ? s->total - BUFSZ : 0;
    if(since < oldest) since = oldest;
    if(since > s->total) since = s->total;
    size_t n = s->total - since < max ? (size_t)(s->total - since) : max;
    size_t at = since % BUFSZ, k = n < BUFSZ - at ? n : BUFSZ - at;
    memcpy(out, s->buf + at, k);
    memcpy(out + k, s->buf, n - k);
    *next = since + n;
    return n;
}

/* ===== 出力の返事 =====
   小さいもの（打鍵のエコーなど）は、そのまま 1 回で返す。BIG を超えるもの（端末のゲームの絵など）は
   送るのにかかった時間を測り、回線が遅ければ、次から gzip で縮めて返す。Sixel は 6 割ほどになる。
   速い回線で縮めると、縮める計算のほうが遅い（Monocs で 12MB/s ほど）ので、測って決める */
#define BIG   32768
#define SLOW  6e6                   /* これより遅ければ縮める（バイト/秒）*/
#define FAST  12e6                  /* 縮めていて、これより速ければやめる */
#define INSOCK 65536                /* 測るときに除くぶん。送信バッファに入っただけで、まだ届いていない */

struct reply {
    int *zip;                       /* そのセッションで縮めるか（結果をここへ書く）*/
    size_t n, at, out;              /* 全部・渡したところまで・送った量 */
    double start, cpu;              /* 始めた時刻と、縮めるのに使った時間 */
    int gz;
    z_stream z;
    char d[];
};

static double now_sec(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (double)t.tv_sec + (double)t.tv_nsec / 1e9;
}

/* 縮めるなら 16KB ずつ（Monocs では、同じコアの ssh などを待たせない）。縮めないなら全部を 1 回で */
static int reply_fill(void *arg, struct evbuffer *out) {
    struct reply *r = arg;
    if(r->at == r->n) return STREAM_DONE;
    if(!r->gz) {
        evbuffer_add(out, r->d, r->n);
        r->at = r->out = r->n;
        return STREAM_MORE;
    }
    double t = now_sec();
    size_t k = r->n - r->at < 16384 ? r->n - r->at : 16384;
    unsigned char b[20480];         /* 縮まらないものは、少しだけ増える */
    r->z.next_in = (unsigned char *)r->d + r->at;
    r->z.avail_in = (unsigned)k;
    r->at += k;
    do {
        r->z.next_out = b;
        r->z.avail_out = sizeof b;
        deflate(&r->z, r->at == r->n ? Z_FINISH : Z_SYNC_FLUSH);
        evbuffer_add(out, b, sizeof b - r->z.avail_out);
        r->out += sizeof b - r->z.avail_out;
    } while(r->z.avail_out == 0);
    r->cpu += now_sec() - t;
    return STREAM_MORE;
}

static void reply_end(void *arg) {
    struct reply *r = arg;
    double wait = now_sec() - r->start - r->cpu;
    if(r->at == r->n && r->out > INSOCK + BIG) {
        double speed = (double)(r->out - INSOCK) / (wait > 1e-6 ? wait : 1e-6);
        if(speed < SLOW) *r->zip = 1;
        if(speed > FAST) *r->zip = 0;
    }
    if(r->gz) deflateEnd(&r->z);
    free(r);
}

static void send_data(struct sess *s, struct evhttp_request *req, const char *d, size_t n,
                      unsigned long long next) {
    char off[24];
    snprintf(off, sizeof off, "%llu", next);
    evhttp_add_header(req->output_headers, "X-Offset", off);
    if(next < s->total) {               /* 上限で切れた。いまの終わりを知らせる（出し直しがどこまでかを見分ける）*/
        snprintf(off, sizeof off, "%llu", s->total);
        evhttp_add_header(req->output_headers, "X-End", off);
    }
    add_hdrs(req, CTYPE);
    struct reply *r = n > BIG ? malloc(sizeof *r + n) : NULL;
    if(r) {
        memset(r, 0, sizeof *r);
        r->zip = &s->zip;
        r->n = n;
        r->start = now_sec();
        memcpy(r->d, d, n);
        const char *ae = evhttp_find_header(req->input_headers, "Accept-Encoding");
        r->gz = s->zip && ae && strstr(ae, "gzip")
                && deflateInit2(&r->z, 1, Z_DEFLATED, 15 + 16, 8, Z_HUFFMAN_ONLY) == Z_OK;
        if(r->gz) evhttp_add_header(req->output_headers, "Content-Encoding", "gzip");
        stream_start(req, reply_fill, reply_end, r);
        return;
    }
    struct evbuffer *buf = evbuffer_new();
    if(n) evbuffer_add(buf, d, n);
    evhttp_send_reply(req, HTTP_OK, "", buf);
    evbuffer_free(buf);
}

/* 保留していた req に返事をするときは、必ず take_pend / take_wreq で取り出す。
   どちらも closecb を外してから渡す（util.c の on_close） */

/* 下りの保留（cmd=r）を手放す。打ち切り用のタイマーもここで止める */
static struct evhttp_request *take_pend(struct sess *s) {
    struct evhttp_request *req = s->pend;
    if(req == NULL) return NULL;
    s->pend = NULL;
    evtimer_del(s->tm);
    on_close(req, NULL, NULL);
    return req;
}

static void reply_pend(struct sess *s, const char *d, size_t n,
                       unsigned long long next) {
    struct evhttp_request *req = take_pend(s);
    if(req) send_data(s, req, d, n, next);
}

// 新しい出力が出たら、待っている cmd=r に即座に返す
static void flush_pend(struct sess *s) {
    if(s->pend == NULL) return;          /* 誰も待っていなければ読み出さない */
    char out[OUTMAX];
    unsigned long long next;
    size_t n = rbuf(s, s->since, out, sizeof out, &next);
    if(n) reply_pend(s, out, n, next);
}

static void tm_cb(evutil_socket_t fd, short w, void *arg) {
    (void)fd; (void)w;
    struct sess *s = arg;
    reply_pend(s, NULL, 0, s->since);   // 空応答 → クライアントは同じ since で再要求
}

/* 相手が切った */
static void rclose_cb(struct evhttp_connection *c, void *arg) {
    (void)c;
    struct sess *s = arg;
    drop_req(s->pend);
    s->pend = NULL;
    evtimer_del(s->tm);
}

/* 上りの保留（cmd=w）を手放す。こちらにタイマーは無い */
static struct evhttp_request *take_wreq(struct sess *s) {
    struct evhttp_request *req = s->wreq;
    if(req == NULL) return NULL;
    s->wreq = NULL;
    on_close(req, NULL, NULL);
    return req;
}

/* PTY へ書けるだけ書く。全部入ったら待たせていた cmd=w に 200 を返す。
   呼ばれるのは生きているセッションだけ（cb が sess_done で弾き、shell_stop が
   wev を外す）なので、s->pty は必ず開いている。

   **書き切れなかったぶんを捨ててはいけない。** PTY マスタは非ブロッキングなので、
   tty の入力バッファ（4096B）が埋まると write は EAGAIN を返す。以前はそこで
   break して残りを黙って捨てており、大きな貼り付けが 4096 バイト単位で欠けた
   （96000B 貼って 91904B しか着かない）。捨てる代わりに返事を保留すると、
   ブラウザは次のかたまりを送らずに待つ ＝ 背圧が掛かる。 */
static void wq_flush(struct sess *s) {
    while(s->wqoff < s->wqlen) {
        ssize_t k = write(s->pty, s->wq + s->wqoff, s->wqlen - s->wqoff);
        if(k > 0) { s->wqoff += (size_t)k; continue; }
        /* EAGAIN なら書けるようになってから続ける。それ以外の失敗（PTY が
           消えたなど）で再登録すると、書けないまま EV_WRITE が延々と起きて
           空回りする。読み側の pty_cb が同じ fd で気づいて 410 を返すので、
           ここは何もせず待つ */
        if(errno == EAGAIN || errno == EINTR) event_add(s->wev, NULL);
        return;
    }
    s->wqoff = s->wqlen = 0;
    struct evhttp_request *req = take_wreq(s);
    if(req) reply_status(req, HTTP_OK, "");
}

static void wev_cb(evutil_socket_t fd, short w, void *arg) {
    (void)fd; (void)w;
    wq_flush(arg);
}

/* 相手が切った。番号付きなら、受け取ったぶんは書き切る —— 返事を待ちきれなかっただけで、
   同じ番号で聞き直してくる。ここで残りを捨てると、送り直しの頭が二重に入る。
   番号が無ければ送り直しと見分けられないので、捨てる */
static void wclose_cb(struct evhttp_connection *c, void *arg) {
    (void)c;
    struct sess *s = arg;
    drop_req(s->wreq);
    s->wreq = NULL;
    if(s->wpage[0] == 0) s->wqoff = s->wqlen = 0;
}

/* 下りの背圧。読み手がまだ受け取っていない分で窓が埋まったら、PTY を読むのを
   やめる。シェル側の write が詰まって待つので、画像のように大きな出力も欠けない。
   読み手が窓の半分まで追いついたら再開する（caught_up）。HOLDSEC のあいだ
   誰も聞きに来なければ、読み手は居ないとみなして流す（hold_cb） */
static void hold_pty(struct sess *s) {
    struct timeval tv = { HOLDSEC, 0 };
    event_del(s->ev);
    evtimer_add(s->hold, &tv);           /* 動いていれば計り直しになる */
}

static void caught_up(struct sess *s, unsigned long long ack) {
    s->ack  = ack;
    s->live = 1;
    if(s->hold == NULL || !evtimer_pending(s->hold, NULL)) return;
    if(s->total - ack > BUFSZ / 2) { hold_pty(s); return; }
    evtimer_del(s->hold);
    event_add(s->ev, NULL);
}

static void hold_cb(evutil_socket_t fd, short w, void *arg) {
    (void)fd; (void)w;
    struct sess *s = arg;
    s->live = 0;
    event_add(s->ev, NULL);
}

/* シェルだけ畳む。出力バッファは残すので、最後の数行はブラウザに届く */
static void shell_stop(struct sess *s) {
    if(s->ev)  { event_free(s->ev); s->ev = NULL; }
    if(s->wev) { event_free(s->wev); s->wev = NULL; }
    if(s->hold) { event_free(s->hold); s->hold = NULL; }
    if(s->pty >= 0) { shell_close(s->pty, s->pid); s->pty = -1; s->pid = 0; }
    /* 書き残しを抱えたまま畳むと、待たせている cmd=w が永久に返らない */
    struct evhttp_request *req = take_wreq(s);
    if(req) reply_status(req, 410, "Gone");
    s->wqoff = s->wqlen = 0;
}

/* PTY からの出力。イベントループが読めるようになったら呼んでくれる */
static void pty_cb(evutil_socket_t fd, short w, void *arg) {
    (void)w;
    struct sess *s = arg;
    char buf[4096];
    ssize_t n = read(fd, buf, sizeof buf);
    if(n > 0) {
        wbuf(s, buf, (size_t)n);
        flush_pend(s);
        if(s->live && s->total - s->ack > BUFSZ - sizeof buf) hold_pty(s);
        return;
    }
    if(n < 0 && (errno == EAGAIN || errno == EINTR)) return;
    /* シェルが終わった。このセッションはもう使えない。打鍵で勝手に作り直すと
       exit の意味が通らないうえ、引き金にした入力が丸ごと捨てられる */
    shell_stop(s);
    s->done = 1;
    struct evhttp_request *req = take_pend(s);
    if(req) reply_status(req, 410, "Gone");
}

static int shell_start(struct sess *s) {
    s->pty = shell_open(&s->pid);
    if(s->pty < 0) return -1;
    s->ev = event_new(base, s->pty, EV_READ | EV_PERSIST, pty_cb, s);
    event_add(s->ev, NULL);
    /* 書き込み側は「書けるようになったとき」だけ要る。EV_PERSIST にすると
       書くものが無い間も呼ばれ続けるので、wq_flush が都度足す */
    s->wev = event_new(base, s->pty, EV_WRITE, wev_cb, s);
    s->hold = evtimer_new(base, hold_cb, s);
    wt_log("[shell] %s pid=%d", s->sid, s->pid);
    return 0;
}

/* ID からセッションを引く。無ければ作る。空きが無ければ一番古いものを潰すので、
   後始末の仕組みは別途要らない */
struct sess *sess_get(const char *sid) {
    if(sid == NULL || sid[0] == 0 || strlen(sid) > 16) return NULL;
    struct sess *old = &ss[0];
    for(int i = 0; i < MAXS; i++) {
        if(strcmp(ss[i].sid, sid) == 0) { ss[i].seq = ++tick; return &ss[i]; }
        if(ss[i].seq < old->seq) old = &ss[i];   // 一番古く使われたもの
    }
    /* 後始末が要るのは使用中のスロットを潰すときだけ。まだ一度も使っていない
       スロットに shell_stop を掛けてはいけない —— pty が 0 のままなので
       「シェル無し」の -1 と区別が付かず、標準入力を閉じてしまう */
    if(old->sid[0]) {
        /* 保留を先に手放す（tm の event_free より前に。reply_pend は take_pend
           経由で tm を触るので、逆にすると解放済みメモリを叩く）。
           返す位置は 0。このスロットは別の sid に作り直され、追い出された
           側が次に来たときも total=0 の新しいセッションから始まるので、
           「続きから」ではなく「最初から」が正しい */
        reply_pend(old, NULL, 0, 0);
        shell_stop(old);
        wt_log("[evict] %s", old->sid);
    }
    if(old->tm) event_free(old->tm);     /* 保留はもう無いので止まっている */
    memset(old, 0, sizeof *old);
    old->pty = -1;
    unsigned id;
    evutil_secure_rng_get_bytes(&id, sizeof id);
    snprintf(old->id, sizeof old->id, "%08x", id);
    snprintf(old->sid, sizeof old->sid, "%s", sid);
    old->tm  = evtimer_new(base, tm_cb, old);
    old->seq = ++tick;
    /* 起こせなかったら done にする。放っておくと cmd=r が永久に保留され、
       ブラウザは黙ったまま待ち続ける */
    if(shell_start(old) != 0) old->done = 1;
    return old;
}

/* 全部畳む（srv_free が呼ぶ） */
void sess_end_all(void) {
    for(int i = 0; i < MAXS; i++) {
        struct sess *s = &ss[i];
        if(s->sid[0] == 0) continue;
        reply_pend(s, NULL, 0, 0);
        shell_stop(s);
        event_free(s->tm);
        memset(s, 0, sizeof *s);
    }
}

/* 打鍵を PTY へ。エコーは PTY が返してくる。

   上りは 1 本ずつ（SPEC 4 章）。前の cmd=w がまだ書き終わっていないうちに次が
   来たら断る —— 受け取ると順序が入れ替わるうえ、書き残しを上書きしてしまう。
   ブラウザ側は 200 を待ってから次を送るので、ここに来るのはスクリプトだけ。

   n=<ページ>.<通し番号> が付いていれば、送り直しを見分けて 1 回だけ書く。ブラウザは返事を
   貰うまで同じ番号・同じ中身で送り直すので、最後に受け取った番号だけ覚えれば足りる */
void handle_write(struct evhttp_request *req, struct sess *s, struct evkeyvalq *keys) {
    char page[17] = "";
    unsigned long long num = 0;
    const char *nv = evhttp_find_header(keys, "n");
    if(nv) {
        int end = 0;
        if(sscanf(nv, "%16[0-9a-z].%llu%n", page, &num, &end) != 2 || nv[end]) {
            reply_status(req, HTTP_BADREQUEST, "Bad n");
            return;
        }
    }
    int same = page[0] && strcmp(page, s->wpage) == 0;
    if(same && num <= s->wnum) {             /* もう受け取ってある。二度は書かない */
        if(num < s->wnum || s->wqlen == 0) { reply_status(req, HTTP_OK, ""); return; }
        struct evhttp_request *old = take_wreq(s);  /* まだ途中。待つのをこちらに替える */
        if(old) reply_status(old, 503, "Superseded");
        s->wreq = req;
        on_close(req, wclose_cb, s);
        return;
    }
    /* 前のぶんがまだ書き終わっていない。待っている人がもう居らず、来たのが別のページなら
       （読み込み直した）、前のページの残りは捨てて受け取る */
    if(s->wreq || (same && s->wqlen)) { reply_status(req, 503, "Write in progress"); return; }
    ssize_t n = take_body(req, s->wq, sizeof s->wq);
    if(n < 0) { reply_status(req, 413, "Payload Too Large"); return; }
    s->wqoff = 0; s->wqlen = (size_t)n;
    snprintf(s->wpage, sizeof s->wpage, "%s", page);
    s->wnum  = num;
    s->wreq  = req;                          /* 全部入れば wq_flush が 200 を返す */
    on_close(req, wclose_cb, s);
    wq_flush(s);
}

/* 答えはシェルの番号。ログインし直したブラウザが、預かっていた打鍵を送ってよいか（前と同じ
   シェルか）を決めるのに使う。sid は同じでも、サーバーの入れ替えや追い出しで中身は別になる */
void handle_resize(struct evhttp_request *req, struct sess *s,
                   struct evkeyvalq *keys) {
    const char *cv = evhttp_find_header(keys, "c");
    const char *rv = evhttp_find_header(keys, "r");
    long cols = cv ? strtol(cv, NULL, 10) : 0;
    long rows = rv ? strtol(rv, NULL, 10) : 0;
    if(s->pty >= 0 && cols > 0 && cols < 10000 && rows > 0 && rows < 10000)
        shell_resize(s->pty, s->pid, (int)rows, (int)cols);
    send_text(req, s->id, strlen(s->id));
}

void handle_read(struct evhttp_request *req, struct sess *s,
                 struct evkeyvalq *keys) {
    const char *sv = evhttp_find_header(keys, "since");
    unsigned long long since = sv ? strtoull(sv, NULL, 10) : 0;
    reply_pend(s, NULL, 0, s->since);   /* 二重の保留は古い方を空で返す */

    char out[OUTMAX];
    unsigned long long next;
    size_t n = rbuf(s, since, out, sizeof out, &next);
    if(next - n > since) {              /* 溢れて飛んだ。続きがどこからかを知らせる（ふだんは付けない）*/
        char from[24];
        snprintf(from, sizeof from, "%llu", next - n);
        evhttp_add_header(req->output_headers, "X-From", from);
    }
    /* since= は「そこまで受け取った」の知らせ。前のぶんを受け取っている途中で次を頼むときは、
       受け取り終えた位置を got= で別に知らせてくる */
    const char *gv = evhttp_find_header(keys, "got");
    unsigned long long got = gv ? strtoull(gv, NULL, 10) : next - n;
    caught_up(s, got < next - n ? got : next - n);
    if(n > 0) { send_data(s, req, out, n, next); return; }

    /* まだ何も出ていない。返事をせずに保留する ＝ これがプッシュの仕掛け。
       持つのは since ではなく rbuf が切り下げた next。サーバーを入れ替えたり
       セッションが追い出されたりすると、クライアントは前の位置（大きな since）
       のまま聞きにくる。生の値で保留すると flush_pend がいつまでも n=0 になり、
       新しいシェルの MOTD もプロンプトも届かない ＝ 画面が真っ白のまま固まる */
    on_close(req, rclose_cb, s);
    s->pend  = req;
    s->since = next;
    struct timeval tv = { POLLSEC, 0 };
    evtimer_add(s->tm, &tv);
}
