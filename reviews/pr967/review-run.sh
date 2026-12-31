#!/usr/bin/env bash
# Source-level doc-vs-code review of postfiatorg/postfiatl1v2 PR #967 (docs/operations/cobalt-v2-operator.md),
# pinned to the card head b0223ea7 and base e066ca43 (merged main), with the unmerged PR #964 head 1eec6da4 for
# the exclusion check. No Rust build, no node, key or wallet.
# Steps: 1 pins.sh | 2 docclaims.py tokens (every backticked token on an added/changed guide line -> MATCH /
#        MISMATCH / NOT-FOUND / UNVERIFIABLE with a base file:line, reconciled against a grep count) |
#        3 docclaims.py claims (claims.tsv: prose/behaviour claims, git grep checks at base and #964) |
#        4 docclaims.py controls (controls.tsv: wrong constants / nonexistent identifiers must be caught) |
#        5 docclaims.py ccontrols (claim-controls.tsv: wrong claim rows must FAIL for their stated reason) |
#        6 verdict table = TABLE + CTABLE lines of steps 2-3, written to <scratch>/table.tsv, sha256 printed.
# Usage: review-run.sh <postfiatl1v2 clone> <scratch dir (new or empty)>
# Network: git ls-remote / fetch of the public repo and the read-only `gh pr view` in pins.sh.
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8 PYTHONDONTWRITEBYTECODE=1

HERE=$(cd "$(dirname "$0")" && pwd)
# Expected counts; any change in the classification has to be made here on purpose.
TOKENS='COUNT added lines=74 lines-with-tokens=48 tokens=306 rows=306'
VERDICTS='COUNT verdicts MATCH=288 MISMATCH=0 NOT-FOUND=0 UNVERIFIABLE=18'
# shellcheck disable=SC2016 # literal backticks
STALE='COUNT stale-after-964=1 L52 `PFT-Cobalt-v2\x04`'
CLAIMS='COUNT claims=33 MATCH=32 MISMATCH=0 UNVERIFIABLE=1 PR964-ONLY=0'
NCONTROLS=12
NCCONTROLS=5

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
# run <label> <out file> <cmd...>: echo the command (redacted), run it, show its output (redacted), CHECK its exit code
run() {
  local label=$1 out=$2 rc; shift 2
  echo "\$ $*" | red
  "$@" > "$out" 2>&1; rc=$?
  red < "$out"
  check "$rc" "$label exit 0 (rc=$rc)"
  return "$rc"
}
has() { # <file> <exact line> <label>: the step's output holds this exact line
  grep -Fxq -- "$2" "$1"; check $? "$3: '$2'"
}
count() { # <file> <ERE>: number of matching lines (0 when none; never fails)
  local n; n=$(grep -Ec -- "$2" "$1"); echo "${n:-0}"
}

echo "pr967 doc-vs-code review run - $(date -u +%FT%TZ)"
echo "host: $(python3 --version 2>&1) | $(git --version)"
echo "scope: source-level only (git ls-tree/cat-file/grep/diff at the pins); no Rust build, no node, key or wallet"
for f in pins.sh docclaims.py tokens.tsv claims.tsv controls.tsv claim-controls.tsv; do
  echo "bundle: $(sha256sum "$HERE/$f" | cut -c1-64)  $f"
done

step "1. pins (pins.sh)"
run "pins.sh" "$SCR/pins.txt" bash "$HERE/pins.sh" "$REPO"

