#!/usr/bin/env bash
# Read-only re-derivation of postfiatorg/postfiatl1v2 PR #968's benchmark claims: the evidence document
# docs/evidence/cobalt-v2-main-e066ca43-2026-12-31.md and the PR body, against the 4 after-run JSON files at the card
# head 53d416a4 and the 4 pinned before-run JSON files (benchmarks/cobalt-v2-load-2026-12-30/) at the card base
# e066ca43. Nothing is built, re-run or re-timed; no node, host, key or wallet is touched.
# Steps: 1 pins.sh | 2 export the inputs from the pins into scratch, sha256 against the pinned values |
#        3 rederive.py claims (-> <scratch>/claims.tsv, compared with the committed claims.tsv when present) |
#        4 rederive.py controls (altered JSON, wrong figures, verdict edits) | 5 pytest suite.
# Usage: review-run.sh <postfiatl1v2 clone> <scratch dir (new or empty)>
# Network: git fetch / ls-remote of the public repo and the read-only `gh pr view` in pins.sh.
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8 PYTHONDONTWRITEBYTECODE=1

HEAD=53d416a4fa0d93cac61e2514d16862aac6445642
BASE=e066ca43528ac9e77a64a7e3576026af0212b0f9
AFTER=benchmarks/cobalt-v2-main-e066ca43-2026-12-31
BEFORE=benchmarks/cobalt-v2-load-2026-12-30
DOC=docs/evidence/cobalt-v2-main-e066ca43-2026-12-31.md
WIRE=crates/consensus_cobalt/src/v2/wire.rs
SCEN="off_20tps full_pruned_50_amend_20tps full_pruned_100_amend_20tps fault_max_flood_confirmed_20tps"
HERE=$(cd "$(dirname "$0")" && pwd)

