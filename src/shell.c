/* シェルを起こす・畳む（Linux）。PTY の先で bash を動かす。セッションの側（term.c）が見るのは
   返した fd だけ。Monocs では代わりに shell_monocs.c を使う */
#ifndef __MONOCS__
#include "wt.h"
#include <pty.h>
#include <signal.h>
#include <fcntl.h>
#include <sys/ioctl.h>

/* 子プロセスの側。ログインシェルに置き換わり、戻らない */
static void shell_exec(void) {
    /* 親は SIGCHLD を無視しているが、それは exec を越えて受け継がれ、
       シェルの子（apt など）の waitpid が ECHILD で壊れる。既定に戻す */
    signal(SIGCHLD, SIG_DFL);
    /* bash --login はログイン用の設定を読むだけで chdir はしない。
       放っておくとサーバーの作業ディレクトリを引き継いでしまう */
    if(chdir(home_dir()) != 0) chdir("/");
    setenv("TERM", "xterm-256color", 1);
    /* OSC 8 のリンクを出してよいと知らせる。Claude Code などが使う
       supports-hyperlinks は TERM_PROGRAM で端末を名指しで見分けるので、
       xterm-256color だけでは「非対応」と判じてリンクを出さない。
       受けるのは web/js/links.js の openLink */
    setenv("FORCE_HYPERLINK", "1", 1);
    /* bash -c に渡すスクリプト。上から順に:
       1. MOTD。pam_motd が出すもので、コンソールと SSH のログインでしか
          通らない。/run/motd.dynamic は SSH ログイン時にしか再生成されない
          キャッシュなので、update-motd.d があればその場で作り直す
       2. ファイラーを端末から開くコマンド。OSC 9993 にパスを載せて吐くだけで、
          受けるのは web/js/filer.js の registerOscHandler。キーを潰さずに済み、
          シェルの現在地をそのまま渡せる。パスはここで絶対パスに直す
          （無効なら端末側にエラーを出して終わる）。export -f しておくと
          exec した先の bash にも引き継がれる
       3. ログインシェルに置き換わる */
    char script[1024];
    snprintf(script, sizeof script,
          "if [ -d /etc/update-motd.d ]; then run-parts /etc/update-motd.d 2>/dev/null;"
          "else cat /run/motd.dynamic 2>/dev/null; fi;"
          "cat /etc/motd 2>/dev/null;"
          "%s(){ local d;"
          " d=$(cd -- \"${1:-.}\" 2>/dev/null && pwd) ||"
          " { echo \"%s: ${1:-.}: no such directory\" >&2; return 1; };"
          " printf '\\033]9993;%%s\\007' \"$d\"; };"
          "export -f %s;"
          "exec bash --login", g_files, g_files, g_files);
    execl("/bin/bash", "bash", "-c", script, NULL);
    _exit(1);
}

int shell_open(pid_t *pid) {
    struct winsize ws = { .ws_row = 24, .ws_col = 80 };
    int pty;
    *pid = forkpty(&pty, NULL, NULL, &ws);
    if(*pid < 0) return -1;
    if(*pid == 0) shell_exec();
    /* forkpty は CLOEXEC を付けてくれない。付けないと、このあと起きる別の
       セッションのシェルがこの PTY を握ったままになる —— こちらが閉じても
       端末が消えず、fd と PTY が溜まっていく */
    fcntl(pty, F_SETFD, FD_CLOEXEC);
    evutil_make_socket_nonblocking(pty);
    return pty;
}

/* 閉じるだけでも、ふつうはカーネルがシェルへ SIGHUP を送る。ただし PTY の写しを誰かが握って
   いると届かない（fork してから exec するまでの子など）ので、自分でも送る */
void shell_close(int pty, pid_t pid) {
    close(pty);
    kill(pid, SIGHUP);
}

void shell_resize(int pty, pid_t pid, int rows, int cols) {
    (void)pid;
    struct winsize ws = { .ws_row = (unsigned short)rows, .ws_col = (unsigned short)cols };
    ioctl(pty, TIOCSWINSZ, &ws);
}

#endif
