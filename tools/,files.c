/* ,files [フォルダ]: ブラウザの端末に、重なるファイラーを開く（postty）。Linux ではシェルに植える
   関数だが、Monocs のシェルは立て直さないので、PATH に置くコマンドにしてある。
   場所を絶対パスにして OSC 9993 で吐くだけで、受けるのは web/js/filer.js */
#include <errno.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

int main(int argc, char **argv) {
    const char *dir = argc > 1 ? argv[1] : ".";
    char path[PATH_MAX];
    struct stat st;
    if(argc > 2) { fprintf(stderr, "usage: ,files [DIR]\n"); return 2; }
    if(realpath(dir, path) == NULL || stat(path, &st) != 0 || !S_ISDIR(st.st_mode)) {
        fprintf(stderr, ",files: %s: no such directory\n", dir);
        return 1;
    }
    printf("\033]9993;%s\007", path);
    return 0;
}
