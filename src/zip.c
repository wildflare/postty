/* フォルダのダウンロード（cmd=dz）。zip を自分で組み立てながら流す（stream.c）。圧縮は zlib。

   外の zip コマンドを使わないのは、プロセスを起こせない Monocs でも同じコードで動かすため（Linux で
   zip を入れなくて済むようにもなる）。全体はどこにも置かない: ファイルは 1 かたまりずつ読んで縮め、
   メモリに持つのは「まだ入れていないものの名前」と、書庫の終わりに書く目次だけ。

   書庫の形は PKWARE の APPNOTE.TXT（6.3.x）による。大きさと CRC は読み終えるまで分からないので、
   ファイルの中身の後ろに書く（データ記述子。汎用フラグのビット 3）。4GB を超えるもの・65535 個を
   超えるものは ZIP64 の形で書く。

   tar.gz ではなく zip なのは、落とした先で素のまま開けるから（Windows も macOS も二重クリック） */
#include "wt.h"
#include <sys/stat.h>
#include <dirent.h>
#include <fcntl.h>
#include <limits.h>
#include <time.h>
#include <zlib.h>

#define STEP 65536                      /* 1 回の仕事の目安（読むバイト数）。大きいと端末を待たせる */
#define MAX32 0xFFFFFFFFu

/* まだ入れていないもの。path は書庫の中の名前（置き場からの相対） */
struct item { struct item *next; char path[]; };

/* いま書いているもの */
struct entry {
    char name[PATH_MAX];
    unsigned mode;                      /* st_mode */
    time_t   mtime;
    int      method;                    /* 0 = そのまま、8 = deflate */
    int      flags;
    int      big;                       /* ZIP64 の形で書く */
    unsigned long crc;
    unsigned long long csize, usize;    /* 縮めた後と前 */
    unsigned long long offset;          /* 書庫の中の始まり */
};

struct zip {
    char   root[PATH_MAX];              /* 置き場（"/" なら空） */
    struct item *todo;
    struct entry cur;
    int    fd;                          /* cur の中身。-1 なら、いま書いているものは無い */
    long long left;                     /* その残り */
    z_stream z;
    struct evbuffer *dir;               /* 目次（中央ディレクトリ） */
    unsigned long long at, count;       /* 書庫に書いた量と、入れた数 */
    int    skipped;                     /* 読めなかった数 */
};

/* ---- 書庫の部品 ---- */

/* v を n バイトの数で（下の桁から） */
static void put(struct evbuffer *b, int n, unsigned long long v) {
    unsigned char c[8];
    for(int i = 0; i < n; i++) c[i] = (unsigned char)(v >> 8 * i);
    evbuffer_add(b, c, (size_t)n);
}

/* 全体が UTF-8 の名前か。そうでなければ「UTF-8」の印を付けない */
static int utf8_ok(const char *name) {
    const unsigned char *s = (const unsigned char *)name;
    for(size_t n; *s; s += n) if((n = utf8_len(s)) == 0) return 0;
    return 1;
}

/* 見出しと目次に共通の 22 バイト: 要る版、フラグ、方法、日時、CRC、大きさ */
static void put_common(struct evbuffer *b, const struct entry *e, unsigned long crc,
                       unsigned long long csize, unsigned long long usize) {
    struct tm t = { 0 };
    localtime_r(&e->mtime, &t);
    int y = t.tm_year - 80;                      /* DOS の日時は 1980〜2107 年 */
    if(y < 0 || y > 127) { t = (struct tm){ .tm_mday = 1 }; y = 0; }
    put(b, 2, e->big ? 45 : 20);
    put(b, 2, (unsigned)e->flags);
    put(b, 2, (unsigned)e->method);
    put(b, 2, (unsigned)(t.tm_hour << 11 | t.tm_min << 5 | t.tm_sec / 2));
    put(b, 2, (unsigned)(y << 9 | (t.tm_mon + 1) << 5 | t.tm_mday));
    put(b, 4, crc);
    put(b, 4, csize);
    put(b, 4, usize);
}