[ $# -eq 2 ] || { echo "usage: $0 <postfiatl1v2 clone> <scratch dir>" >&2; exit 2; }
for tool in git gh python3 sha256sum cmp awk grep sed; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
python3 -c 'import pytest' 2>/dev/null || { echo "missing tool: python3 pytest" >&2; exit 2; }
REPO=$(cd "$1" && pwd) || exit 2
mkdir -p "$2" && SCR=$(cd "$2" && pwd) || exit 2
[ -z "$(ls -A "$SCR")" ] || { echo "not empty: $SCR" >&2; exit 2; }

fails=0
check() { # <0|1> <text>
  if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi
}
step() { echo; echo "## $*"; }
red() { sed "s|$SCR|<scratch>|g; s|$HERE|<bundle>|g; s|$REPO|<l1v2>|g; s|$HOME|<home>|g"; }
# run <label> <cmd...>: echo the command (redacted), run it, show its output (redacted), CHECK its own exit code
run() {
  local label=$1 rc; shift
  echo "\$ $*" | red
  "$@" > "$SCR/out.txt" 2>&1; rc=$?
  red < "$SCR/out.txt"
  check "$rc" "$label exit 0 (rc=$rc)"
  return "$rc"
}
# export <rev> <path> <dest> <pinned sha256>
export_pinned() {
  git -C "$REPO" show "$1:$2" > "$3"
  local got; got=$(sha256sum "$3" | cut -c1-64)
  echo "$got  $2 @ ${1:0:8}"
  [ "$got" = "$4" ]; check $? "${2##*/} @ ${1:0:8} sha256 = pinned"
}

echo "pr968 benchmark claim re-derivation run - $(date -u +%FT%TZ)"
echo "card head $HEAD base $BASE"
echo "host: $(python3 --version 2>&1) | pytest $(python3 -c 'import pytest; print(pytest.__version__)') | $(git --version)"
for f in pins.sh rederive.py tests/test_pr968.py data/pr968-body.md data/pr968-body.meta; do
  echo "bundle: $(sha256sum "$HERE/$f" | cut -c1-64)  $f"
done

step "1. pins (pins.sh)"
run "pins.sh" bash "$HERE/pins.sh" "$REPO"

step "2. export the inputs from the pins (after JSON + document at head, before JSON + wire.rs at base)"
mkdir -p "$SCR/after" "$SCR/before"
while read -r s a b; do
  export_pinned "$HEAD" "$AFTER/$s.json" "$SCR/after/$s.json" "$a"
  export_pinned "$BASE" "$BEFORE/$s.json" "$SCR/before/$s.json" "$b"
done <<'EOF'
off_20tps 2ea9a89a3dcca27902885bef047c4f31a52847466d409338051e966a125eeff4 73f7dfe2b2daec67cd7ddea53ae361870f6d40be55779eadf812cf85579dc9cb
full_pruned_50_amend_20tps dc0beb6ee377413333abc99cd66e409f09ca8e30c88441c0a95aa6ff951c043d 49f29636152e8077d9764f30a11ec4d3e7c7aa41f2f9a479908708bedf8c42df
full_pruned_100_amend_20tps a743965796986c8829b734dd7bfe483c39f84c6957717a6666b3469e70b1a2f7 75ef6ec88dafc76ea98e5daf678676c0320e207547c16e97bff49e8f01424cf3
fault_max_flood_confirmed_20tps da45afffe30591d3e59a359a2c728d19cd0f7c4bd1648b53fde4c9ee5a87ebc2 c67d4300d5b37045bc7438b99184d1d85c8fbbef8f983fcd19410bdf678affb0
EOF
n=$(find "$SCR/after" "$SCR/before" -name '*.json' | wc -l)
[ "$n" -eq 8 ]; check $? "8 JSON inputs exported ($n): $SCEN"
export_pinned "$HEAD" "$DOC" "$SCR/doc.md" c4a241534f465861f416b96a2ca06e114ac8f2d82624de8f1ceae5c98f034da9
export_pinned "$BASE" "$WIRE" "$SCR/wire.rs" "$(git -C "$REPO" show "$BASE:$WIRE" | sha256sum | cut -c1-64)"
grep -n 'pub const MAX_CHECK_BYTES' "$SCR/wire.rs"
got=$(awk '/^sha256: /{print $2}' "$HERE/data/pr968-body.meta")
[ "$(sha256sum "$HERE/data/pr968-body.md" | cut -c1-64)" = "$got" ]
check $? "data/pr968-body.md sha256 = data/pr968-body.meta ($got)"
grep -E '^(updated_at|head): ' "$HERE/data/pr968-body.meta"

step "3. claim table (rederive.py claims)"
run "rederive.py claims" python3 -I -B "$HERE/rederive.py" claims "$SCR/after" "$SCR/before" "$SCR/doc.md" \
  "$HERE/data/pr968-body.md" "$SCR/wire.rs" "$SCR/claims.tsv"
grep -Ex 'COUNTS all  total=[0-9]+ MATCH=[0-9]+ MISMATCH=[0-9]+ UNVERIFIABLE=[0-9]+' "$SCR/out.txt" > /dev/null
check $? "rederive.py printed the all-sources COUNTS line"
rows=$(($(wc -l < "$SCR/claims.tsv") - 1))
echo "claims.tsv: $rows rows, sha256 $(sha256sum "$SCR/claims.tsv" | cut -c1-64)"
echo "classes counted from claims.tsv column 9 (all / doc / body):"
awk -F'\t' 'NR > 1 {n[$9]++; m[$2 " " $9]++} END {for (k in n) print "  all  " k, n[k]; for (k in m) print "  " k, m[k]}' \
  "$SCR/claims.tsv" | sort
bad=$(awk -F'\t' 'NR > 1 && $9 == "MISMATCH" && ($3 !~ /^[0-9]+$/ || $8 == "-" || $10 == "-")' "$SCR/claims.tsv" | wc -l)
[ "$bad" -eq 0 ]; check $? "every MISMATCH row has a line number, a JSON path and a note ($bad without)"
bad=$(awk -F'\t' 'NR > 1 && $9 == "UNVERIFIABLE" && $10 == "-"' "$SCR/claims.tsv" | wc -l)
[ "$bad" -eq 0 ]; check $? "every UNVERIFIABLE row says why ($bad without)"
if [ -f "$HERE/claims.tsv" ]; then
  cmp "$SCR/claims.tsv" "$HERE/claims.tsv"; check $? "re-derived claims.tsv is byte-identical to the committed claims.tsv"
else
  echo "NOTE no committed claims.tsv in the bundle yet (nothing to compare)"
fi

step "4. controls (rederive.py controls): altered JSON, wrong figures, verdict edits, classifier"
run "rederive.py controls" python3 -I -B "$HERE/rederive.py" controls "$SCR/after" "$SCR/before" "$SCR/doc.md" \
  "$HERE/data/pr968-body.md" "$SCR/wire.rs"
echo "control CHECK lines: $(grep -c '^CHECK ok' "$SCR/out.txt") ok, $(grep -c '^CHECK FAIL' "$SCR/out.txt") FAIL"

step "5. pytest suite on the exported inputs"
run "pytest" env PR968_SCR="$SCR" PR968_BODY="$HERE/data/pr968-body.md" \
  python3 -B -m pytest -q -p no:cacheprovider -rfE "$HERE/tests"
grep -E '^[0-9]+ passed in ' "$SCR/out.txt" > /dev/null
check $? "pytest: only passed tests (no failed/error/skipped in the summary line)"

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
