/* 試験用の PAM。パスワードが "ok" なら通す。サーバーに LD_PRELOAD で被せる（spawn.py の
   fake_pam）—— 本物のログインを、本物のパスワードなしで通すため。サーバーの側に試験用の
   抜け道は作らない */
#include <security/pam_appl.h>
#include <stdlib.h>
#include <string.h>

static const struct pam_conv *cv;

int pam_start(const char *service, const char *user, const struct pam_conv *c, pam_handle_t **h) {
    (void)service; (void)user;
    cv = c; *h = NULL;
    return PAM_SUCCESS;
}
int pam_authenticate(pam_handle_t *h, int flags) {
    (void)h; (void)flags;
    struct pam_message m = { PAM_PROMPT_ECHO_OFF, "Password: " };
    const struct pam_message *mp = &m;
    struct pam_response *r = NULL;
    if(cv->conv(1, &mp, &r, cv->appdata_ptr) != PAM_SUCCESS) return PAM_CONV_ERR;
    int ok = strcmp(r->resp, "ok") == 0;
    free(r->resp); free(r);
    return ok ? PAM_SUCCESS : PAM_AUTH_ERR;
}
int pam_acct_mgmt(pam_handle_t *h, int flags) { (void)h; (void)flags; return PAM_SUCCESS; }
int pam_end(pam_handle_t *h, int status) { (void)h; (void)status; return PAM_SUCCESS; }
