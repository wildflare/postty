/* 起動。Linux ではプログラム（main）、Monocs ではサービス（service_*）として動く。
   リクエストの振り分けは route.c */
#include "wt.h"
#include <stdarg.h>

/* ワーカー分割。セッションは互いに独立しているので、sid でプロセスを
   振り分ければロックも共有メモリも要らない。各ワーカーは PORT+index で待つ */
static int g_workers = 1, g_port = PORT;

/* sid を受け持つワーカーのポート。ワーカーが 1 つなら 0（移らなくてよい）*/
int worker_port(const char *sid) {
    if(g_workers < 2) return 0;
    unsigned h = 2166136261u;                      /* FNV-1a。h*31 では偏った */
    for(const char *p = sid; p && *p; p++) { h ^= (unsigned char)*p; h *= 16777619u; }
    return g_port + (int)(h % (unsigned)g_workers);
}

#ifdef __MONOCS__

/* サービスには main が無い。カーネルが service_poll をコア 3 で呼び続ける:

     svc start /root/postty [-p ポート]      起動のときからなら /etc/services.txt に 1 行足す

   ワーカーは無い（サービスはどれも同じコアの上で順に動く）。service_poll は待たずに戻る決まりなので、
   イベントループは「いま起きていることだけ」を片付ける */
#include <syslog.h>
#include <monocs_auth.h>

/* 記録は dmesg へ。標準出力はコンソールそのもので、つないでいる端末の画面に混ざってしまう */
void wt_log(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vsyslog(LOG_INFO, fmt, ap);
    va_end(ap);
}

int service_start(int argc, char **argv) {
    if(argc == 3 && strcmp(argv[1], "-p") == 0) g_port = atoi(argv[2]);
    if((argc != 1 && argc != 3) || g_port < 1 || g_port > 65535) {
        printf("usage: svc start %s [-p PORT]\n", argv[0]);
        return 1;
    }
    openlog("postty", 0, LOG_DAEMON);
    char user[64], ha1[33];
    if(!monocs_auth_load(user, ha1))
        printf("postty: no password is set; run passwd to be able to log in\n");
    if(srv_bind(HOST, g_port) != 0) {
        printf("postty: cannot listen on port %d\n", g_port);
        return 1;
    }
    return 0;
}

int service_poll(void) {
    int work = shell_pump();
    /* ONCE も要る。NONBLOCK だけだと、流し続けるもの（ダウンロード）がある間は戻らず、同じコアの
       ssh などを待たせる */
    event_base_loop(base, EVLOOP_ONCE | EVLOOP_NONBLOCK);
    return work;
}

/* サービスのメモリはカーネルのヒープから取るので、止めても残る。ここで全部返す */
void service_stop(void) { srv_free(); }

#else

#include <signal.h>
#include <fcntl.h>
#include <ctype.h>
#include <arpa/inet.h>
#include <netinet/in.h>
#include <sys/prctl.h>

/* コマンド名に使える文字。@ + ! ? * を弾いているのは extglob のため ——
   有効だと @( +( !( ?( *( は拡張グロブのパターンとして読まれ、関数の定義が
   その場で構文エラーになる。Debian は bash_completion が既定で on にする */
static int name_ok(const char *s) {
    if(s[0] == 0) return 0;
    for(const char *p = s; *p; p++)
        if(!isalnum((unsigned char)*p) && strchr("_,.:%-", *p) == NULL) return 0;
    return 1;
}

/* 実行ファイルと同じフォルダのパスを作る（cwd ではないので起動場所を選ばない） */
static void beside_exe(const char *name, char *out, size_t n) {
    char exe[400];                 /* out より短くして連結が収まるようにする */
    ssize_t k = readlink("/proc/self/exe", exe, sizeof exe - 1);
    if(k <= 0) { snprintf(out, n, "%s", name); return; }
    exe[k] = 0;
    char *slash = strrchr(exe, '/');
    if(slash == NULL) { snprintf(out, n, "%s", name); return; }
    *slash = 0;
    snprintf(out, n, "%s/%s", exe, name);
}

/* このマシンが LAN で名乗っている IP を得る。UDP を connect するだけで
   パケットは飛ばない（経路表を引かせているだけ） */
static void local_ip(char *out, size_t n) {
    snprintf(out, n, "localhost");
    int fd = socket(AF_INET, SOCK_DGRAM, 0);
    if(fd < 0) return;
    struct sockaddr_in to = { .sin_family = AF_INET, .sin_port = htons(53) };
    to.sin_addr.s_addr = inet_addr("8.8.8.8");
    struct sockaddr_in me;
    socklen_t ml = sizeof me;
    if(connect(fd,(struct sockaddr*)&to,sizeof to) == 0 &&
       getsockname(fd,(struct sockaddr*)&me,&ml) == 0)
        inet_ntop(AF_INET,&me.sin_addr,out,(socklen_t)n);
    close(fd);
}

/* 記録。標準出力に出せば journald が拾う */
void wt_log(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vprintf(fmt, ap);
    va_end(ap);
    putchar('\n');
}

static const char *g_host = HOST;   /* PT_HOST。srv_bind と案内表示で共有する */
static int g_index;                 /* 何番目のワーカーか */

/* 案内とエラーの言葉。環境の言語（LC_ALL・LC_MESSAGES・LANG）が日本語なら日本語、ほかは英語。
   ページの言葉はブラウザの言語で決まる（web/js/lang.js）*/
