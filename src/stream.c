/* 少しずつ作って流す。ファイル（transfer.c）もフォルダの zip（zip.c）も、大きさに関わらず
   1 かたまりぶんしかメモリに載せない。

   背圧が肝心。作れるだけ作って積むと、相手が遅いときに際限なくメモリを食う。1 かたまり渡したら、
   書き終わるまで次を作らない。1 かたまりごとにイベントループへ戻るので、流している間も端末は動く */
#include "wt.h"

struct stream {
    struct evhttp_request *req;
    struct event *again;            /* 送るものが無かったとき、ループを 1 周してから続ける */
    int  (*fill)(void *arg, struct evbuffer *out);
    void (*end)(void *arg);
    void *arg;
};

static void stream_free(struct stream *s) {
    event_free(s->again);
    s->end(s->arg);
    free(s);
}

/* 相手が切った */
static void stream_closed(struct evhttp_connection *c, void *arg) {
    (void)c;
    struct stream *s = arg;
    drop_req(s->req);
    stream_free(s);
}

static void stream_step(struct evhttp_connection *c, void *arg) {
    struct stream *s = arg;
    struct evhttp_request *req = s->req;
    struct evbuffer *b = evbuffer_new();
    int r = s->fill(s->arg, b);
    static const struct timeval now = { 0, 0 };
    if(r == STREAM_MORE) {
        /* 空のかたまりは送れず、「書き終わった」も来ない（zip の圧縮がためている間など） */
        if(evbuffer_get_length(b) == 0) evtimer_add(s->again, &now);
        else evhttp_send_reply_chunk_with_cb(req, b, stream_step, s);
    } else {
        on_close(req, NULL, NULL);               /* 返す前に外す（util.c） */
        stream_free(s);
        /* 途中で作れなくなったら、接続ごと切って失敗だと分からせる。ふつうに終えると、
           欠けたものが完成品に見える */
        if(r == STREAM_FAIL) evhttp_connection_free(c);
        else { evhttp_send_reply_chunk(req, b); evhttp_send_reply_end(req); }
    }
    evbuffer_free(b);
}

static void stream_again(evutil_socket_t fd, short w, void *arg) {
    (void)fd; (void)w;
    struct stream *s = arg;
    stream_step(evhttp_request_get_connection(s->req), s);
}

void stream_start(struct evhttp_request *req, int (*fill)(void *, struct evbuffer *),
                  void (*end)(void *), void *arg) {
    evhttp_send_reply_start(req, HTTP_OK, "");
    if(evhttp_request_get_command(req) == EVHTTP_REQ_HEAD) {      /* 本文は要らない */
        end(arg);
        evhttp_send_reply_end(req);
        return;
    }
    struct stream *s = calloc(1, sizeof *s);
    if(s == NULL) { end(arg); evhttp_connection_free(evhttp_request_get_connection(req)); return; }
    *s = (struct stream){ .req = req, .fill = fill, .end = end, .arg = arg };
    s->again = evtimer_new(base, stream_again, s);
    on_close(req, stream_closed, s);
    stream_step(evhttp_request_get_connection(req), s);
}
