#!/usr/bin/env bash
# Per-test CI evidence for the `test` job of postfiatl1v2 at the PR #917 head, base and main: the job-level
# status/conclusion lines from the committed check-run records (logs/out/checks-<sha>.json), the lines for one named
# Rust test from each job's GitHub Actions log, and the PR diff file list (with a count of *.rs files).
# Usage: GH_TOKEN=... ci-test-lines.sh <postfiatl1v2 clone> <scratch dir>
#   GitHub serves job logs only to authenticated callers (anonymous GET returns 403); any token with public read works.
#   <scratch dir> new or empty dir; receives the downloaded job logs (not published, sha256 printed).
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8

TEST=concurrent_unrelated_issuers_never_receive_each_others_receipt
HEAD=b2ecdc7eea459f160d63d2613bf5a8c2c7fbc6c2
BASE=92479fca1eb020d0905900b002ed02da64ea7578
MAIN=b722f82c7d06a129113a1abfabc52b151c3fbfac
API=https://api.github.com/repos/postfiatorg/postfiatl1v2
HERE=$(cd "$(dirname "$0")" && pwd)

[ $# -eq 2 ] || { echo "usage: GH_TOKEN=... $0 <postfiatl1v2 clone> <scratch dir>" >&2; exit 2; }
[ -n "${GH_TOKEN:-}" ] || { echo "GH_TOKEN not set" >&2; exit 2; }
for tool in git curl jq grep sha256sum; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
REPO=$(cd "$1" && pwd) || exit 2
mkdir -p "$2" && SCR=$(cd "$2" && pwd) || exit 2
[ -z "$(ls -A "$SCR")" ] || { echo "not empty: $SCR" >&2; exit 2; }

fails=0
check() { # <0|1> <text>
  if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi
}

echo "## 1. PR diff file list (git diff --name-only BASE HEAD)"
for c in "$HEAD" "$BASE" "$MAIN"; do
  git -C "$REPO" cat-file -e "$c^{commit}" 2>/dev/null || git -C "$REPO" fetch -q origin "$c"
done
files=$(git -C "$REPO" diff --name-only "$BASE" "$HEAD")
while IFS= read -r f; do echo "  $f"; done <<<"$files"
nrs=$(echo "$files" | grep -c '\.rs$')
echo "files=$(echo "$files" | grep -c .) rust_files=$nrs"
check "$([ "$nrs" -eq 0 ] && echo 0 || echo 1)" "PR diff BASE..HEAD changes 0 Rust files"
git -C "$REPO" diff --quiet "$BASE" "$HEAD" -- crates Cargo.toml Cargo.lock
check $? "crates/, Cargo.toml, Cargo.lock identical at BASE and HEAD"

n=0
for pair in "head:$HEAD:failure" "base:$BASE:success" "main:$MAIN:success"; do
  n=$((n + 1))
  IFS=: read -r label sha want <<<"$pair"
  json="logs/out/checks-$sha.json"
  echo
  echo "## $((n + 1)). $label $sha"
  id=$(jq -r '.check_runs[] | select(.name == "test") | .id' "$HERE/$json")
  echo "check-run record $json (line-numbered):"
  start=$(grep -n "\"id\": $id," "$HERE/$json" | head -1 | cut -d: -f1)
  awk -v s="$start" 'NR >= s && NR <= s + 9 && /"(id|name|head_sha|html_url|status|conclusion)"/ {print "  " NR ": " $0}' \
    "$HERE/$json"
  got=$(jq -r --argjson id "$id" '.check_runs[] | select(.id == $id) | .status + "/" + .conclusion' "$HERE/$json")
  check "$([ "$got" = "completed/$want" ] && echo 0 || echo 1)" "$label job test ($id) status/conclusion = $got (expected completed/$want)"

  log="$SCR/job-$id.txt"
  code=$(curl -sSL -H "Authorization: Bearer $GH_TOKEN" -o "$log" -w '%{http_code}' "$API/actions/jobs/$id/logs")
  check "$([ "$code" = 200 ] && echo 0 || echo 1)" "$label job log $API/actions/jobs/$id/logs HTTP $code"
  echo "job log sha256 $(sha256sum <"$log" | cut -d' ' -f1) lines $(wc -l <"$log")"
  echo "job log lines naming $TEST (line-numbered):"
  grep -an "$TEST" "$log" | cut -c1-240 | sed 's/^/  /'
  echo "job log 'test result:' line for the test binary holding $TEST:"
  verdict=$(grep -a "test $TEST \.\.\. " "$log" | sed 's/.* \.\.\. //' | tr -d '\r')
  rl=$(grep -an "test $TEST \.\.\. " "$log" | head -1 | cut -d: -f1)
  grep -an "test result:" "$log" | awk -F: -v r="$rl" '$1 > r' | head -1 | cut -c1-200 | sed 's/^/  /'
  if [ "$want" = failure ]; then expect=FAILED; else expect=ok; fi
  check "$([ "$verdict" = "$expect" ] && echo 0 || echo 1)" "$label '$TEST ... $verdict' (expected $expect)"
  if [ "$want" = failure ]; then
    echo "failure block (line-numbered):"
    fl=$(grep -an -- "---- $TEST stdout ----" "$log" | cut -d: -f1)
    sed -n "$fl,$((fl + 6))p" "$log" | cut -c1-240 | awk -v s="$fl" '{print "  " s + NR - 1 ": " $0}'
  fi
done

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