static int japanese(void) {
    static const char *const names[] = {"LC_ALL", "LC_MESSAGES", "LANG"};
    for(size_t i = 0; i < sizeof names / sizeof names[0]; i++) {
        const char *v = getenv(names[i]);
        if(v && v[0]) return strncmp(v, "ja", 2) == 0;
    }
    return 0;
}
#define T(ja, en) (japanese() ? (ja) : (en))

/* 環境変数を読む。SSH トンネル越しに使うなら PT_HOST=127.0.0.1 で LAN に晒さない */
static int read_env(void) {
    const char *v;
    if((v = getenv("PT_HOST")) && v[0]) g_host = v;
    if((v = getenv("PT_PORT")) && v[0]) g_port = atoi(v);
    if((v = getenv("PT_WORKERS")) && v[0]) {
        g_workers = atoi(v);
        if(g_workers < 1)    g_workers = 1;
        if(g_workers > MAXW) g_workers = MAXW;
    }
    if((v = getenv("PT_EXPIRE")) && v[0]) {
        char *end;
        long sec = strtol(v, &end, 10);
        if(*end || sec < 1 || sec > 31536000) {
            printf(T("Error! PT_EXPIRE は秒数です（1〜31536000）\n",
                     "Error! PT_EXPIRE must be a number of seconds (1-31536000)\n"));
            return 0;
        }
        g_expire = (int)sec;
    }
    if((v = getenv("PT_FILES")) && v[0]) {
        /* 名前はシェルのスクリプトに埋め込む。おかしな文字は入れさせない */
        if(!name_ok(v) || strlen(v) >= sizeof g_files) {
            printf(T("Error! PT_FILES に使えるのは英数字と _ , . : %% - だけです（最大 %zu 文字）\n",
                     "Error! PT_FILES may only use letters, digits and _ , . : %% - (up to %zu characters)\n"),
                   sizeof g_files - 1);
            return 0;
        }
        snprintf(g_files, sizeof g_files, "%s", v);
    }
    if((v = getenv("PT_TOKEN")) && v[0]) {
        /* 資格情報を黙って切り詰めると弱くなる。入らなければ起動を断る */
        if(strlen(v) >= sizeof g_token) {
            printf(T("Error! PT_TOKEN が長すぎます（最大 %zu 文字）\n",
                     "Error! PT_TOKEN is too long (up to %zu characters)\n"), sizeof g_token - 1);
            return 0;
        }
        snprintf(g_token, sizeof g_token, "%s", v);
    }
    return 1;
}

/* ワーカーを分ける。親が死んだら子も終わるので孤児は残らない */
static void spawn_workers(void) {
    for(int i = 1; i < g_workers; i++) {
        pid_t p = fork();
        if(p < 0) break;
        if(p == 0) { prctl(PR_SET_PDEATHSIG, SIGTERM); g_index = i; return; }
    }
}

/* 起動時の案内。URL はファイルにも控えるので、端末を閉じても引き直せる */
static void announce(void) {
    /* 0.0.0.0 は「全部で待つ」なので、案内には LAN で名乗っている IP を出す。
       PT_HOST で明示されたときはその値をそのまま出す —— localhost に置き換えると、
       LAN の IP を指定した人に、他所からは開けない URL を渡すことになる */
    char ip[64];
    if(strcmp(g_host, "0.0.0.0") == 0) local_ip(ip, sizeof ip);
    else                               snprintf(ip, sizeof ip, "%s", g_host);

    char url[256];
    if(g_token[0]) snprintf(url, sizeof url, "http://%s:%d/?t=%s", ip, g_port, g_token);
    else           snprintf(url, sizeof url, "http://%s:%d/", ip, g_port);

    printf("listening on %s:%d\n", g_host, g_port + g_index);
    if(g_index != 0) return;                   /* 案内は代表ワーカーだけ */

    char path[512];
    beside_exe("postty.url", path, sizeof path);
    int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0600);   /* 0600: 他人に読ませない */
    if(fd >= 0) { dprintf(fd, "%s\n", url); close(fd); }

    printf(T("認証: PAM (login サービス)\n", "authentication: PAM (the login service)\n"));
    if(g_workers > 1)
        printf(T("ワーカー %d 個 (%d-%d)\n", "%d workers (%d-%d)\n"), g_workers, g_port, g_port + g_workers - 1);
    printf("open: %s\n", url);
    printf(T("      (%s にも控えてあります)\n", "      (also written to %s)\n"), path);
}

int main(int argc, char *argv[]) {
    (void)argc; (void)argv;
    setvbuf(stdout, NULL, _IOLBF, 0);
    signal(SIGCHLD, SIG_IGN);      /* 子をゾンビにしない（子側では既定に戻す） */
    signal(SIGPIPE, SIG_IGN);      /* 終了した PTY への write で落ちない */

    if(!read_env()) return 1;
    spawn_workers();
    /* 先に待ち受ける。announce が嘘にならない */
    if(srv_bind(g_host, g_port + g_index) != 0) {
        printf("Error! Can't listen to %s:%d, exit\n", g_host, g_port + g_index);
        return 1;
    }
    announce();
    event_base_dispatch(base);     /* ここから戻らない */
    return 0;
}

#endif
