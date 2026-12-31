#!/usr/bin/env bash
# Source-level spec-vs-code review of postfiatorg/postfiatl1v2 PR #965 (docs/specs/ledger-state-by-key-v1.md
# section 6), pinned to the card head 116f0920 and base 8287d388. No Rust build, no node, key or wallet.
# Steps: 1 pins.sh | 2 specclaims.py claims (claims.tsv: current-behaviour claims SUPPORTED/CONTRADICTED/NOT-FOUND,
#        normative rules implemented/partial/ahead-of-code, base/head file:line evidence) | 3 specclaims.py tests
#        (every test-table name at base and head, found/missing, presence control) | 4 specclaims.py controls
#        (controls.tsv: deliberately wrong rows that must FAIL for their stated reason).
# Usage: review-run.sh <postfiatl1v2 clone> <scratch dir (new or empty)>
# Network: git ls-remote / fetch of the public repo and the read-only `gh pr view` in pins.sh.
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8 PYTHONDONTWRITEBYTECODE=1

HERE=$(cd "$(dirname "$0")" && pwd)
# Expected counts; any change in the classification has to be made here on purpose.
CLAIMS='COUNT claims=10 CONTRADICTED=0 NOT-FOUND=0 SUPPORTED=10'
RULES='COUNT rules=8 ahead-of-code=7 implemented=1 partial=0'
TESTS='COUNT found at base=0 head=0 missing at base=18 head=18'
NCONTROLS=7

[ $# -eq 2 ] || { echo "usage: $0 <postfiatl1v2 clone> <scratch dir>" >&2; exit 2; }
for tool in git gh python3 sha256sum awk grep sed; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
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
has() { # <exact line> <label>: the last step's output holds this exact line
  grep -Fxq -- "$1" "$SCR/out.txt"; check $? "$2: '$1'"
}

echo "pr965 spec-vs-code review run - $(date -u +%FT%TZ)"
echo "host: $(python3 --version 2>&1) | $(git --version)"
echo "scope: source-level only (git grep/show/diff at the pins); no Rust build, no node, key or wallet"
for f in pins.sh specclaims.py claims.tsv controls.tsv; do
  echo "bundle: $(sha256sum "$HERE/$f" | cut -c1-64)  $f"
done

step "1. pins (pins.sh)"
run "pins.sh" bash "$HERE/pins.sh" "$REPO"

step "2. claims and rules (specclaims.py claims claims.tsv)"
run "specclaims.py claims" python3 -I -B "$HERE/specclaims.py" claims "$REPO" "$HERE/claims.tsv"
has "$CLAIMS" "claim classes"
has "$RULES" "rule classes"
has "RESULT fails=0" "every claims.tsv row holds"
c=$(grep -Ec '^CHECK ok   [CR][0-9]{2} (claim|rule) ' "$SCR/out.txt")
check "$([ "$c" -eq 18 ]; echo $?)" "18 rows CHECK ok (counted $c)"

step "3. test-table names at base and head (specclaims.py tests)"
run "specclaims.py tests" python3 -I -B "$HERE/specclaims.py" tests "$REPO"
has "$TESTS" "test names"
c=$(grep -c '^TEST ' "$SCR/out.txt")
check "$([ "$c" -eq 18 ]; echo $?)" "18 TEST rows printed (counted $c)"
c=$(grep -c '^CHECK ok   presence control fn ' "$SCR/out.txt")
check "$([ "$c" -eq 2 ]; echo $?)" "presence control found an existing test at base and head (counted $c)"
grep -Eq '^COUNT table names=18 unique=18 changed-row names=5 ' "$SCR/out.txt"
check $? "18 table names, 5 in rows changed by the PR"

step "4. deliberately wrong controls (specclaims.py controls controls.tsv)"
run "specclaims.py controls" python3 -I -B "$HERE/specclaims.py" controls "$REPO" "$HERE/controls.tsv"
has "COUNT controls=$NCONTROLS failed-as-expected=$NCONTROLS" "controls"
c=$(grep -c '^CONTROL FAIL K[0-9]: ' "$SCR/out.txt")
check "$([ "$c" -eq "$NCONTROLS" ]; echo $?)" "$NCONTROLS CONTROL FAIL lines (counted $c)"

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
