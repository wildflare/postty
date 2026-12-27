/* シェルを起こす・畳む（Monocs）。Monocs のシェルは 1 つで、ssh・telnet・USB シリアルと同じ画面を見る。
   その「コンソールの写し」（monocs_console_*）を持てるのは同時に 1 つだけ。

   セッションの側（term.c）は PTY の fd のつもりで読み書きするので、socketpair の片側を渡し、
   もう片側と写しの間を shell_pump が運ぶ。同じ sid で読み直したときに続きから見えるのは
   Linux と同じ（term.c の窓が持っている）。

   ほかの接続（別のタブ・ssh・telnet）が使っていれば、ssh と同じように引き継ぐかを聞く。引き継がれた
   側は知らせを出して終わる（ブラウザには 410 が返り、「ログアウトしました」になる）。
   動いているプログラムは、引き継いでも畳んでもそのまま動き続ける */
#ifdef __MONOCS__
#include "wt.h"
#include <errno.h>
#include <fcntl.h>
#include <sys/socket.h>
#include <monocs.h>

#define INSZ 65536
/* シェルに、プロンプトと打ちかけの行を次の行へ出し直させる入力。Enter を送ると、切れる前に打ちかけていた行が動いてしまう
   （古い Monocs にはないので、そのときだけ Enter） */
#ifdef MONOCS_CONSOLE_REDRAW
#define REDRAW MONOCS_CONSOLE_REDRAW
#else
#define REDRAW "\r"
#endif

enum { FREE, ASK, LIVE, OVER };     /* 空き / 引き継ぐかを聞いている / 写しを持っている / 終わった */

static struct con {
    int  state;
    int  fd;                        /* こちらの側（OVER なら閉じてある） */
    int  rows, cols;                /* ブラウザが知らせてきた大きさ（0 ならまだ） */
    unsigned gen;                   /* 写しを開いたときの世代。変わったら引き継がれた */
    unsigned flushes;               /* 止めるキーで入力が捨てられた回数（変わったら in も捨てる） */
    uint64_t eat_enter;             /* 引き継ぎの y の後の Enter を、この時刻まで渡さない（0 なら渡す） */
    int  closing;                   /* シェルで exit が打たれた。残りを送り切ったら終わる */
    char out[8192]; int outn, outoff;   /* 画面に出たもの。まだ fd に入っていないぶん */
    char in[INSZ];  int inn;            /* 打鍵。シェルがまだ受け取っていないぶん */
} cons[MAXS];

static void say(struct con *c, const char *s) { if(write(c->fd, s, strlen(s)) < 0) return; }

/* 終える。こちらを閉じると、セッションの側は残りを読んでから EOF を見る */
static void over(struct con *c) {
    if(c->state == LIVE) monocs_console_release(c->gen);
    if(c->state != OVER) close(c->fd);
    c->state = OVER;
}

/* 写しを開いた後 */
static void attach(struct con *c, int takeover) {
    c->state   = LIVE;
    c->gen     = monocs_console_generation();
    c->flushes = monocs_console_input_flushes();
    c->inn     = 0;
    if(c->rows > 0) monocs_console_set_size(c->rows, c->cols);
    /* プロンプトを出させる（REDRAW）。アプリが動いていれば何も入れない（Enter がアプリに届いてしまう）。
       引き継いだときは、打ちかけの行ごと描き直す Ctrl-L */
    if(!monocs_app_running()) monocs_console_input(takeover ? "\x0c" : REDRAW, 1);
}

static void ask(struct con *c) {
    int ms = monocs_console_idle_ms(), sec = ms < 0 ? 0 : ms / 1000;
    char ago[48], msg[300];
    if(sec >= 3600)    snprintf(ago, sizeof ago, "%dh %dm", sec / 3600, sec / 60 % 60);
    else if(sec >= 60) snprintf(ago, sizeof ago, "%dm %ds", sec / 60, sec % 60);
    else               snprintf(ago, sizeof ago, "%ds", sec);
    snprintf(msg, sizeof msg,
             "Monocs: the console is in use by another session (no input for %s).\r\n"
             "Take it over? The other session will be closed; running programs keep running. [y/N] ", ago);
    c->state = ASK;
    say(c, msg);
}

