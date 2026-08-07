#!/usr/bin/env bash
# 部分取得（?entries / ?bytes）と先頭挿入（/prepend）を確かめる。
#
# **大きくなった文書を全部読まずに済ませる**ための口。ログを溜めた文書が
# 118KB / 29 エントリまで育ち、最新 1 件を見るのに全部を往復させていた。
set -u

PORT=${PORT:-18802}
ROOT=$(mktemp -d)
SERVER=$(dirname "$0")/shared_docs_server.py
pass=0; fail=0
SRV=""

cleanup() {
  [ -n "$SRV" ] && kill "$SRV" 2>/dev/null
  find "$ROOT" -type f -delete 2>/dev/null
  rm -rf "$ROOT" 2>/dev/null
}
trap cleanup EXIT

ok() { echo "  OK   $1"; pass=$((pass+1)); }
ng() { echo "  NG   $1"; echo "       $2"; fail=$((fail+1)); }

api="http://127.0.0.1:$PORT"

cat > "$ROOT/log.md" <<'DOC'
# ログの見本

## ログ

### 2026-08-07 — 3 回目

三番目の中身。

### 2026-08-07 — 2 回目

二番目の中身。

### 2026-08-07 — 1 回目

一番目の中身。
DOC

python3 "$SERVER" "$PORT" 127.0.0.1 "$ROOT" >/dev/null 2>&1 &
SRV=$!
for _ in $(seq 1 40); do
  curl -sf --max-time 1 "$api/docs" >/dev/null 2>&1 && break
  sleep 0.25
done

# --- 1. entries=1 は最新 1 件だけ返す ---
body=$(curl -s --max-time 5 "$api/docs/log.md?entries=1")
if printf '%s' "$body" | grep -q '3 回目' && ! printf '%s' "$body" | grep -q '2 回目'; then
  ok "entries=1 で最新 1 件だけ返る"
else
  ng "entries=1 の切り出しが違う" "$(printf '%s' "$body" | head -6 | tr '\n' '/')"
fi

# --- 2. entries=2 は 2 件返る ---
body=$(curl -s --max-time 5 "$api/docs/log.md?entries=2")
if printf '%s' "$body" | grep -q '2 回目' && ! printf '%s' "$body" | grep -q '1 回目'; then
  ok "entries=2 で 2 件返る"
else
  ng "entries=2 の切り出しが違う" "$(printf '%s' "$body" | grep '^###' | tr '\n' '/')"
fi

# --- 3. 件数が足りなければ全部返す（エラーにしない） ---
body=$(curl -s --max-time 5 "$api/docs/log.md?entries=99")
if printf '%s' "$body" | grep -q '1 回目'; then
  ok "件数が足りなければ全部返る"
else
  ng "件数超過で中身が欠けた" "$(printf '%s' "$body" | grep -c '^###') 件"
fi

# --- 4. ETag は全文のもの。部分取得しても書き込みに使える ---
full_etag=$(curl -sD - -o /dev/null --max-time 5 "$api/docs/log.md" | grep -i '^etag:' | tr -d '\r' | awk '{print $2}')
part_etag=$(curl -sD - -o /dev/null --max-time 5 "$api/docs/log.md?entries=1" | grep -i '^etag:' | tr -d '\r' | awk '{print $2}')
if [ "$full_etag" = "$part_etag" ] && [ -n "$full_etag" ]; then
  ok "部分取得でも ETag は全文のもの"
else
  ng "部分取得の ETag が全文と違う" "全文 $full_etag / 部分 $part_etag"
fi

# --- 5. 切ったときは X-Truncated が付く ---
hdr=$(curl -sD - -o /dev/null --max-time 5 "$api/docs/log.md?entries=1")
if printf '%s' "$hdr" | grep -qi 'x-truncated: 1' && printf '%s' "$hdr" | grep -qi 'x-full-bytes'; then
  ok "切ったら X-Truncated と X-Full-Bytes が付く"
else
  ng "切ったのに印が無い" "$(printf '%s' "$hdr" | grep -i '^x-' | tr '\n' '/')"
fi

# --- 6. 切っていないときは印が付かない ---
hdr=$(curl -sD - -o /dev/null --max-time 5 "$api/docs/log.md?entries=99")
if printf '%s' "$hdr" | grep -qi 'x-truncated'; then
  ng "切っていないのに X-Truncated が付いた" "$(printf '%s' "$hdr" | grep -i '^x-' | tr '\n' '/')"
else
  ok "切っていなければ印は付かない"
fi

# --- 7. bytes= は文字の途中で切らない ---
body=$(curl -s --max-time 5 "$api/docs/log.md?bytes=20")
if printf '%s' "$body" | python3 -c 'import sys; sys.stdin.buffer.read().decode("utf-8"); print("ok")' >/dev/null 2>&1; then
  ok "bytes= で切っても壊れた文字が出ない"
else
  ng "bytes= が文字の途中で切った" "$(printf '%s' "$body" | head -c 40 | od -c | head -2)"
fi

# --- 8. prepend は指定した見出しの直後に入る ---
printf '### 2026-08-08 — 4 回目\n\n四番目の中身。\n\n' > "$ROOT/new.txt"
curl -s -o /dev/null --max-time 5 -X POST \
  "$api/docs/log.md/prepend?after=$(python3 -c 'import urllib.parse;print(urllib.parse.quote("## ログ"))')" \
  -H "X-Client: tester" --data-binary @"$ROOT/new.txt"
order=$(curl -s --max-time 5 "$api/docs/log.md" | grep '^###' | head -2 | tr '\n' '/')
if printf '%s' "$order" | grep -q '4 回目.*3 回目'; then
  ok "prepend が ## ログ の直後に入る"
else
  ng "prepend の位置が違う" "$order"
