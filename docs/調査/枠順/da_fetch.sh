#!/bin/sh
# JRA公式「データ分析」ページを取得（コミットしない）
cd /tmp/jra/da
for p in $(sed 's#\.html#/data.html#' /tmp/jra/g1list.txt) $(cat /tmp/jra/twlist.txt); do
  f=$(echo $p | tr '/' '_')
  [ -s "$f" ] || { curl -sS --max-time 30 "https://www.jra.go.jp$p" | iconv -f shift_jis -t utf-8 -c > "$f"; sleep 0.5; }
done
echo done
