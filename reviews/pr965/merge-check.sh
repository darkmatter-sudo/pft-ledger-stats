#!/usr/bin/env bash
# Post-merge reconciliation of the PR #965 review. The PR merged (2026-12-31T08:40:55Z) after the recorded fresh
# clone (logs/02); this records the merge commit, its parents and time, and proves the reviewed spec text at the card
# head equals the spec text in the merge commit. Control: the same diff between the card BASE and the merge commit
# must be non-empty (+14 -5), so an empty head-vs-merge diff is not an artefact of the command.
# Read-only: git fetch of the public repo and `gh pr view` (no auth needed).
# Usage: merge-check.sh <postfiatl1v2 clone>
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8

PR=965
HEAD=116f0920264b59ce5db7ef191c4123d9179fff80 # card head (reviewed)
BASE=8287d3884db6763f35c2c62394a06934049b47aa # card base
SPEC=docs/specs/ledger-state-by-key-v1.md
UPSTREAM=https://github.com/postfiatorg/postfiatl1v2.git

[ $# -eq 1 ] || { echo "usage: $0 <postfiatl1v2 clone>" >&2; exit 2; }
for tool in git gh sha256sum grep sed cut; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
cd "$1" || exit 2

fails=0
check() { # <0|1> <text>
  if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi
}

echo "pr$PR merge reconciliation - $(date -u +%FT%TZ)"
echo "card pins: head $HEAD base $BASE"
echo "\$ gh pr view $PR -R postfiatorg/postfiatl1v2 --json state,headRefOid,mergeCommit,mergedAt"
PRJ=$(gh pr view "$PR" -R postfiatorg/postfiatl1v2 --json state,headRefOid,mergeCommit,mergedAt \
  -q '"state=\(.state) head=\(.headRefOid) merge=\(.mergeCommit.oid // "-") mergedAt=\(.mergedAt // "-")"')
rc=$?
echo "$PRJ"
check "$rc" "gh pr view answered"
MERGE=$(sed -n 's/.* merge=\([0-9a-f]\{40\}\) .*/\1/p' <<<"$PRJ")
grep -Eq '^state=MERGED ' <<<"$PRJ"; check $? "PR state MERGED"
grep -Fq " head=$HEAD " <<<"$PRJ"; check $? "final PR head == card head (no head movement before merge)"
[ -n "$MERGE" ]; check $? "merge commit reported"
[ -n "$MERGE" ] || { echo; echo "RESULT fails=$fails"; exit 1; }

git fetch -q "$UPSTREAM" "$HEAD" "$BASE" "$MERGE" main 2>/dev/null
git cat-file -e "$MERGE^{commit}"; check $? "merge commit fetched"
echo "\$ git log -1 --date=iso-strict-local --format='%H parents=%P committer=%cd author=%ad %s' MERGE   (TZ=UTC)"
git log -1 --date=iso-strict-local --format='%H parents=%P committer=%cd author=%ad %s' "$MERGE"
PARENTS=$(git log -1 --format=%P "$MERGE")
[ "$PARENTS" = "$BASE" ]; check $? "merge commit has one parent == card base (squash merge onto the base)"
MAIN=$(git ls-remote "$UPSTREAM" refs/heads/main | cut -f1)
git merge-base --is-ancestor "$MERGE" "$MAIN"; check $? "merge commit is on main (main $MAIN)"

echo "\$ git diff $HEAD $MERGE -- $SPEC"
OUT=$(git diff "$HEAD" "$MERGE" -- "$SPEC"); rc=$?
echo "${OUT:-(empty: no difference)}"
[ "$rc" -eq 0 ] && [ -z "$OUT" ]; check $? "reviewed spec text (card head) == spec text in merge commit"
echo "\$ git diff --stat $HEAD $MERGE   (whole tree)"
ALL=$(git diff --stat "$HEAD" "$MERGE")
echo "${ALL:-(empty: no difference)}"
[ -z "$ALL" ]; check $? "whole tree at merge == card head tree"
echo "tree head  $(git rev-parse "$HEAD^{tree}")"
echo "tree merge $(git rev-parse "$MERGE^{tree}")"
SH=$(git show "$HEAD:$SPEC" | sha256sum | cut -c1-64)
SM=$(git show "$MERGE:$SPEC" | sha256sum | cut -c1-64)
echo "spec sha256 head  $SH"
echo "spec sha256 merge $SM"
[ "$SH" = "$SM" ]; check $? "spec sha256 head == merge"

echo "\$ git diff --shortstat $BASE $MERGE -- $SPEC   (control: must be non-empty)"
CTL=$(git diff --shortstat "$BASE" "$MERGE" -- "$SPEC")
echo "$CTL"
grep -Eq '1 file changed, 14 insertions\(\+\), 5 deletions\(-\)$' <<<"$CTL"
check $? "control: base vs merge spec diff is the reviewed +14 -5 change"

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