fi

# --- 9. prepend しても見出し自体は残る ---
if curl -s --max-time 5 "$api/docs/log.md" | grep -q '^## ログ'; then
  ok "見出しが消えていない"
else
  ng "見出しが消えた" "$(curl -s "$api/docs/log.md" | head -4 | tr '\n' '/')"
fi

# --- 10. after が見つからなければ文書の先頭に入る ---
printf '# 先頭に入るはず\n\n' > "$ROOT/top.txt"
curl -s -o /dev/null --max-time 5 -X POST \
  "$api/docs/log.md/prepend?after=%23%23%20ありません" \
  -H "X-Client: tester" --data-binary @"$ROOT/top.txt"
if [ "$(curl -s --max-time 5 "$api/docs/log.md" | head -1)" = "# 先頭に入るはず" ]; then
  ok "after が無ければ文書の先頭に入る"
else
  ng "after が無いときの位置が違う" "$(curl -s "$api/docs/log.md" | head -1)"
fi

# --- 11. prepend に If-Match を付けると、古い ETag では 412 ---
old=$(curl -sD - -o /dev/null --max-time 5 "$api/docs/log.md" | grep -i '^etag:' | tr -d '\r' | awk '{print $2}')
curl -s -o /dev/null --max-time 5 -X POST "$api/docs/log.md/prepend" \
  -H "X-Client: other" --data-binary "### 割り込み"$'\n'
code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 -X POST "$api/docs/log.md/prepend" \
  -H "If-Match: $old" -H "X-Client: tester" --data-binary "### 後から")
[ "$code" = "412" ] && ok "古い ETag の prepend は 412 で止まる" \
                    || ng "競合を検出できていない" "HTTP $code"

# --- 12. If-Match を付けなければ従来どおり通る ---
code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 -X POST "$api/docs/log.md/prepend" \
  -H "X-Client: tester" --data-binary "### If-Match なし")
[ "$code" = "200" ] && ok "If-Match なしなら素通しで足せる" \
                    || ng "If-Match なしで失敗した" "HTTP $code"

# --- 13. 節を切る見出しを混ぜたら警告が返る（拒否はしない） ---
printf '### 新しい記入\n\n## これは節を切る\n\n本文。\n' > "$ROOT/bad.txt"
res=$(curl -s --max-time 5 -X POST \
  "$api/docs/log.md/prepend?after=$(python3 -c 'import urllib.parse;print(urllib.parse.quote("## ログ"))')" \
  -H "X-Client: tester" --data-binary @"$ROOT/bad.txt")
if printf '%s' "$res" | grep -q 'warning' && printf '%s' "$res" | grep -q '節が切れます'; then
  ok "節を切る見出しに警告が返る"
else
  ng "警告が返らない" "$(printf '%s' "$res" | tr '\n' ' ' | head -c 160)"
fi

# --- 14. 深い見出しだけなら警告は出ない ---
printf '### ふつうの記入\n\n#### 小見出し\n\n本文。\n' > "$ROOT/good.txt"
res=$(curl -s --max-time 5 -X POST \
  "$api/docs/log.md/prepend?after=$(python3 -c 'import urllib.parse;print(urllib.parse.quote("## ログ"))')" \
  -H "X-Client: tester" --data-binary @"$ROOT/good.txt")
if printf '%s' "$res" | grep -q 'warning'; then
  ng "問題ないのに警告が出た" "$(printf '%s' "$res" | tr '\n' ' ' | head -c 160)"
else
  ok "深い見出しだけなら警告は出ない"
fi

# --- 15. コードブロックの中の見出しは数えない ---
printf '### 記入\n\n```\n## これはコード\n```\n\n本文。\n' > "$ROOT/fence.txt"
res=$(curl -s --max-time 5 -X POST \
  "$api/docs/log.md/prepend?after=$(python3 -c 'import urllib.parse;print(urllib.parse.quote("## ログ"))')" \
  -H "X-Client: tester" --data-binary @"$ROOT/fence.txt")
if printf '%s' "$res" | grep -q 'warning'; then
  ng "コードブロックの中を数えた" "$(printf '%s' "$res" | tr '\n' ' ' | head -c 160)"
else
  ok "コードブロックの中の見出しは数えない"
fi

echo
# --- after を忘れたときに気づけるか ---
# **実際にやった。** ログのエントリを after 無しで足したら、# 題名より前に入った
printf '# 試し\n\n## ログ\n\n### 既存\n本文\n' > "$ROOT/place-src.md"
curl -s --max-time 15 -X PUT "$api/docs/place-test.md" --data-binary @"$ROOT/place-src.md" \
  -H 'Content-Type: text/markdown' >/dev/null
printf '### 新しい\n中身\n' > "$ROOT/entry.md"

w=$(curl -s --max-time 15 -X POST "$api/docs/place-test.md/prepend" \
  --data-binary @"$ROOT/entry.md" -H 'Content-Type: text/markdown' \
  | python3 -c 'import sys,json;print("warning" in json.load(sys.stdin))')
[ "$w" = "True" ] && ok "after 無しで ### を足すと警告が出る" \
                  || ng "警告が出ない" "先頭に入っても気づけない"

w=$(curl -s --max-time 15 -X POST "$api/docs/place-test.md/prepend?after=%23%23%20%E3%83%AD%E3%82%B0" \
  --data-binary @"$ROOT/entry.md" -H 'Content-Type: text/markdown' \
  | python3 -c 'import sys,json;print("warning" in json.load(sys.stdin))')
[ "$w" = "False" ] && ok "after を付ければ警告は出ない" || ng "正しい使い方で警告が出る" "塞ぎすぎ"

echo "  通過 $pass / 失敗 $fail"
[ "$fail" -eq 0 ]
