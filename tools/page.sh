#!/bin/sh
# ページを作る: web/index.html に css と js を差し込んで 1 枚にし（build/page.html）、C の文字列
# HTML_MSG にする（build/page.h）。このフォルダで  sh tools/page.sh  （Linux では make が呼ぶ。
# Monocs の make は規則のコマンドを動かさないので、make の前に打つ）
#
# 行末の \n を落とさないこと。落とすと配信される HTML が 1 行になり、
#   ・JS の // コメントが以降を全部飲む
#   ・文の途中で折り返した行が単語ごと繋がる（"to" + "upload" → "toupload"）
# という、原本を見ても気づけない壊れ方をする
mkdir -p build &&
awk -v dir=web -f tools/bundle.awk web/index.html > build/page.html.tmp &&
{
    printf '%s\n' '/* web/ から自動生成。編集しないこと */' '#define HTML_MSG "\xEF\xBB\xBF" \' &&
    sed -e 's/\\/\\\\/g' -e 's/"/\\"/g' -e 's/^/"/' -e 's/$/\\n" \\/' build/page.html.tmp &&
    printf '%s\n' '""'
} > build/page.h.tmp &&
mv build/page.html.tmp build/page.html && mv build/page.h.tmp build/page.h
