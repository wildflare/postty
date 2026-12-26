/* ファイルの上げ下げ（cmd=dl / ul / md）。ブロックしないための考え方は files.c の冒頭 */
#include "wt.h"
#include <sys/stat.h>
#include <limits.h>
#include <fcntl.h>
#include <errno.h>

/* Content-Disposition 用。ASCII 以外と引用符は落とす（filename* が本命で、
   こちらは古いブラウザ向けの控え） */
static void ascii_name(const char *s, char *out, size_t n) {
    size_t j = 0;
    for(const unsigned char *q = (const unsigned char *)s; *q && j + 1 < n; q++)
        out[j++] = (*q >= 0x20 && *q < 0x7f && *q != '"' && *q != '\\') ? (char)*q : '_';
    out[j] = 0;
}

/* ダウンロードの応答ヘッダ。ファイル名は ASCII の控え（filename=）と
   RFC 5987 のパーセント符号化（filename*=）の両方に載せる。dl と dz で同じ */
void download_headers(struct evhttp_request *req, const char *name, const char *ctype) {
    char ascii[256], cd[1100];                   /* 名前は 255B まで。符号化で 3 倍 */
    ascii_name(name, ascii, sizeof ascii);
    char *pct = evhttp_encode_uri(name);
    snprintf(cd, sizeof cd, "attachment; filename=\"%s\"; filename*=UTF-8''%s",
             ascii, pct ? pct : "");
    free(pct);
    add_hdrs(req, ctype);
    evhttp_add_header(req->output_headers, "Content-Disposition", cd);
}

/* 開いたファイルを 1 つ流す（stream.c）。sendfile に任せないのは、Linux と Monocs を同じ道に
   するため（Monocs の libevent には sendfile が無く、ファイルを丸ごとメモリに読んでしまう） */
struct file { int fd; long long left; };

static int file_fill(void *arg, struct evbuffer *out) {
    struct file *f = arg;
    char buf[65536];
    if(f->left == 0) return STREAM_DONE;
    ssize_t n = read(f->fd, buf, f->left < (long long)sizeof buf ? (size_t)f->left : sizeof buf);
    if(n <= 0) return STREAM_FAIL;       /* 送っている途中で縮んだか、読めなくなった */
    evbuffer_add(out, buf, (size_t)n);
    f->left -= n;
    return f->left > 0 ? STREAM_MORE : STREAM_DONE;
}

static void file_end(void *arg) {
    struct file *f = arg;
    close(f->fd);
    free(f);
}

/* ダウンロード。<a download> から普通のリンクとして叩かれるので、トークンは
   ヘッダではなく ?t= で来る（auth_ok がどちらも見る）。fetch で受けて Blob に
   すると全部ブラウザのメモリに載るため、リンクのまま流させている */
void handle_dl(struct evhttp_request *req, struct evkeyvalq *keys) {
    const char *p = evhttp_find_header(keys, "p");
    if(p == NULL || p[0] == 0) { reply_status(req, 400, "Bad path"); return; }
    /* O_NONBLOCK は名前付きパイプのため。付けないと相手が現れるまで open が返らず、
       全員の端末が止まる。普通のファイルには効かない */
    int fd = open(p, O_RDONLY | O_NONBLOCK | O_CLOEXEC);
    if(fd < 0) { reply_status(req, 404, "Not Found"); return; }
    struct stat st;
    if(fstat(fd, &st) != 0 || !S_ISREG(st.st_mode)) {
        close(fd); reply_status(req, 403, "Not a regular file"); return;
    }
    struct file *f = malloc(sizeof *f);
    if(f == NULL) { close(fd); reply_status(req, 500, "Out of memory"); return; }
    *f = (struct file){ fd, (long long)st.st_size };
    download_headers(req, base_name(p), "application/octet-stream");
    /* 大きさは分かっているので先に言う。libevent はこれを見て、チャンクにせず流す */
    char len[24];
    snprintf(len, sizeof len, "%lld", f->left);
    evhttp_add_header(req->output_headers, "Content-Length", len);
    stream_start(req, file_fill, file_end, f);
}

/* d（p からの相対フォルダ）の形を見る。要素ごとに「空」「.」「..」を弾くだけ ——
   パス自体は制限しない（10 章）が、**置き場は必ず p で明示させる**という約束は
   d でも崩さない。d で上へ抜けられては、その約束が意味を失う */
static int rel_ok(const char *rel) {
    if(rel[0] == 0 || strlen(rel) >= PATH_MAX) return 0;
    for(const char *s = rel;;) {
        const char *slash = strchr(s, '/');
        size_t n = slash ? (size_t)(slash - s) : strlen(s);
        if(n == 0) return 0;                                   /* "a//b" や末尾の "/" */
        if(n == 1 && s[0] == '.') return 0;                    /* "." */
        if(n == 2 && s[0] == '.' && s[1] == '.') return 0;     /* ".." */
        if(slash == NULL) return 1;
        s = slash + 1;
    }
}

