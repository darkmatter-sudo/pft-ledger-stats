#!/usr/bin/env bash
# Independent offline re-derivation of the postfiatorg/postfiatl1v2 PR #775 fee calibration
# (fee-schedule-v1) at its base, its head, and its head merged onto main.
# Usage: review-run.sh <postfiatl1v2 clone> <scratch dir>
#   <postfiatl1v2 clone>  any clone that has (or can fetch) the pinned commits
#   <scratch dir>         new or empty dir for the trees, the merge and the mutant copies
# Network: git fetch / ls-remote of the public repo and one unauthenticated GitHub API read of the PR
# state. Everything else is offline, stdlib-only Python (check.py, mutants.py) reading committed files.
# Nothing is built and no benchmark is re-timed (postfiat-node is not compiled on this host).
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8 PYTHONDONTWRITEBYTECODE=1

BASE=2449b304bb087eac56c1e31291bc5eea5d4d7a68   # merge base of the PR = main when the review was requested
HEAD=0da995383ee433f0febca36ebd7e449fee782b1f
MAIN=2449b304bb087eac56c1e31291bc5eea5d4d7a68
PR=775
API=https://api.github.com/repos/postfiatorg/postfiatl1v2/pulls/$PR
JSONL=benchmarks/fee-sizing/provisional-shapes-20261215.jsonl
SPEC=docs/specs/fee-schedule-v1.md
DOC=docs/status/fee-schedule-v1-provisional-measurements-20261215.md
INPUTS=("$JSONL" benchmarks/fee-sizing/processor-time-20261215.jsonl benchmarks/fee-sizing/baseline-20261215.jsonl
        benchmarks/fee-sizing/measure.rs "$DOC" "$SPEC" crates/types/src/core_chain.rs
        crates/execution/src/fee_schedule_v1.rs formal/lean/fee-schedule-v1/FeeScheduleV1/Types.lean
        formal/lean/fee-schedule-v1/FeeScheduleV1/Schedule.lean formal/lean/fee-schedule-v1/FeeScheduleV1/Safety.lean)
HERE=$(cd "$(dirname "$0")" && pwd)

