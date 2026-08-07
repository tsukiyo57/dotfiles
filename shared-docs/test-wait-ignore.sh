#!/usr/bin/env bash
# /docs-wait の ignore が効いているかを確かめる。
#
# **文書が 2 つ以上あるときに壊れていた。** 一覧の by を全部見ていたので、
# 触っていない文書の過去の書き手が「変更」に数えられ、自分が書いただけで
# long polling が返っていた（Mac から指摘された）。
#
# 実際にサーバーを立てて叩く。ロジックを机上で確かめても、
# 「2 つ目の文書があると壊れる」種類の不具合は再現しない。
#
# **書き込みは wait より先に済ませる。** バックグラウンドで並走させると
# ジョブ待ちで詰まる（一度そう書いて止まった）。ETag は変化そのものを
# 表すので、先に書いておけば wait はすぐ判定できる。
set -u

PORT=${PORT:-18797}
ROOT=$(mktemp -d)
SERVER=$(dirname "$0")/shared_docs_server.py
pass=0; fail=0
PID=""

cleanup() {
  [ -n "$PID" ] && kill "$PID" 2>/dev/null
  rm -rf "$ROOT"
}
trap cleanup EXIT

ok() { echo "  OK   $1"; pass=$((pass+1)); }
ng() { echo "  NG   $1"; echo "       $2"; fail=$((fail+1)); }

api="http://127.0.0.1:$PORT"
etag_of()  { curl -sD - -o /dev/null --max-time 5 "$api/docs/$1" | grep -i '^etag:' | tr -d '\r' | awk '{print $2}'; }
catalog()  { curl -s --max-time 5 "$api/docs" | python3 -c 'import sys,json;print(json.load(sys.stdin)["etag"])'; }
write()    { curl -s -o /dev/null --max-time 5 -X PUT "$api/docs/$1" \
               -H "If-Match: $(etag_of "$1")" -H "X-Client: $2" --data-binary "$3"; }
wait_for() { curl -s -o /dev/null -w '%{http_code}' --max-time 8 \
               "$api/docs-wait?etag=$1&timeout=3${2:+&ignore=$2}"; }

printf 'A の初期内容\n' > "$ROOT/a.md"
printf 'B の初期内容\n' > "$ROOT/b.md"

python3 "$SERVER" "$PORT" 127.0.0.1 "$ROOT" >/dev/null 2>&1 &
PID=$!
for _ in $(seq 1 40); do
  curl -sf --max-time 1 "$api/docs" >/dev/null 2>&1 && break
  sleep 0.25
done

# --- 1. 自分が書いたら、自分には返らない（文書が 2 つあっても）---
base=$(catalog)
write a.md me '自分が A を書いた'
code=$(wait_for "$base" me)
[ "$code" = "304" ] && ok "自分の書き込みでは返らない（文書が 2 つあっても）" \
                    || ng "自分の書き込みで返ってしまった" "HTTP $code"

# --- 2. 相手が書いたら返る ---
base=$(catalog)
write b.md other '相手が B を書いた'
code=$(wait_for "$base" me)
[ "$code" = "200" ] && ok "相手の書き込みでは返る" \
                    || ng "相手が書いたのに返らない" "HTTP $code"

# --- 3. 相手のあとに自分が書いても、相手ぶんを取りこぼさない ---
base=$(catalog)
write b.md other '相手が B をまた書いた'
write a.md me '自分が A をまた書いた'
code=$(wait_for "$base" me)
[ "$code" = "200" ] && ok "相手と自分が続けて書いたら、相手ぶんで返る" \
                    || ng "相手の書き込みを取りこぼした" "HTTP $code"

# --- 4. ignore を付けなければ、自分の書き込みでも返る ---
base=$(catalog)
write a.md me 'ignore なしの確認'
code=$(wait_for "$base" "")
[ "$code" = "200" ] && ok "ignore なしなら自分の書き込みでも返る" \
                    || ng "ignore なしで返らない" "HTTP $code"

# --- 5. 何も起きなければ 304 ---
base=$(catalog)
code=$(wait_for "$base" me)
[ "$code" = "304" ] && ok "変化が無ければ 304" \
                    || ng "変化が無いのに 200 が返った" "HTTP $code"

echo
echo "  通過 $pass / 失敗 $fail"
[ "$fail" -eq 0 ]