int shell_open(pid_t *pid) {
    struct con *c = cons;
    while(c < cons + MAXS && c->state != FREE) c++;
    int sv[2];
    if(c == cons + MAXS || socketpair(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0, sv) != 0)
        return -1;
    memset(c, 0, sizeof *c);
    c->fd = sv[1];
    if(monocs_console_open() == 0) attach(c, 0);
    else                           ask(c);
    *pid = (pid_t)(c - cons) + 1;       /* プロセスは無いので、何番目かを覚えてもらう */
    return sv[0];
}

void shell_close(int pty, pid_t pid) {
    struct con *c = &cons[pid - 1];
    over(c);
    c->state = FREE;
    close(pty);
}

void shell_resize(int pty, pid_t pid, int rows, int cols) {
    (void)pty;
    struct con *c = &cons[pid - 1];
    c->rows = rows; c->cols = cols;
    if(c->state == LIVE) monocs_console_set_size(rows, cols);
}

/* 引き継ぐかの答え */
static void answer(struct con *c) {
    char k;
    if(read(c->fd, &k, 1) != 1) return;
    if(k != 'y' && k != 'Y') { say(c, "\r\n"); over(c); return; }
    say(c, "y\r\n");
    if(monocs_console_open() != 0) monocs_console_takeover();    /* その間に空いていれば、ふつうに開く */
    attach(c, 1);
    c->eat_enter = timer_now_us() + 2000000;
}

/* 止めるキー（Ctrl-C・Ctrl-\）が効いて、カーネルが読まれていない入力を捨てたか。捨てたなら、ここに
   ためた分も捨てる —— 残すと、貼り付けの続きがシェルのコマンドとして流れ込む */
static int flushed(struct con *c) {
    unsigned f = monocs_console_input_flushes();
    if(f == c->flushes) return 0;
    c->flushes = f;
    c->inn = 0;
    return 1;
}

/* 打鍵を読んで c->in にためる。たまりが多ければ読まない（ブラウザまで待つ） */
static int take_keys(struct con *c) {
    char b[4096];
    if(c->inn + (int)sizeof b > INSZ) return 0;
    ssize_t n = read(c->fd, b, sizeof b), i = 0;
    if(n <= 0) return 0;
    if(c->eat_enter) {
        if(timer_now_us() <= c->eat_enter) while(i < n && (b[i] == '\r' || b[i] == '\n')) i++;
        c->eat_enter = 0;
    }
    for(; i < n; i++) {
        /* 止めるキーは、たまりより先に渡す（読まないアプリを止められるように） */
        if((b[i] == 0x03 || b[i] == 0x1c) && c->inn > 0) {
            int k = monocs_console_input_some(&b[i], 1);
            if(flushed(c) || k == 1) continue;
        }
        c->in[c->inn++] = b[i];
    }
    return 1;
}

/* ためた打鍵を、シェルが受け取れるだけ渡す */
static int give_keys(struct con *c) {
    if(c->inn == 0) return 0;
    int k = monocs_console_input_some(c->in, c->inn);
    if(flushed(c) || k <= 0) return 0;
    memmove(c->in, c->in + k, (size_t)(c->inn - k));
    c->inn -= k;
    return 1;
}

/* 画面に出たものをセッションへ。相手が読まなければ fd が埋まり、写しを読まなくなる */
static int pump_out(struct con *c) {
    if(monocs_console_hangup()) c->closing = 1;
    if(c->outoff == c->outn) {
        c->outoff = 0;
        c->outn = monocs_console_read(c->out, sizeof c->out);
        if(c->outn <= 0) {
            c->outn = 0;
            if(c->closing) over(c);
            return 0;
        }
    }
    ssize_t k = write(c->fd, c->out + c->outoff, (size_t)(c->outn - c->outoff));
    if(k > 0) c->outoff += (int)k;
    return k > 0;
}

int shell_pump(void) {
    int work = 0;
    for(struct con *c = cons; c < cons + MAXS; c++) {
        if(c->state == ASK) answer(c);
        if(c->state != LIVE) continue;
        if(monocs_console_generation() != c->gen) {
            say(c, "\r\nMonocs: another session took over the console\r\n");
            over(c);                    /* release は世代が違えば何もしない */
            continue;
        }
        work |= take_keys(c);
        work |= give_keys(c);
        work |= pump_out(c);
    }
    return work;
}

#endif