/* 追加の欄: UNIX の日時（DOS の日時は 2 秒刻みで、時差も分からない） */
static void put_mtime(struct evbuffer *b, const struct entry *e) {
    put(b, 2, 0x5455); put(b, 2, 5); put(b, 1, 1); put(b, 4, (unsigned long long)e->mtime);
}

/* ファイルの前に置く見出し */
static void put_header(struct evbuffer *b, const struct entry *e) {
    int later = e->flags & 8;                    /* 大きさは後ろに書く */
    put(b, 4, 0x04034b50);
    put_common(b, e, later ? 0 : e->crc, e->big ? MAX32 : later ? 0 : e->csize,
               e->big ? MAX32 : later ? 0 : e->usize);
    put(b, 2, strlen(e->name));
    put(b, 2, 9 + (e->big ? 20 : 0));
    evbuffer_add(b, e->name, strlen(e->name));
    put_mtime(b, e);
    if(e->big) { put(b, 2, 1); put(b, 2, 16); put(b, 8, 0); put(b, 8, 0); }
}

/* 目次の 1 行 */
static void put_index(struct evbuffer *b, const struct entry *e) {
    int big = e->big || e->offset >= MAX32;
    struct entry v = *e;
    v.big = big;
    put(b, 4, 0x02014b50);
    put(b, 2, 3 << 8 | 45);                      /* 作った側: UNIX（権限が外部属性の上 16 ビット） */
    put_common(b, &v, e->crc, big ? MAX32 : e->csize, big ? MAX32 : e->usize);
    put(b, 2, strlen(e->name));
    put(b, 2, 9 + (big ? 28 : 0));
    put(b, 2, 0); put(b, 2, 0); put(b, 2, 0);    /* 注釈、ディスクの番号、内部属性 */
    put(b, 4, (unsigned long long)e->mode << 16 | (S_ISDIR(e->mode) ? 0x10 : 0));
    put(b, 4, big ? MAX32 : e->offset);
    evbuffer_add(b, e->name, strlen(e->name));
    put_mtime(b, e);
    if(big) { put(b, 2, 1); put(b, 2, 24); put(b, 8, e->usize); put(b, 8, e->csize); put(b, 8, e->offset); }
}

/* 書庫の終わり: 目次と、目次の場所 */
static void put_end(struct zip *z, struct evbuffer *out, unsigned long long at) {
    unsigned long long size = evbuffer_get_length(z->dir), n = z->count, end = at + size;
    evbuffer_add_buffer(out, z->dir);
    int big = n >= 0xFFFF || size >= MAX32 || at >= MAX32;
    if(big) {
        put(out, 4, 0x06064b50); put(out, 8, 44); put(out, 2, 3 << 8 | 45); put(out, 2, 45);
        put(out, 4, 0); put(out, 4, 0); put(out, 8, n); put(out, 8, n);
        put(out, 8, size); put(out, 8, at);
        put(out, 4, 0x07064b50); put(out, 4, 0); put(out, 8, end); put(out, 4, 1);
    }
    put(out, 4, 0x06054b50); put(out, 2, 0); put(out, 2, 0);
    put(out, 2, big ? 0xFFFF : n); put(out, 2, big ? 0xFFFF : n);
    put(out, 4, big ? MAX32 : size); put(out, 4, big ? MAX32 : at);
    put(out, 2, 0);
}

/* ---- 中身を入れる ---- */

/* cur を書き終えた。目次に足す */
static void entry_done(struct zip *z) {
    put_index(z->dir, &z->cur);
    z->count++;
}

/* 中身がもう手元にあるもの（フォルダ・リンク・空のファイル）を、そのまま入れる */
static void add_stored(struct zip *z, struct evbuffer *out, const char *data, size_t n) {
    z->cur.crc   = crc32(0, (const Bytef *)data, (uInt)n);
    z->cur.csize = z->cur.usize = n;
    put_header(out, &z->cur);
    evbuffer_add(out, data, n);
    entry_done(z);
}

