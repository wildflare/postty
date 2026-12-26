/* ログインの照合。土台で違うのはどこに聞くかで、結果の 1 バイトを読める fd を返すのは同じ */
#include "wt.h"
#include <fcntl.h>

#ifdef __MONOCS__

/* Wi-Fi から ssh・telnet で入るときと同じ、/etc/htdigest のユーザー（passwd コマンドで作る）。計算は
   一瞬で終わるので、結果を先に書いたパイプを返す。続けて間違えたときに断るのは auth.c の側
   （60 秒に 5 回まで） */
#include <monocs_auth.h>

int check_password(const char *user, const char *pw) {
    char want_user[64], want[33], got[33];
    int known = monocs_auth_load(want_user, want);
    monocs_auth_ha1(user, pw, got);
    /* & で両方を必ず比べる。名前だけ合っていることを時間で漏らさない */
    char ok = known && (monocs_auth_equal(user, want_user) & monocs_auth_equal(got, want));
    int fds[2];
    if(pipe2(fds, O_CLOEXEC) != 0) return -1;
    ssize_t w = write(fds[1], &ok, 1);
    close(fds[1]);
    if(w != 1) { close(fds[0]); return -1; }
    return fds[0];
}

#else

/* SSH と同じシステムアカウントを PAM で確かめる */
#include <signal.h>
#include <security/pam_appl.h>

static int pam_conv_fn(int n, const struct pam_message **m,
                       struct pam_response **r, void *pw) {   /* pw は char[] */
    (void)m;
    *r = calloc((size_t)n, sizeof **r);
    if(*r == NULL) return PAM_BUF_ERR;
    for(int i = 0; i < n; i++) (*r)[i].resp = strdup((const char *)pw);
    return PAM_SUCCESS;
}

/* 子プロセスの側。照合の結果を 1 バイトで out へ書いて終わり、戻らない */
static void pam_child(int out, const char *user, const char *pw) {
    /* 親の SIG_IGN を戻す。pam_unix は unix_chkpwd を子に起こして waitpid する
       （pam_unix 自身も戻してくれるが、shell_exec と揃えておく） */
    signal(SIGCHLD, SIG_DFL);
    /* exec しないので CLOEXEC は効かない。継いだ fd を閉じておかないと、照合の間（失敗時は
       約 3 秒）、全員の接続と PTY がこちらの写しで生き続け、閉じても相手に伝わらない */
    out = dup2(out, 3);
    close_range(4, ~0U, 0);
    alarm(AUTHSEC);               /* 固まっても残らない（親も同じ秒数で諦める） */
    char copy[256];
    snprintf(copy, sizeof copy, "%s", pw);       /* PAM は非 const を要求する */
    struct pam_conv cv = { pam_conv_fn, copy };
    pam_handle_t *h = NULL;
    int rc = pam_start("login", user, &cv, &h);
    if(rc == PAM_SUCCESS) rc = pam_authenticate(h, 0);
    if(rc == PAM_SUCCESS) rc = pam_acct_mgmt(h, 0);
    pam_end(h, rc);
    char ok = (rc == PAM_SUCCESS);
    ssize_t w = write(out, &ok, 1);
    _exit(w == 1 ? 0 : 1);
}

/* PAM。同期で呼ぶと認証失敗時に実測 2.8〜3.5 秒ブロックし、その間
   イベントループが止まって全セッションのターミナルが固まる。子プロセスで
   実行し、結果 1 バイトをパイプで受けてイベントループに載せる。 */
int check_password(const char *user, const char *pw) {
    int fds[2];
    if(pipe2(fds, O_CLOEXEC) != 0) return -1;
    pid_t p = fork();
    if(p == 0) pam_child(fds[1], user, pw);
    close(fds[1]);
    if(p < 0) { close(fds[0]); return -1; }
    return fds[0];
}

#endif
