#!/usr/bin/env bash
# Independent re-derivation of postfiatorg/postfiatl1v2 PR #960's benchmark evidence (17 committed JSON files +
# docs/evidence/cobalt-v2-load-2026-12-30.md) and PR #962's quoted BEFORE column, pinned to the card head 160571cf.
# Nothing is built or re-timed; no node, key or wallet is touched.
# Steps: 1 pins.sh (pins, diffstat, JSON sha256) | 2 export the 17 JSON + doc from the head pin into scratch |
#        3 consist.py census / check / controls | 4 rederive.py claims (-> <scratch>/claims.tsv, compared with the
#        committed claims.tsv when present) / controls | 5 pytest suite on the exported inputs.
# Usage: review-run.sh <postfiatl1v2 clone> <scratch dir (new or empty)>
# Network: git fetch / ls-remote of the public repo and the read-only `gh pr view` in pins.sh.
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8 PYTHONDONTWRITEBYTECODE=1

HEAD=160571cfdf7ba13cf2ed31bfd8480b4934292ff5
JDIR=benchmarks/cobalt-v2-load-2026-12-30
DOC=docs/evidence/cobalt-v2-load-2026-12-30.md
DOC_SHA256=932f6efa3df2f7c46e308da64fbf48f78374efc9e868d12a0741676f31bdc7ec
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

echo "pr960 benchmark re-derivation run - $(date -u +%FT%TZ)"
echo "card head $HEAD"
echo "host: $(python3 --version 2>&1) | pytest $(python3 -c 'import pytest; print(pytest.__version__)') | $(git --version)"
for f in pins.sh consist.py rederive.py tests/test_pr960.py data/pr962-body.md; do
  echo "bundle: $(sha256sum "$HERE/$f" | cut -c1-64)  $f"
done

step "1. pins (pins.sh)"
run "pins.sh" bash "$HERE/pins.sh" "$REPO"

step "2. export the 17 JSON files and the evidence document from the head pin"
mkdir -p "$SCR/json"
git -C "$REPO" ls-tree --name-only "$HEAD" "$JDIR/" > "$SCR/ls.txt"
n=0
while read -r p; do
  case "$p" in *.json) git -C "$REPO" show "$HEAD:$p" > "$SCR/json/${p##*/}" && n=$((n + 1)) ;; esac
done < "$SCR/ls.txt"
check "$([ "$n" -eq 17 ]; echo $?)" "17 JSON files exported from $HEAD:$JDIR (got $n)"
git -C "$REPO" show "$HEAD:$DOC" > "$SCR/doc.md"
got=$(sha256sum "$SCR/doc.md" | cut -c1-64)
echo "$got  $DOC"
check "$([ "$got" = "$DOC_SHA256" ]; echo $?)" "evidence document sha256 = pinned $DOC_SHA256"
got=$(awk '/^sha256: /{print $2}' "$HERE/data/pr962-body.meta")
check "$([ "$(sha256sum "$HERE/data/pr962-body.md" | cut -c1-64)" = "$got" ]; echo $?)" \
  "data/pr962-body.md sha256 = data/pr962-body.meta ($got)"

step "3. schema census, consistency checks, mutated-copy controls (consist.py)"
run "consist.py census" python3 -I -B "$HERE/consist.py" census "$SCR/json"
run "consist.py check" python3 -I -B "$HERE/consist.py" check "$SCR/json"
grep -Ex 'RESULT fails=0 invariants=19 results=323 inconsistent=0' "$SCR/out.txt" > /dev/null
check $? "consist.py check: 0 harness failures, 0 inconsistent results"
run "consist.py controls" python3 -I -B "$HERE/consist.py" controls "$SCR/json"
c=$(grep -c '^CHECK ok   I[0-9][0-9] mutated copy fails exactly I[0-9][0-9]$' "$SCR/out.txt")
check "$([ "$c" -eq 19 ]; echo $?)" "19/19 mutated copies fail exactly their own invariant (counted $c)"

step "4. claim table and controls (rederive.py)"
run "rederive.py claims" python3 -I -B "$HERE/rederive.py" claims "$SCR/json" "$SCR/doc.md" \
  "$HERE/data/pr962-body.md" "$SCR/claims.tsv"
grep -x 'COUNTS all   total=[0-9]* MATCH=[0-9]* ROUNDING=[0-9]* MISMATCH=[0-9]* NOT-IN-DATA=[0-9]*' "$SCR/out.txt" \
  > "$SCR/counts.txt"; check $? "rederive.py printed the all-sources COUNTS line"
rows=$(($(wc -l < "$SCR/claims.tsv") - 1))
echo "claims.tsv: $rows rows, sha256 $(sha256sum "$SCR/claims.tsv" | cut -c1-64)"
echo "classes counted from claims.tsv column 9:"
awk -F'\t' 'NR > 1 {n[$9]++} END {for (k in n) print "  " k, n[k]}' "$SCR/claims.tsv" | sort
bad=$(awk -F'\t' 'NR > 1 && $9 == "MISMATCH" && ($3 !~ /^[0-9]+$/ || $8 == "-" || $10 == "-")' "$SCR/claims.tsv" | wc -l)
check "$([ "$bad" -eq 0 ]; echo $?)" "every MISMATCH row has a line number, a JSON path and a note ($bad without)"
if [ -f "$HERE/claims.tsv" ]; then
  cmp "$SCR/claims.tsv" "$HERE/claims.tsv"; check $? "re-derived claims.tsv is byte-identical to the committed claims.tsv"
else
  echo "NOTE no committed claims.tsv in the bundle yet (nothing to compare)"
fi
run "rederive.py controls" python3 -I -B "$HERE/rederive.py" controls "$SCR/json" "$SCR/doc.md" \
  "$HERE/data/pr962-body.md"
echo "control CHECK lines: $(grep -c '^CHECK ok' "$SCR/out.txt") ok, $(grep -c '^CHECK FAIL' "$SCR/out.txt") FAIL"

step "5. pytest suite on the exported inputs"
run "pytest" env PR960_JSON="$SCR/json" PR960_DOC="$SCR/doc.md" \
  python3 -B -m pytest -q -p no:cacheprovider -rfE "$HERE/tests"
grep -E '^[0-9]+ passed in ' "$SCR/out.txt" > /dev/null
check $? "pytest: only passed tests (no failed/error/skipped in the summary line)"

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
