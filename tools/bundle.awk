# web/index.html の `@include <パス>` の行を、そのファイルの中身に置き換える。
# 使い方: awk -v dir=web -f tools/bundle.awk web/index.html > build/page.html
# 読めないファイルがあれば失敗させる（黙って抜けたページを配らない）。
$2 == "@include" {
    path = dir "/" $3
    while((got = (getline line < path)) > 0) print line
    if(got < 0) { print "bundle: " path " が読めない" > "/dev/stderr"; exit 1 }
    close(path)
    next
}
{ print }
