#!/usr/bin/env bash
# Pins stage of the source-level review of postfiatorg/postfiatl1v2 PR #967 (secondfmaster, docs/operations/
# cobalt-v2-operator.md, aligned with merged main). Records the task card pins (head b0223ea7 on base e066ca43),
# the unmerged PR #964 head 1eec6da4 used for the exclusion check, the live PR heads, state and merge commit,
# main, the merge base, the diffstat, and every main commit since the base that touches the guide. A moved head or a merge is reported with its
# diff from the card head, not failed: the review stays pinned to the card head.
# Read-only: git ls-remote / fetch of the public repo and `gh pr view` (no auth needed).
# Usage: pins.sh <postfiatl1v2 clone>
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8

PR=967
HEAD=b0223ea76f157c931f1dcaae453e6783e06567e7 # card head
BASE=e066ca43528ac9e77a64a7e3576026af0212b0f9 # card base
SPEC=docs/operations/cobalt-v2-operator.md
PR964=1eec6da47d508b86de22c053d0563ce799e37740 # unmerged PR #964 head (card: exclusion check)
UPSTREAM=https://github.com/postfiatorg/postfiatl1v2.git

[ $# -eq 1 ] || { echo "usage: $0 <postfiatl1v2 clone>" >&2; exit 2; }
for tool in git gh awk grep; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
cd "$1" || exit 2

fails=0
check() { # <0|1> <text>
  if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi
}

echo "pr$PR pins - $(date -u +%FT%TZ)"
echo "card pins: head $HEAD base $BASE | PR #964 pin $PR964"
echo "\$ git ls-remote $UPSTREAM refs/heads/main refs/pull/$PR/head"
LS=$(git ls-remote "$UPSTREAM" refs/heads/main "refs/pull/$PR/head") || LS=
echo "$LS"
LIVEHEAD=$(awk -v r="refs/pull/$PR/head" '$2 == r {print $1}' <<<"$LS")
MAIN=$(awk '$2 == "refs/heads/main" {print $1}' <<<"$LS")
[ -n "$LIVEHEAD" ] && [ -n "$MAIN" ]; check $? "ls-remote returned PR head and main"
git fetch -q "$UPSTREAM" "$HEAD" "$BASE" "$PR964" "refs/pull/$PR/head" main 2>/dev/null
ok_pins() { git cat-file -e "$HEAD^{commit}" && git cat-file -e "$BASE^{commit}" && git cat-file -e "$PR964^{commit}"; }
ok_pins; check $? "card pins and the PR #964 pin fetched"
echo "\$ git ls-remote $UPSTREAM refs/pull/964/head"
L964=$(git ls-remote "$UPSTREAM" refs/pull/964/head | awk '{print $1}')
echo "${L964:-?} refs/pull/964/head"
if [ "$L964" = "$PR964" ]; then echo "live PR #964 head == pinned $PR964"
else echo "NOTE live PR #964 head is ${L964:-?} (exclusion check stays at the pinned $PR964)"; fi
git merge-base --is-ancestor "$BASE" "$PR964"; check $? "PR #964 pin descends from the card base"

echo "\$ gh pr view $PR -R postfiatorg/postfiatl1v2 --json state,headRefOid,baseRefOid,mergeCommit,mergedAt"
PRJ=$(gh pr view "$PR" -R postfiatorg/postfiatl1v2 --json state,headRefOid,baseRefOid,mergeCommit,mergedAt \
  -q '"state=\(.state) head=\(.headRefOid) base=\(.baseRefOid) merge=\(.mergeCommit.oid // "-") mergedAt=\(.mergedAt // "-")"')
rc=$?
echo "$PRJ"
check "$rc" "gh pr view answered"
if [ "$LIVEHEAD" = "$HEAD" ]; then
  echo "live PR head == card head"
else
  echo "NOTE live PR head MOVED to $LIVEHEAD (review stays at card head $HEAD)"
  git fetch -q "$UPSTREAM" "$LIVEHEAD" 2>/dev/null
  echo "\$ git log --format='%H %P %cI %s' HEAD..LIVEHEAD"
  git log --format='%H %P %cI %s' "$HEAD..$LIVEHEAD"
  echo "\$ git diff --stat HEAD LIVEHEAD"
  git diff --stat "$HEAD" "$LIVEHEAD"
fi
MERGE=$(sed -n 's/.* merge=\([0-9a-f]\{40\}\) .*/\1/p' <<<"$PRJ")
if [ -n "$MERGE" ]; then
  echo "NOTE PR merged as $MERGE"
  echo "\$ git diff --stat HEAD MERGE -- $SPEC"
  git diff --stat "$HEAD" "$MERGE" -- "$SPEC"
fi

echo "\$ git merge-base HEAD BASE"
MB=$(git merge-base "$HEAD" "$BASE"); echo "$MB"
[ "$MB" = "$BASE" ]; check $? "merge base == card base"
echo "\$ git log --format='%H %P %s' BASE..HEAD"
git log --format='%H %P %s' "$BASE..$HEAD"
echo "\$ git diff --stat BASE HEAD"
git diff --stat "$BASE" "$HEAD"
FILES=$(git diff --name-only "$BASE" "$HEAD")
SHORT=$(git diff --shortstat "$BASE" "$HEAD")
[ "$FILES" = "$SPEC" ] && grep -Eq '1 file changed, 74 insertions\(\+\), 22 deletions\(-\)$' <<<"$SHORT"
check $? "diffstat = 1 file ($SPEC) +74 -22"

echo "\$ git log --format='%H %cI %s' BASE..MAIN -- $SPEC   (main drift on the guide)"
DRIFT=$(git log --format='%H %cI %s' "$BASE..$MAIN" -- "$SPEC")
echo "${DRIFT:-(none)}"
echo "main commits since base: $(git rev-list --count "$BASE..$MAIN") (of which touching $SPEC: $(grep -c . <<<"$DRIFT"))"
if [ -n "$DRIFT" ]; then
  echo "NOTE main changed the guide after the base; review stays at the card pins"
  git diff --stat "$BASE" "$MAIN" -- "$SPEC"
fi
echo "guide sha256 base $(git show "$BASE:$SPEC" | sha256sum | cut -c1-64)"
echo "guide sha256 head $(git show "$HEAD:$SPEC" | sha256sum | cut -c1-64)"

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
