#!/usr/bin/env bash
# Verification follow-up for the pinned bundle 7158097e9ac0106a0cd1a402f2c402881dd6dfd7: re-runs mutants
# M2 and M3 alone (same mutants.py, harness.py and usage_from_source.py as the pinned run) and prints
# (a) the full unittest -v output of the 15 PR doctor tests on each mutant and (b) EVERY harness case
# whose result differs from unmutated head, with the head and mutant error text side by side.
# review-run.sh step 6 prints only the first 4 differing case IDs per mutant.
# Usage: verify-m2-m3.sh <postfiatl1v2 clone> <scratch dir>     (offline once the clone has the head)
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8 PYTHONDONTWRITEBYTECODE=1

HEAD=58975ad245345ec99c10e81e9ddd6ef785adc8ea
DOC=scripts/testnet-validator-doctor
NEWT=python/tests/test_validator_doctor_command_error.py
OLDT="python/tests/test_validator_doctor_latest_block.py python/tests/test_validator_doctor_node_state.py"
RS=crates/node/src/main_parts/runtime_helpers.rs
HERE=$(cd "$(dirname "$0")" && pwd)

[ $# -eq 2 ] || { echo "usage: $0 <postfiatl1v2 clone> <scratch dir>" >&2; exit 2; }
REPO=$(cd "$1" && pwd) || exit 2
mkdir -p "$2" && SCR=$(cd "$2" && pwd) || exit 2
[ -z "$(ls -A "$SCR")" ] || { echo "not empty: $SCR" >&2; exit 2; }
export GIT_CEILING_DIRECTORIES=$SCR
py() { python3 -I -B "$@"; }
fails=0
check() { if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi; }

echo "verify-m2-m3 - $(date -u +%FT%TZ) - head $HEAD - $(python3 --version 2>&1)"
echo "bundle sha256 mutants.py $(sha256sum < "$HERE/mutants.py" | cut -c1-64)"
echo "bundle sha256 harness.py $(sha256sum < "$HERE/harness.py" | cut -c1-64)"
mkdir -p "$SCR/head" "$SCR/usage" "$SCR/tmp"
git -C "$REPO" archive "$HEAD" "$DOC" python "$RS" | tar -x -C "$SCR/head"
py "$HERE/usage_from_source.py" "$SCR/head" write "$SCR/usage"
py "$HERE/harness.py" "$SCR/head" "$SCR/usage" "$SCR/pay-head" run > "$SCR/head.cases.jsonl"
echo "head harness cases: $(wc -l < "$SCR/head.cases.jsonl")"

for id in M2 M3; do
  echo; echo "## $id"
  py "$HERE/mutants.py" list | awk -F'\t' -v id="$id" '$1 == id' | sed 's/^/DEF /'
  M="$SCR/mut-$id"; mkdir -p "$M"; cp -a "$SCR/head/." "$M/"
  py "$HERE/mutants.py" apply "$M/$DOC" "$id" || { check 1 "$id applied"; continue; }
  diff -u "$SCR/head/$DOC" "$M/$DOC" | sed 1,2d | sed 's/^/APPLIED /'
  # shellcheck disable=SC2086 # OLDT is a list of two paths
  (cd "$M" && TMPDIR="$SCR/tmp" PYTHONPATH=python python3 -B -m unittest -v "$NEWT" $OLDT) > "$M.suite.txt" 2>&1; trc=$?
  sed 's/^/SUITE /' "$M.suite.txt"
  check "$([ $trc = 0 ] && grep -qE '^Ran 15 tests ' "$M.suite.txt" && [ "$(tail -1 "$M.suite.txt")" = OK ]; echo $?)" \
    "$id: all 15 PR doctor tests pass on the mutant (exit $trc)"
  py "$HERE/harness.py" "$M" "$SCR/usage" "$M.pay" run > "$M.cases.jsonl"
  py -c '
import json, sys
head = [json.loads(l) for l in open(sys.argv[1], encoding="utf-8")]
mut = {r["id"]: r for r in map(json.loads, open(sys.argv[2], encoding="utf-8"))}
diff = [r for r in head if mut[r["id"]]["result"] != r["result"]]
for r in diff:
    print("KILL", sys.argv[3], r["id"])
    print("  head   error=" + json.dumps(r["result"]["error"][-160:]))
    print("  mutant error=" + json.dumps(mut[r["id"]]["result"]["error"][-160:]))
print("KILLED_BY_CASES", sys.argv[3], len(diff), "of", len(head), " ".join(r["id"] for r in diff))
' "$SCR/head.cases.jsonl" "$M.cases.jsonl" "$id"
done
echo; echo "RESULT fails=$fails"
[ "$fails" = 0 ]
