/* ファイラーの一覧（cmd=ls）。上げ下げは transfer.c、フォルダの zip は zip.c。
   どれもセッションに紐付かないので sid を取らない。

   端末が既に同じ権限のシェルを渡している以上、ここで辿れる範囲を絞っても
   防御にはならない（cat で読める）。なのでパスは制限せず、代わりに
   「ブロックしない」ことだけを守る。単一スレッドなので、ここで固まると
   全セッションのターミナルが止まる。
     ls : opendir + fstatat。十分速いので同期でよい
     dl : 1 かたまりずつ読んでは送る（stream.c）。何 GB でもメモリに載らない
     ul : ブラウザが ULCHUNK ごとに切って送る。libevent は本文を全部
          メモリに載せてからコールバックを呼ぶので、上限を上げるだけだと
          大きなファイルで RAM を使い切る
     md : フォルダを作る。フォルダごと上げるときの、中身が無いところ用
     dz : zip を組み立てながら流す（zip.c）*/
#include "wt.h"
#include <sys/stat.h>
#include <dirent.h>
#include <fcntl.h>
#include <limits.h>

struct ent { char name[256]; int dir; long long size; long long mtime; };

static int ent_cmp(const void *a, const void *b) {
    const struct ent *x = a, *y = b;
    if(x->dir != y->dir) return y->dir - x->dir;    /* ディレクトリを先に */
    return strcmp(x->name, y->name);
}

/* ファイル名は任意のバイト列で、UTF-8 とは限らない。壊れたまま出すと
   JSON.parse が一覧ごと落ちるので、読めないバイトは '?' に置き換える */
static void json_str(struct evbuffer *b, const char *str) {
    const unsigned char *s = (const unsigned char *)str;
    evbuffer_add(b, "\"", 1);
    while(*s) {
        size_t n = utf8_len(s);
        if(n == 0)                       evbuffer_add(b, "?", 1);
        else if(*s == '"' || *s == '\\') evbuffer_add_printf(b, "\\%c", *s);
        else if(*s < 0x20)               evbuffer_add_printf(b, "\\u%04x", *s);
        else                             evbuffer_add(b, s, n);
        s += n ? n : 1;
    }
    evbuffer_add(b, "\"", 1);
}

/* d の中身を e へ（最大 LSMAX 件）。戻りは件数。入り切らなければ *more を 1 に */
static int read_dir(DIR *d, struct ent *e, int *more) {
    int n = 0;
    *more = 0;
    for(struct dirent *de; (de = readdir(d)) != NULL; ) {
        if(strcmp(de->d_name, ".") == 0 || strcmp(de->d_name, "..") == 0) continue;
        if(n >= LSMAX) { *more = 1; break; }
        /* パスを繋がず dirfd 相対で stat する。PATH_MAX の連結を書かずに済み、
           長い名前で切り詰める心配も無い。壊れたリンクは lstat 相当で拾う */
        struct stat st = { 0 };
        if(fstatat(dirfd(d), de->d_name, &st, 0) != 0)
            fstatat(dirfd(d), de->d_name, &st, AT_SYMLINK_NOFOLLOW);
        snprintf(e[n].name, sizeof e[n].name, "%s", de->d_name);
        e[n].dir   = S_ISDIR(st.st_mode);
        e[n].size  = (long long)st.st_size;
        e[n].mtime = (long long)st.st_mtime;
        n++;
    }
    return n;
}

/* 一覧。p が無ければホームから始める。パスは realpath で正規化してから返すので、
   ブラウザは受け取った path をそのまま次の要求に使える */
void handle_ls(struct evhttp_request *req, struct evkeyvalq *keys) {
    const char *p = evhttp_find_header(keys, "p");
    char real[PATH_MAX], up[PATH_MAX];
    if(realpath(p && p[0] ? p : home_dir(), real) == NULL) {
        reply_status(req, 404, "Not Found"); return;
    }
    parent_dir(real, up, sizeof up);
    DIR *d = opendir(real);
    if(d == NULL) { reply_status(req, 403, "Forbidden"); return; }
    struct ent *e = calloc(LSMAX, sizeof *e);
    if(e == NULL) { closedir(d); reply_status(req, 500, "Out of memory"); return; }
    int more, n = read_dir(d, e, &more);
    closedir(d);
    qsort(e, (size_t)n, sizeof *e, ent_cmp);

    struct evbuffer *b = evbuffer_new();
    evbuffer_add_printf(b, "{\"path\":");
    json_str(b, real);
    evbuffer_add_printf(b, ",\"up\":");
    json_str(b, up);
    evbuffer_add_printf(b, ",\"more\":%d,\"e\":[", more);
    for(int i = 0; i < n; i++) {
        evbuffer_add_printf(b, "%s{\"n\":", i ? "," : "");
        json_str(b, e[i].name);
        evbuffer_add_printf(b, ",\"d\":%d,\"s\":%lld,\"m\":%lld}",
                            e[i].dir, e[i].size, e[i].mtime);
    }
    evbuffer_add_printf(b, "]}");
    free(e);
    add_hdrs(req, "application/json");
    evhttp_send_reply(req, HTTP_OK, "", b);
    evbuffer_free(b);
}
