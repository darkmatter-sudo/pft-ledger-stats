#!/usr/bin/env bash
# Independent offline review of postfiatorg/postfiatl1v2 PR #771 ("Write the replica-lag row when no
# replica gives a usable sample", fixes #770).
# Usage: review-run.sh <postfiatl1v2 clone> <scratch dir>
#   <postfiatl1v2 clone>  any clone that has (or can fetch) the pinned head and base
#   <scratch dir>         new or empty dir for the extracted trees and harness output
# Network: git fetch / ls-remote of the public repo and one unauthenticated GitHub API read of the PR
# state. Everything else is offline Python (host python3, stdlib only): the PR's test fixture patches
# subprocess.run, so no ssh, RPC or live node is used.
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C PYTHONDONTWRITEBYTECODE=1

BASE=2449b304bb087eac56c1e31291bc5eea5d4d7a68
HEAD=b4e85a00c23037ee2ca525617273b8249e1a2463
PR=771
API=https://api.github.com/repos/postfiatorg/postfiatl1v2/pulls/$PR
SUB=benchmarks/live-network
HERE=$(cd "$(dirname "$0")" && pwd)

[ $# -eq 2 ] || { echo "usage: $0 <postfiatl1v2 clone> <scratch dir>" >&2; exit 2; }
for tool in git python3 curl tar diff grep sed sort; do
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
py() { python3 -I -B "$@"; }

echo "pr771 replica-lag review run - $(date -u +%FT%TZ)"
echo "base $BASE"
echo "head $HEAD"
echo "python: $(python3 --version 2>&1) ($(command -v python3))"

step "1. pins, merge state, PR diff"
git -C "$REPO" fetch -q origin "+refs/heads/main:refs/remotes/origin/main" "+refs/pull/$PR/head:refs/remotes/origin/pr$PR" \
  || echo "fetch failed (using local objects)"
LS=$(git -C "$REPO" ls-remote origin refs/heads/main "refs/pull/$PR/head")
while read -r line; do echo "ls-remote $line"; done <<<"$LS"
REMOTE_HEAD=$(awk -v r="refs/pull/$PR/head" '$2 == r {print $1}' <<<"$LS")
REMOTE_MAIN=$(awk '$2 == "refs/heads/main" {print $1}' <<<"$LS")
check "$([ "$REMOTE_HEAD" = "$HEAD" ]; echo $?)" "refs/pull/$PR/head = pinned head"
STATE=$(curl -fsS --max-time 20 "$API" 2>/dev/null | py -c '
import json, sys
p = json.load(sys.stdin)
print(p["state"], "merged=" + str(p["merged"]).lower(), "merge_commit=" + str(p.get("merge_commit_sha")),
      "base_ref_sha=" + p["base"]["sha"], "head_sha=" + p["head"]["sha"])' 2>/dev/null)
echo "PR_STATE ${STATE:-unavailable (GitHub API not reachable or rate-limited)}"
MB=$(git -C "$REPO" merge-base "$BASE" "$HEAD")
echo "merge-base(base, head) = $MB"
check "$([ "$MB" = "$BASE" ]; echo $?)" "merge-base of head and pinned base = pinned base"
if [ "$REMOTE_MAIN" = "$BASE" ]; then
  echo "main = pinned base"
else
  echo "main moved to $REMOTE_MAIN; is pinned base an ancestor: $(git -C "$REPO" merge-base --is-ancestor "$BASE" "$REMOTE_MAIN" 2>/dev/null && echo yes || echo no)"
fi
case "$STATE" in *merged=true*) echo "NOTE PR is merged; the review stays on the pinned head/base above";; esac
git -C "$REPO" diff --stat "$BASE" "$HEAD"
FILES=$(git -C "$REPO" diff --name-only "$BASE" "$HEAD" | tr '\n' ' ')
check "$([ "$FILES" = "$SUB/run $SUB/test_run.py " ]; echo $?)" "PR touches only $SUB/run and $SUB/test_run.py"
git -C "$REPO" diff "$BASE" "$HEAD" -- "$SUB/run" | sed 's/^/DIFF /'

step "2. PR test suite at base, at head, and the head tests against the base reader (red/green)"
for t in base head; do mkdir -p "$SCR/$t"; done
git -C "$REPO" archive "$BASE" "$SUB" | tar -x -C "$SCR/base"
git -C "$REPO" archive "$HEAD" "$SUB" | tar -x -C "$SCR/head"
mkdir -p "$SCR/red"; cp -a "$SCR/base/." "$SCR/red/"
cp "$SCR/head/$SUB/test_run.py" "$SCR/red/$SUB/test_run.py"
check "$(cmp -s "$SCR/red/$SUB/run" "$SCR/base/$SUB/run"; echo $?)" "red tree = base reader + head test_run.py"
suite() { # <tree> -> prints -v output with a TREE prefix, sets SUITE_RC
  (cd "$SCR/$1/$SUB" && py test_run.py -v) 2>&1 | sed "s|$SCR|<scratch>|g" > "$SCR/$1.suite.txt"
  SUITE_RC=${PIPESTATUS[0]}
  sed "s/^/SUITE $1 | /" "$SCR/$1.suite.txt"
}
suite base; BASE_RC=$SUITE_RC
suite head; HEAD_RC=$SUITE_RC
suite red; RED_RC=$SUITE_RC
NEW="test_down_replica_still_reports_replica_lag test_unready_replica_set_still_reports_replica_lag"
bad() { grep -E '\.\.\. (FAIL|ERROR)$' "$SCR/$1.suite.txt" | awk '{print $1}' | sort | tr '\n' ' ' | sed 's/ $//'; }
echo "TESTS base: $(grep -E '^Ran ' "$SCR/base.suite.txt") $(tail -1 "$SCR/base.suite.txt") rc=$BASE_RC"
echo "TESTS head: $(grep -E '^Ran ' "$SCR/head.suite.txt") $(tail -1 "$SCR/head.suite.txt") rc=$HEAD_RC"
echo "TESTS red (head tests, base reader): $(grep -E '^Ran ' "$SCR/red.suite.txt") $(tail -1 "$SCR/red.suite.txt") rc=$RED_RC failing=[$(bad red)]"
check "$([ "$BASE_RC" = 0 ] && grep -qx 'Ran 11 tests in [0-9.]*s' "$SCR/base.suite.txt"; echo $?)" "base suite: 11 tests OK"
check "$([ "$HEAD_RC" = 0 ] && grep -qx 'Ran 13 tests in [0-9.]*s' "$SCR/head.suite.txt"; echo $?)" "head suite: 13 tests OK (green)"
check "$([ "$RED_RC" != 0 ] && [ "$(bad red)" = "$NEW" ]; echo $?)" "red: exactly the 2 new tests fail at the base reader"
grep -E "KeyError: 'replica-lag'|^(ERROR|FAIL): |rows\[\"replica-lag\"\]" "$SCR/red.suite.txt" | sed 's/^/RED /'
check "$(grep -c "KeyError: 'replica-lag'" "$SCR/red.suite.txt" | grep -qx 2; echo $?)" \
  "red cause: both new tests stop at rows[\"replica-lag\"] with KeyError (row missing), not at another line"

step "3. matrix (120 cases) and edge cases at base and head (harness.py, compare.py)"
for t in base head; do
  py "$HERE/harness.py" "$SCR/$t" matrix > "$SCR/$t.matrix.jsonl"; r1=$?
  py "$HERE/harness.py" "$SCR/$t" edges > "$SCR/$t.edges.jsonl"; r2=$?
  check "$([ $r1 = 0 ] && [ $r2 = 0 ]; echo $?)" "harness ran at $t (matrix $(wc -l < "$SCR/$t.matrix.jsonl") lines, edges $(wc -l < "$SCR/$t.edges.jsonl") lines)"
done
py "$HERE/compare.py" "$SCR" "$SCR/head/$SUB/baseline-20261215.jsonl"; rc=$?
check "$rc" "compare.py fails=0"
echo "sha256 head.matrix.jsonl $(sha256sum < "$SCR/head.matrix.jsonl" | cut -c1-64)"

step "4. mutants of the changed lines (mutants.py)"
py "$HERE/tests/test_mutants.py" "$SCR/head" 2>&1 | sed 's/^/SELFTEST /'
check "${PIPESTATUS[0]}" "mutant self-test: each old text once in head run, mutated file compiles"
py "$HERE/mutants.py" list | sed 's/^/MUTANT /'
EQUIV="M9 M10"
killed=0
for id in $(py "$HERE/mutants.py" list | cut -f1); do
  M="$SCR/mut-$id"; mkdir -p "$M"; cp -a "$SCR/head/." "$M/"
  py "$HERE/mutants.py" apply "$M/$SUB/run" "$id" || { check 1 "$id applied"; continue; }
  (cd "$M/$SUB" && py test_run.py -v) > "$M.suite.txt" 2>&1; trc=$?
  py "$HERE/harness.py" "$M" matrix > "$M.matrix.jsonl" 2>"$M.err"
  py "$HERE/harness.py" "$M" edges > "$M.edges.jsonl" 2>>"$M.err"
  pr=$(grep -E '\.\.\. (FAIL|ERROR)$' "$M.suite.txt" | awk '{print $1}' | sort | tr '\n' ',' | sed 's/,$//')
  mx=$(diff <(cat "$SCR/head.matrix.jsonl") "$M.matrix.jsonl" | grep -c '^>')
  ed=$(py -c '
import json, sys
a = {json.loads(l)["edge"]: l for l in open(sys.argv[1])}
b = {json.loads(l)["edge"]: l for l in open(sys.argv[2])}
print(",".join(k for k in a if a[k] != b.get(k)))' "$SCR/head.edges.jsonl" "$M.edges.jsonl")
  if [ "$trc" != 0 ]; then prs="KILLED($pr)"; else prs=SURVIVED; fi
  if [ "$mx" != 0 ]; then mxs="KILLED($mx/120 cases differ)"; else mxs=SURVIVED; fi
  if [ -n "$ed" ]; then eds="KILLED($ed)"; else eds=SURVIVED; fi
  by=none
  if [ "$trc" != 0 ]; then by="pr-tests"; elif [ "$mx" != 0 ]; then by="matrix-only"; elif [ -n "$ed" ]; then by="edges-only"; fi
  echo "MUTANT_RESULT $id pr_tests=$prs matrix=$mxs edges=$eds killed_by=$by"
  if [[ " $EQUIV " == *" $id "* ]]; then
    check "$([ $by = none ]; echo $?)" "$id (declared equivalent) survives everything"
  else
    [ $by != none ] && killed=$((killed + 1))
  fi
done
echo "MUTANTS non-equivalent killed=$killed of $(( $(py "$HERE/mutants.py" list | wc -l) - 2 ))"
check "$([ "$killed" -ge 5 ]; echo $?)" "at least 5 non-equivalent mutants killed"

step "5. cleanup"
rm -rf "$SCR"/base "$SCR"/head "$SCR"/red "$SCR"/mut-*
echo "scratch trees removed"
echo
echo "RESULT fails=$fails"
[ "$fails" = 0 ]
