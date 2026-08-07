#!/usr/bin/env bash
# shared-docs-tail が「自分の書き込みで鳴らない / 相手の書き込みで鳴る」かを見る。
#
# **一度サーバー任せにして誤発火した。** サーバーは「変わったか」しか判定できず、
# 返すのは常に全文書の一覧なので、受け取る側が差分を取らないと変更元を特定できない。
# ここは実際に tail を起動して、出た行を数える。
set -u

PORT=${PORT:-18801}
ROOT=$(mktemp -d)
OUT=$(mktemp)
TAIL=$(dirname "$0")/shared-docs-tail
SERVER=$(dirname "$0")/shared_docs_server.py
pass=0; fail=0
SRV=""; WATCH=""

cleanup() {
  [ -n "$WATCH" ] && kill "$WATCH" 2>/dev/null
  [ -n "$SRV" ] && kill "$SRV" 2>/dev/null
  rm -f "$OUT"
  find "$ROOT" -type f -delete 2>/dev/null
  rmdir "$ROOT" 2>/dev/null
}
trap cleanup EXIT

ok() { echo "  OK   $1"; pass=$((pass+1)); }
ng() { echo "  NG   $1"; echo "       $2"; fail=$((fail+1)); }

api="http://127.0.0.1:$PORT"
etag_of() { curl -sD - -o /dev/null --max-time 5 "$api/docs/$1" | grep -i '^etag:' | tr -d '\r' | awk '{print $2}'; }
write()   { curl -s -o /dev/null --max-time 5 -X PUT "$api/docs/$1" \
              -H "If-Match: $(etag_of "$1")" -H "X-Client: $2" --data-binary "$3"; }

printf 'A\n' > "$ROOT/a.md"
printf 'B\n' > "$ROOT/b.md"
printf 'C\n' > "$ROOT/c.md"

python3 "$SERVER" "$PORT" 127.0.0.1 "$ROOT" >/dev/null 2>&1 &
SRV=$!
for _ in $(seq 1 40); do
  curl -sf --max-time 1 "$api/docs" >/dev/null 2>&1 && break
  sleep 0.25
done

SHARED_DOCS_URL="$api" python3 "$TAIL" --me spark-832c > "$OUT" 2>&1 &
WATCH=$!
for _ in $(seq 1 40); do
  grep -q '監視開始' "$OUT" 2>/dev/null && break
  sleep 0.25
done
grep -q '監視開始' "$OUT" || { ng "tail が起動しない" "$(cat "$OUT")"; echo; echo "  通過 0 / 失敗 1"; exit 1; }

# --- 1. 自分が 2 回続けて書いても鳴らない ---
write a.md spark-832c '自分の書き込み 1'
sleep 1
write a.md spark-832c '自分の書き込み 2'
sleep 3
n=$(grep -c '^\[書き込み\]' "$OUT" || true)
[ "$n" = "0" ] && ok "自分の書き込みでは鳴らない（3 文書あっても）" \
               || ng "自分の書き込みで鳴った" "$(grep '^\[書き込み\]' "$OUT")"

# --- 2. 相手が書いたら鳴る。変わった文書だけが出る ---
write b.md rs-macbook-air-2022 '相手の書き込み'
sleep 3
line=$(grep '^\[書き込み\]' "$OUT" | tail -1)
if printf '%s' "$line" | grep -q 'rs-macbook-air-2022' && printf '%s' "$line" | grep -q 'b\.md'; then
  ok "相手の書き込みで鳴り、変わった文書だけが出る"
else
  ng "相手の書き込みが正しく出ない" "実際の行: ${line:-（なし）}"
fi

# --- 3. 触っていない文書は出ない ---
if printf '%s' "$line" | grep -q 'c\.md'; then
  ng "触っていない文書まで出た" "$line"
else
  ok "触っていない文書は出ない"
fi

# --- 4. 相手のあとに自分が書いても、相手ぶんだけが出る ---
before=$(grep -c '^\[書き込み\]' "$OUT" || true)
write c.md rs-macbook-air-2022 '相手が C を書いた'
sleep 1
write a.md spark-832c '自分が A を書いた'
sleep 3
after=$(grep -c '^\[書き込み\]' "$OUT" || true)
added=$((after - before))
newlines=$(grep '^\[書き込み\]' "$OUT" | tail -n "$added" 2>/dev/null)
if [ "$added" -ge 1 ] && ! printf '%s' "$newlines" | grep -q 'a\.md'; then
  ok "相手と自分が続けて書いたら、相手ぶんだけ出る"
else
  ng "自分の書き込みが混ざった" "増えた $added 行: $newlines"
fi

echo
echo "  通過 $pass / 失敗 $fail"
[ "$fail" -eq 0 ]