/* cur の中身を 1 かたまり読んで縮める。戻りは仕事の量 */
static int add_more(struct zip *z, struct evbuffer *out) {
    struct entry *e = &z->cur;
    unsigned char in[STEP], c[STEP];
    ssize_t n = read(z->fd, in, z->left < STEP ? (size_t)z->left : sizeof in);
    if(n < 0) z->skipped++;                      /* 読めた所までを入れて、終わりに知らせる */
    z->left = n > 0 ? z->left - n : 0;           /* 途中で縮んだら、そこまで */
    if(n > 0) {
        e->crc = crc32(e->crc, in, (uInt)n);
        e->usize += (unsigned long long)n;
    }
    z->z.next_in  = in;
    z->z.avail_in = n > 0 ? (uInt)n : 0;
    do {
        z->z.next_out  = c;
        z->z.avail_out = sizeof c;
        deflate(&z->z, z->left == 0 ? Z_FINISH : Z_NO_FLUSH);
        evbuffer_add(out, c, sizeof c - z->z.avail_out);
        e->csize += sizeof c - z->z.avail_out;
    } while(z->z.avail_out == 0);
    if(z->left == 0) {
        close(z->fd);
        z->fd = -1;
        put(out, 4, 0x08074b50); put(out, 4, e->crc);
        put(out, e->big ? 8 : 4, e->csize); put(out, e->big ? 8 : 4, e->usize);
        entry_done(z);
    }
    return n > 0 ? (int)n : 0;
}

/* フォルダの中身を todo の頭に足す。戻りは読んだ数 */
static int push_children(struct zip *z, const char *full, const char *path) {
    DIR *d = opendir(full);
    if(d == NULL) { z->skipped++; return 0; }
    struct item *first = NULL, **tail = &first;
    int n = 0;
    for(struct dirent *de; (de = readdir(d)) != NULL; n++) {
        if(strcmp(de->d_name, ".") == 0 || strcmp(de->d_name, "..") == 0) continue;
        size_t len = strlen(path) + strlen(de->d_name) + 2;
        struct item *it = malloc(sizeof *it + len);
        if(it == NULL) { z->skipped++; continue; }
        snprintf(it->path, len, "%s%s%s", path, path[0] ? "/" : "", de->d_name);
        *tail = it;
        tail = &it->next;
    }
    closedir(d);
    *tail = z->todo;
    z->todo = first;
    return n;
}