[ $# -eq 2 ] || { echo "usage: $0 <postfiatl1v2 clone> <scratch dir>" >&2; exit 2; }
for tool in git python3 curl tar diff grep sed awk sha256sum; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
REPO=$(cd "$1" && pwd) || exit 2
mkdir -p "$2" && SCR=$(cd "$2" && pwd) || exit 2
[ -z "$(ls -A "$SCR")" ] || { echo "not empty: $SCR" >&2; exit 2; }
export GIT_CEILING_DIRECTORIES=$SCR

fails=0
check() { # <0|1> <text>
  if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi
}
step() { echo; echo "## $*"; }
py() { python3 -I -B "$@"; }
red() { sed "s|$SCR|<scratch>|g; s|$HERE|<bundle>|g; s|$REPO|<l1v2>|g; s|$HOME|<home>|g"; }

echo "pr775 fee-calibration re-derivation run - $(date -u +%FT%TZ)"
echo "base $BASE"
echo "head $HEAD"
echo "main $MAIN"
echo "host python: $(python3 --version 2>&1) | $(git --version)"
echo "bundle: check.py sha256 $(sha256sum "$HERE/check.py" | cut -c1-64)"
echo "bundle: mutants.py sha256 $(sha256sum "$HERE/mutants.py" | cut -c1-64)"

step "1. pins and PR state"
git -C "$REPO" fetch -q origin "+refs/heads/main:refs/remotes/origin/main" "+refs/pull/$PR/head:refs/remotes/origin/pr$PR" \
  || echo "fetch failed (using local objects)"
LS=$(git -C "$REPO" ls-remote origin refs/heads/main "refs/pull/$PR/head")
while read -r line; do echo "ls-remote $line"; done <<<"$LS"
REMOTE_HEAD=$(awk -v r="refs/pull/$PR/head" '$2 == r {print $1}' <<<"$LS")
REMOTE_MAIN=$(awk '$2 == "refs/heads/main" {print $1}' <<<"$LS")
check "$([ "$REMOTE_HEAD" = "$HEAD" ]; echo $?)" "refs/pull/$PR/head = pinned head"
if [ "$REMOTE_MAIN" != "$MAIN" ]; then
  echo "NOTE main moved to $REMOTE_MAIN since the pin; pinned main is an ancestor: $(git -C "$REPO" merge-base --is-ancestor "$MAIN" "$REMOTE_MAIN" 2>/dev/null && echo yes || echo no)"
fi
PRSTATE=$(curl -fsS "$API" 2>/dev/null | py -c '
import json, sys
p = json.load(sys.stdin)
print(p["state"], "merged=" + str(p["merged"]).lower(), "base_ref=" + p["base"]["ref"], "head_sha=" + p["head"]["sha"])' 2>/dev/null)
echo "PR #$PR via unauthenticated API: ${PRSTATE:-unavailable}"
for c in "$BASE" "$HEAD" "$MAIN"; do
  check "$([ "$(git -C "$REPO" cat-file -t "$c" 2>/dev/null)" = commit ]; echo $?)" "$c is a commit in the clone"
done
MB=$(git -C "$REPO" merge-base "$MAIN" "$HEAD")
check "$([ "$MB" = "$BASE" ]; echo $?)" "merge-base(main, head) = pinned base ($MB)"
echo "PR commits (base..head):"
git -C "$REPO" log --format='  %H %s' "$BASE..$HEAD"
git -C "$REPO" diff --name-status "$BASE" "$HEAD" -- "${INPUTS[@]}" | sed 's/^/INPUT_DIFF_BASE_HEAD /'

step "2. head merged onto pinned main (scratch clone, fixed identity and dates)"
git clone -q --shared --no-checkout "$REPO" "$SCR/merge" && git -C "$SCR/merge" checkout -q --detach "$MAIN"
MOUT=$(GIT_AUTHOR_DATE=2026-12-16T00:00:00Z GIT_COMMITTER_DATE=2026-12-16T00:00:00Z \
  git -C "$SCR/merge" -c user.name=review -c user.email=review@invalid merge --no-edit "$HEAD" 2>&1); mrc=$?
echo "$MOUT" | head -3 | sed 's/^/merge: /'
check "$mrc" "git merge of head into pinned main: clean (exit 0, no conflicts)"
MSHA=$(git -C "$SCR/merge" rev-parse HEAD)
MTREE=$(git -C "$SCR/merge" rev-parse 'HEAD^{tree}')
echo "merge result $MSHA tree $MTREE (head tree $(git -C "$REPO" rev-parse "$HEAD^{tree}"))"
if [ "$MAIN" = "$BASE" ]; then
  check "$([ "$MSHA" = "$HEAD" ]; echo $?)" "main = base, so the merge is a fast-forward to head"
fi

step "3. trees and SHA-256 of the calibration inputs"
for t in base head merged; do
  mkdir -p "$SCR/$t"
  case $t in base) src=$BASE;; head) src=$HEAD;; merged) src=$MTREE;; esac
  # base lacks the files the PR adds; archive only what exists there
  mapfile -t have < <(git -C "$SCR/merge" ls-tree -r --name-only "$src" -- "${INPUTS[@]}")
  if [ ${#have[@]} -gt 0 ]; then git -C "$SCR/merge" archive "$src" "${have[@]}" | tar -x -C "$SCR/$t"; fi
  echo "$t ($src): ${#have[@]}/${#INPUTS[@]} input files present"
done
for f in "$JSONL" "$SPEC" "$DOC"; do
  for t in head merged; do
    echo "SHA256 $t $(cd "$SCR/$t" && sha256sum "$f")"
  done
  check "$(cmp -s "$SCR/head/$f" "$SCR/merged/$f"; echo $?)" "$f identical in head and merged"
done
for f in "${INPUTS[@]}"; do
  [ -f "$SCR/head/$f" ] || { check 1 "head has $f"; continue; }
  echo "SHA256 head $(cd "$SCR/head" && sha256sum "$f")"
done | grep -v -F -e "$JSONL" -e "$SPEC" -e "$DOC"

step "4. check.py on base (expected: exit 2, the PR adds the inputs)"
py "$HERE/check.py" "$SCR/base" > "$SCR/check-base.txt" 2>&1; brc=$?
red < "$SCR/check-base.txt"
check "$([ $brc -eq 2 ] && grep -q '^missing input: ' "$SCR/check-base.txt"; echo $?)" \
  "check.py on base exits 2 with 'missing input' (the calibration files are new in the PR)"

step "5. check.py on head"
py "$HERE/check.py" "$SCR/head" > "$SCR/check-head.txt" 2>&1; hrc=$?
red < "$SCR/check-head.txt"
check "$hrc" "check.py on head exit 0"
check "$(grep -qE '^RESULT checks=[0-9]+ match=[0-9]+ mismatch=0 not_derivable=[0-9]+ struct_fail=0$' "$SCR/check-head.txt"; echo $?)" \
  "head RESULT mismatch=0 struct_fail=0"
check "$([ "$(grep -c '^PCT ' "$SCR/check-head.txt")" -eq 52 ] && [ "$(grep -c '^PCT .* MATCH$' "$SCR/check-head.txt")" -eq 52 ]; echo $?)" \
  "52 recomputed p50/p95 values, 52 MATCH"
check "$([ "$(grep -cE '^FLOOR +[a-z_0-9]+ calibrated v1 .* MATCH$' "$SCR/check-head.txt")" -eq 13 ]; echo $?)" \
  "13 calibrated v1 floors MATCH"
echo "# verdicts by kind (head):"
awk '/^(STRUCT|DEF|PCT|FLOOR|CLAIM|CONST|STATEB) /{print $1, $NF}' "$SCR/check-head.txt" | sort | uniq -c | sed 's/^/#  /'

step "6. check.py on head merged onto main"
py "$HERE/check.py" "$SCR/merged" > "$SCR/check-merged.txt" 2>&1; mrc2=$?
tail -1 "$SCR/check-merged.txt"
check "$mrc2" "check.py on merged exit 0"
check "$(diff -q "$SCR/check-head.txt" "$SCR/check-merged.txt" >/dev/null; echo $?)" "merged output identical to head output"

step "7. mutants (hand-made corruptions of the head inputs)"
mkdir -p "$SCR/mut"
py "$HERE/mutants.py" "$SCR/head" "$SCR/mut" > "$SCR/mutants.txt" 2>&1; murc=$?
red < "$SCR/mutants.txt"
check "$murc" "mutants.py exit 0"
NM=$(grep -c '^MUTANT ' "$SCR/mutants.txt"); NK=$(grep -c '^MUTANT .* KILLED ' "$SCR/mutants.txt")
check "$([ "$NM" -ge 5 ] && [ "$NK" -eq "$NM" ]; echo $?)" "every mutant killed ($NK/$NM, card asks >= 5)"

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