/* 置き場を開く。p を開き、d があれば要素ごとに降りて、無いフォルダは作る。
   返すのはいちばん下のディレクトリの fd（呼び手が閉じる）。**失敗したときは
   ここで応答まで返して -1 を戻す** —— 呼ぶ側が同じ場合分けを 2 度書かずに済む。
   d は rel_ok を通っていること。

   フォルダごと上げるとき、ブラウザは木を辿って 1 ファイルずつ送ってくるが、
   途中のフォルダはまだ無い。ここで作らないと 1 本目から置き場が見つからない */
static int open_dest(struct evhttp_request *req, const char *dir, const char *rel) {
    int dfd = open(dir, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if(dfd < 0) { reply_status(req, 404, "Not Found"); return -1; }
    if(rel == NULL || rel[0] == 0) return dfd;

    char buf[PATH_MAX];
    snprintf(buf, sizeof buf, "%s", rel);          /* 長さは rel_ok が見ている */
    for(char *s = buf;;) {
        char *slash = strchr(s, '/');
        if(slash) *slash = 0;
        int sub = -1;
        if(mkdirat(dfd, s, 0755) == 0 || errno == EEXIST)
            sub = openat(dfd, s, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
        close(dfd);
        if(sub < 0) { reply_status(req, 403, "Forbidden"); return -1; }
        dfd = sub;
        if(slash == NULL) return dfd;
        s = slash + 1;
    }
}

/* フォルダを作る。p=置き場、d=そこからの相対フォルダ。
   フォルダごと上げたときに、中身の無いフォルダを落とさないために要る
   （ファイルが 1 つも無いと ul が呼ばれず、そこだけ黙って消える）*/
void handle_md(struct evhttp_request *req, struct evkeyvalq *keys) {
    const char *dir = evhttp_find_header(keys, "p");
    const char *rel = evhttp_find_header(keys, "d");
    if(dir == NULL || dir[0] == 0 || rel == NULL || !rel_ok(rel)) {
        reply_status(req, 400, "Bad name"); return;
    }
    int dfd = open_dest(req, dir, rel);           /* 失敗なら応答は open_dest が返す */
    if(dfd < 0) return;
    close(dfd);
    reply_status(req, HTTP_OK, "");
}

/* アップロード。p=置き場のディレクトリ、n=ファイル名、off=このかたまりの位置、
   d=（任意）p からの相対フォルダ。フォルダごと上げるときだけ d が付く。
   off=0 で作り直し、以降は追記なので、途中で切れても同じ off から再開できる */
void handle_ul(struct evhttp_request *req, struct evkeyvalq *keys) {
    const char *dir  = evhttp_find_header(keys, "p");
    const char *name = evhttp_find_header(keys, "n");
    const char *ov   = evhttp_find_header(keys, "off");
    const char *rel  = evhttp_find_header(keys, "d");
    /* 名前は ブラウザの File.name そのままなので、ディレクトリを跨げないことだけ
       確かめる。パス自体は制限しないが、置き場は必ず p（＋d）で明示させる */
    if(dir == NULL || dir[0] == 0 || name == NULL || name[0] == 0
       || strchr(name, '/') || strcmp(name, ".") == 0 || strcmp(name, "..") == 0
       || (rel != NULL && !rel_ok(rel))) {
        reply_status(req, 400, "Bad name"); return;
    }
    long long off = ov ? strtoll(ov, NULL, 10) : 0;
    if(off < 0) { reply_status(req, 400, "Bad offset"); return; }

    int dfd = open_dest(req, dir, rel);           /* 失敗なら応答は open_dest が返す */
    if(dfd < 0) return;
    /* O_NONBLOCK は handle_dl と同じ理由 */
    int fd = openat(dfd, name, O_WRONLY | O_CREAT | O_NONBLOCK | O_CLOEXEC
                               | (off == 0 ? O_TRUNC : 0), 0644);
    close(dfd);
    if(fd < 0) { reply_status(req, 403, "Forbidden"); return; }

    struct evbuffer *in = evhttp_request_get_input_buffer(req);
    char buf[65536];
    long long pos = off;                          /* ファイルの中の書き込み位置 */
    for(;;) {
        int n = evbuffer_remove(in, buf, sizeof buf);
        if(n <= 0) break;                         /* 本文を読み切った */
        /* pwrite は要求より少なく書くことがある。書けたぶんだけ進めて続ける */
        int done = 0;
        while(done < n) {
            ssize_t k = pwrite(fd, buf + done, (size_t)(n - done), pos + done);
            if(k <= 0) { close(fd); reply_status(req, 500, "Write failed"); return; }
            done += (int)k;
        }
        pos += n;
    }
    close(fd);
    reply_status(req, HTTP_OK, "");
}