/* path を入れ始める。戻りは仕事の量 */
static int add_item(struct zip *z, struct evbuffer *out, const char *path) {
    struct entry *e = &z->cur;
    struct stat st;
    char full[PATH_MAX];
    int n = snprintf(full, sizeof full, "%s/%s", z->root, path);
    if(n >= (int)sizeof full || lstat(full, &st) != 0) { z->skipped++; return 0; }
    e->mode   = st.st_mode;
    e->mtime  = st.st_mtime;
    e->method = 0;
    e->flags  = utf8_ok(path) ? 1 << 11 : 0;
    e->big    = 0;
    e->crc    = 0;
    e->csize  = e->usize = 0;
    e->offset = z->at + evbuffer_get_length(out);
    snprintf(e->name, sizeof e->name, "%s", path);

    if(S_ISDIR(st.st_mode)) {
        if(path[0] && (size_t)n + 1 < sizeof e->name) {      /* "/" そのものには名前が無い */
            strcat(e->name, "/");
            add_stored(z, out, "", 0);
        }
        return push_children(z, full, path) * 64;
    }
    /* リンクはリンクのまま。追いかけると実体が二重に入るし、輪になっていると終わらない */
    if(S_ISLNK(st.st_mode)) {
        char to[PATH_MAX];
        ssize_t k = readlink(full, to, sizeof to);
        if(k < 0) z->skipped++;
        else      add_stored(z, out, to, (size_t)k);
        return 0;
    }
    /* パイプや機器は入れない。大きさ 0 のファイルは読まない —— /proc には、読むと待たされる
       ものがある（ここで待つと全員の端末が止まる） */
    if(!S_ISREG(st.st_mode)) { z->skipped++; return 0; }
    if(st.st_size == 0) { add_stored(z, out, "", 0); return 0; }
    z->fd = open(full, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
    if(z->fd < 0) { z->skipped++; return 0; }
    z->left   = st.st_size;                      /* 読んでいる間に伸びても、ここまで */
    e->method = 8;
    e->flags |= 8;
    e->big    = st.st_size > 0xF0000000;         /* 縮まないものは少しふくらむので、手前から */
    deflateReset(&z->z);
    put_header(out, e);
    return 0;
}

static int zip_fill(void *arg, struct evbuffer *out) {
    struct zip *z = arg;
    int work = 0;
    while(z->fd >= 0 || z->todo) {
        if(work >= STEP) {
            z->at += evbuffer_get_length(out);
            return STREAM_MORE;
        }
        if(z->fd >= 0) { work += add_more(z, out); continue; }
        struct item *it = z->todo;
        z->todo = it->next;
        work += 1024 + add_item(z, out, it->path);       /* 小さなものばかりでも、ときどき戻る */
        free(it);
    }
    put_end(z, out, z->at + evbuffer_get_length(out));
    return STREAM_DONE;
}

static void zip_end(void *arg) {
    struct zip *z = arg;
    if(z->skipped) wt_log("[zip] %d unreadable, skipped", z->skipped);
    if(z->fd >= 0) close(z->fd);
    for(struct item *it; (it = z->todo) != NULL; free(it)) z->todo = it->next;
    deflateEnd(&z->z);
    evbuffer_free(z->dir);
    free(z);
}

/* ---- 入り口 ---- */

/* root の中の leaf を入れる書庫を用意する。だめなら NULL */
static struct zip *zip_new(const char *root, const char *leaf) {
    struct zip *z = calloc(1, sizeof *z);
    struct item *it = malloc(sizeof *it + strlen(leaf) + 1);
    /* -15: zlib の頭と終わりを付けない、deflate だけの形 */
    if(z == NULL || it == NULL ||
       deflateInit2(&z->z, ZIP_LEVEL, Z_DEFLATED, -15, 8, Z_DEFAULT_STRATEGY) != Z_OK) {
        free(z); free(it);
        return NULL;
    }
    snprintf(z->root, sizeof z->root, "%s", strcmp(root, "/") == 0 ? "" : root);
    strcpy(it->path, leaf);
    it->next = NULL;
    z->todo = it;
    z->fd   = -1;
    z->dir  = evbuffer_new();
    return z;
}

void handle_dz(struct evhttp_request *req, struct evkeyvalq *keys) {
    const char *p = evhttp_find_header(keys, "p");
    char real[PATH_MAX], parent[PATH_MAX];
    struct stat st;
    if(p == NULL || p[0] == 0 || realpath(p, real) == NULL || stat(real, &st) != 0) {
        reply_status(req, 404, "Not Found"); return;
    }
    if(!S_ISDIR(st.st_mode)) { reply_status(req, 403, "Not a directory"); return; }
    /* 書庫の中身はフォルダ名で始める。展開したときに散らばらない */
    parent_dir(real, parent, sizeof parent);
    const char *leaf = base_name(real);
    struct zip *z = zip_new(parent, leaf);
    if(z == NULL) { reply_status(req, 500, "Out of memory"); return; }
    char fname[PATH_MAX + 8];            /* 末尾要素 + ".zip" が必ず収まる大きさ */
    snprintf(fname, sizeof fname, "%s.zip", leaf[0] ? leaf : "root");
    download_headers(req, fname, "application/zip");
    wt_log("[zip] %s", real);
    stream_start(req, zip_fill, zip_end, z);
}
