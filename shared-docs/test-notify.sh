#!/usr/bin/env bash
# shared-docs-notify の鳴り分けと生存記録のテスト。
#
# **`.meta` を手で置いて読む側だけ試す確認は、ここではしない。**
# それで「両方向を確かめた」と報告し、書く側が名乗りを一度も送っていないことに
# 気づけなかった（2026-08-08、[[verified-the-reader-not-the-writer]]）。
# ここでは監視の入力（ファイルの mtime と .meta）を作り、**監視の出力と
# 状態ファイルの両方**を見る。
#
# 見るもの:
#   通知      鳴るべきときだけ鳴るか
#   状態      黙ったときに「見た上で黙った」と残るか（黙ると死んでいるの区別）
#             通知が無い間も at が進むか（生存）
#             止まっている間の書き込みを再起動後に拾うか
#
# 使い方: ./test-notify.sh
set -uo pipefail

BIN="$(cd "$(dirname "$0")" && pwd)/shared-docs-notify"
T=$(mktemp -d)
trap 'rm -f "$T"/.meta/* "$T"/palmier-mcp/* "$T"/*.log "$T"/state.json 2>/dev/null
      rmdir "$T"/.meta "$T"/palmier-mcp "$T" 2>/dev/null' EXIT
PASS=0; FAIL=0

mkdir -p "$T/.meta" "$T/palmier-mcp"
printf 'a\n' > "$T/palmier-mcp/STATUS.md"
printf 'a\n' > "$T/palmier-mcp/GUIDE.md"

export SHARED_DOCS_ROOT="$T" SHARED_DOCS_STATE="$T/state.json" \
       SHARED_DOCS_INTERVAL=1 SHARED_DOCS_ME=me-host

by() { printf '{"by":"%s","at":1}' "$1" > "$T/.meta/palmier-mcp__STATUS.md.json"; }
write() { printf '%s\n' "$1" >> "$T/palmier-mcp/STATUS.md"; }
ok()   { PASS=$((PASS+1)); printf '  ok   %s\n' "$1"; }
ng()   { FAIL=$((FAIL+1)); printf '  FAIL %s — %s\n' "$1" "$2"; }

by me-host
rm -f "$T/state.json"

echo "== 稼働中 =="
python3 "$BIN" > "$T/run.log" 2>&1 &
P=$!
sleep 2

write b                                     # 自分の書き込み
sleep 3
n=$(wc -l < "$T/run.log")
[ "$n" -eq 0 ] && ok "自分の書き込みでは鳴らない" \
                || ng "自分の書き込みでは鳴らない" "$n 行出た"

# **黙ったことと、見ていないことは違う。** 記録が残っているかを見る
got=$(jq -r '.seen["palmier-mcp/STATUS.md"] | "\(.by)/\(.notified)"' "$T/state.json" 2>/dev/null)
[ "$got" = "me-host/false" ] && ok "黙ったときも「見た上で黙った」と残る" \
                             || ng "黙ったときも「見た上で黙った」と残る" "seen=$got"

by other-host
write c                                     # 相手の書き込み
sleep 3
[ "$(wc -l < "$T/run.log")" -eq 1 ] && ok "相手の書き込みでは鳴る" \
                                    || ng "相手の書き込みでは鳴る" "$(wc -l < "$T/run.log") 行"

by me-host
write d                                     # 続けて自分の書き込み
sleep 3
[ "$(wc -l < "$T/run.log")" -eq 1 ] && ok "鳴った直後の自分の書き込みでは増えない" \
                                    || ng "鳴った直後の自分の書き込みでは増えない" "$(wc -l < "$T/run.log") 行"

# **通知が無い間も生きていると言えるか。** ここが「黙る」と「死んでいる」の分かれ目
a1=$(jq -r .at "$T/state.json"); sleep 3; a2=$(jq -r .at "$T/state.json")
awk -v a="$a1" -v b="$a2" 'BEGIN{exit !(b>a)}' \
  && ok "通知が無い間も見回りの時刻が進む（生存）" \
  || ng "通知が無い間も見回りの時刻が進む（生存）" "$a1 → $a2"

kill "$P" 2>/dev/null; wait "$P" 2>/dev/null

echo "== 止まっている間 =="
by other-host
write e                                     # 監視が止まっている最中の書き込み
python3 "$BIN" > "$T/run2.log" 2>&1 &
P=$!
sleep 3
kill "$P" 2>/dev/null; wait "$P" 2>/dev/null
[ -s "$T/run2.log" ] && ok "止まっている間の相手の書き込みを再起動後に拾う" \
                     || ng "止まっている間の相手の書き込みを再起動後に拾う" "何も出なかった"

# 状態が無いところから始めたときは、そのときの値で始める（過去は追わない）
rm -f "$T/state.json"
by other-host
python3 "$BIN" > "$T/run3.log" 2>&1 &
P=$!
sleep 3
kill "$P" 2>/dev/null; wait "$P" 2>/dev/null
[ ! -s "$T/run3.log" ] && ok "状態が無ければ現在値から始める（過去を鳴らさない）" \
                       || ng "状態が無ければ現在値から始める（過去を鳴らさない）" "$(cat "$T/run3.log")"

echo
echo "  通った $PASS / 落ちた $FAIL"
[ "$FAIL" -eq 0 ]