step "2. every backticked token on added/changed guide lines (docclaims.py tokens tokens.tsv)"
T="$SCR/tokens.txt"
run "docclaims.py tokens" "$T" python3 -I -B "$HERE/docclaims.py" tokens "$REPO" "$HERE/tokens.tsv"
has "$T" "$TOKENS" "token count"
has "$T" "$VERDICTS" "token verdicts"
has "$T" "$STALE" "guide lines that go stale when #964 merges"
has "$T" "COUNT pr964-only=0 " "no token depends on #964-only code"
# shellcheck disable=SC2016 # literal backticks
has "$T" 'COUNT field-written-with-colons=3 L44 `TransportConfig::handshake_timeout`, L54 `NodeConfig::sync_interval`, L54 `NodeConfig::initial_now_ms`' "struct fields written as Type::field (style nit)"
has "$T" "RESULT fails=0" "tokens.tsv fully used, rows reconciled"
# shellcheck disable=SC2016 # literal backticks
raw=$(git -C "$REPO" diff -U0 e066ca43528ac9e77a64a7e3576026af0212b0f9 b0223ea76f157c931f1dcaae453e6783e06567e7 \
  -- docs/operations/cobalt-v2-operator.md | grep '^+[^+]' | grep -v '^+[[:space:]]*```' | grep -o '`[^`]*`' | wc -l)
c=$(count "$T" '^TABLE L[0-9]+	')
check "$([ "$c" -eq "$raw" ] && [ "$raw" -eq 306 ]; echo $?)" \
  "independent shell count of backticked tokens on '+' lines = $raw = TABLE rows $c"
c=$(count "$T" '^VERDICT (MISMATCH|NOT-FOUND)')
check "$([ "$c" -eq 0 ]; echo $?)" "no MISMATCH / NOT-FOUND token (counted $c)"
c=$(awk -F'\t' '/^TABLE L/ && $4 ~ /^MATCH/ && $3 != "path" && $5 !~ /:[0-9]+$/' "$T" | wc -l)
check "$([ "$c" -eq 0 ]; echo $?)" "every non-path MATCH row cites a base file:line ($c without)"

step "3. prose / behaviour claims (docclaims.py claims claims.tsv)"
C="$SCR/claims.txt"
run "docclaims.py claims" "$C" python3 -I -B "$HERE/docclaims.py" claims "$REPO" "$HERE/claims.tsv"
has "$C" "$CLAIMS" "claim verdicts"
has "$C" "RESULT fails=0" "every claims.tsv row holds"
c=$(count "$C" '^CHECK ok   P[0-9]{2} ')
check "$([ "$c" -eq 33 ]; echo $?)" "33 claim rows CHECK ok (counted $c)"

step "4. deliberately wrong tokens (docclaims.py controls controls.tsv)"
K="$SCR/controls.txt"
run "docclaims.py controls" "$K" python3 -I -B "$HERE/docclaims.py" controls "$REPO" "$HERE/controls.tsv"
has "$K" "COUNT controls=$NCONTROLS as-expected=$NCONTROLS" "token controls"
has "$K" "CONTROL K1 verdict MISMATCH" "wrong constant caught"
has "$K" "CONTROL K4 verdict NOT-FOUND" "nonexistent identifier caught"
has "$K" "CONTROL K12 verdict NOT-FOUND" "call syntax on a field is not matched to the field"

step "5. deliberately wrong claim rows (docclaims.py ccontrols claim-controls.tsv)"
Q="$SCR/ccontrols.txt"
run "docclaims.py ccontrols" "$Q" python3 -I -B "$HERE/docclaims.py" ccontrols "$REPO" "$HERE/claim-controls.tsv"
has "$Q" "COUNT claim-controls=$NCCONTROLS failed-as-expected=$NCCONTROLS" "claim controls"
c=$(count "$Q" '^CONTROL FAIL Q[0-9]: ')
check "$([ "$c" -eq "$NCCONTROLS" ]; echo $?)" "$NCCONTROLS CONTROL FAIL lines (counted $c)"

step "6. verdict table (TABLE + CTABLE rows of steps 2-3)"
{ sed -n 's/^TABLE //p' "$T"; sed -n 's/^CTABLE //p' "$C"; } > "$SCR/table.tsv"
rows=$(wc -l < "$SCR/table.tsv")
check "$([ "$rows" -eq $((306 + 33 + 2)) ]; echo $?)" "table.tsv rows = 306 tokens + 33 claims + 2 headers ($rows)"
echo "TABLE-SHA256 $(sha256sum "$SCR/table.tsv" | cut -c1-64)  table.tsv"

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
