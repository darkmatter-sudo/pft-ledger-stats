#!/usr/bin/env bash
# Pins stage of the independent Linux review of postfiatorg/postfiatl1v2 PR #981 (secondfmaster, "cobalt: remember
# per-connection stored CHECK digests for 60s on Start 0/1"): records the live PR head and main, the task card pins
# (head cfa61446 on merge base 58758e58), the previous head d057d30c used for red/green, parents, diffstat, changed
# files, and fails if main has changed any reviewed file since the base. A head that moved past the pin is recorded
# as drift (commits listed, not reviewed). Read-only: git fetch of the public repo and `gh pr view`.
# Usage: pins.sh <postfiatl1v2 clone>
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8

PR=981
HEAD=cfa614461cc52e88dc629153dbcf90540b8a726f # card head
BASE=58758e58dbb74ca681310c08c2e1e2f871c3b04c # card base (main when the card was written)
PREV=d057d30ce # previous head (red/green target), must be HEAD^
PREV_FULL=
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
echo "card pins: head $HEAD base $BASE"
echo "\$ git ls-remote $UPSTREAM refs/heads/main refs/pull/$PR/head"
LS=$(git ls-remote "$UPSTREAM" refs/heads/main "refs/pull/$PR/head") || LS=
echo "$LS"
LIVEHEAD=$(awk -v r="refs/pull/$PR/head" '$2 == r {print $1}' <<<"$LS")
MAIN=$(awk '$2 == "refs/heads/main" {print $1}' <<<"$LS")
[ -n "$LIVEHEAD" ] && [ -n "$MAIN" ]; check $? "ls-remote returned PR head and main"
git fetch -q "$UPSTREAM" "$HEAD" "$BASE" "refs/pull/$PR/head" main 2>/dev/null
git cat-file -e "$HEAD^{commit}" && git cat-file -e "$BASE^{commit}"; check $? "both card pins fetched"
PREV_FULL=$(git rev-parse "$HEAD^1")
echo "previous head (HEAD^1) $PREV_FULL"
[ "${PREV_FULL#"$PREV"}" != "$PREV_FULL" ]; check $? "HEAD^1 is the previous PR head $PREV (red/green target)"
[ "$(git rev-parse "$PREV_FULL^1")" = "$BASE" ]; check $? "previous head sits directly on the card base"
# The author keeps pushing to the PR; the review stays on the card head, so a later live head is recorded as drift
# (card head must still be in its history), never silently reviewed.
# A rebase onto newer main is accepted only if the PR's own patch is byte-identical (same stable patch-id).
pid() { git diff "$1" "$2" | git patch-id --stable | awk '{print $1}'; }
CARDPID=$(pid "$BASE" "$HEAD")
echo "card patch-id $CARDPID"
if [ "$LIVEHEAD" = "$HEAD" ]; then
  check 0 "live PR head == card head"
elif git merge-base --is-ancestor "$HEAD" "$LIVEHEAD" 2>/dev/null; then
  check 0 "card head is an ancestor of the live PR head (live $LIVEHEAD)"
  echo "NOTE live PR head moved past the card head; commits after the card head (NOT covered by this review):"
  git log --format='  %H %cd %s' --date=format-local:'%FT%TZ' "$HEAD..$LIVEHEAD"
else
  LIVEBASE=$(git merge-base "$LIVEHEAD" "$MAIN")
  if [ "$LIVEBASE" = "$LIVEHEAD" ]; then
    # merged: the live head is in main, so merge-base is the head itself; take the PR's recorded base instead
    LIVEBASE=$(gh pr view "$PR" -R postfiatorg/postfiatl1v2 --json baseRefOid -q .baseRefOid 2>/dev/null) || LIVEBASE=
    echo "NOTE live PR head $LIVEHEAD is in main (PR merged); PR base from gh: ${LIVEBASE:-none}"
    [ -z "$LIVEBASE" ] || git cat-file -e "$LIVEBASE^{commit}" 2>/dev/null || git fetch -q "$UPSTREAM" "$LIVEBASE" 2>/dev/null
  fi
  LIVEPID=$(pid "$LIVEBASE" "$LIVEHEAD")
  echo "NOTE live PR head $LIVEHEAD was rebased onto $LIVEBASE; live patch-id $LIVEPID"
  git log --format='  %H %P %s' "$LIVEBASE..$LIVEHEAD"
  [ -n "$CARDPID" ] && [ "$CARDPID" = "$LIVEPID" ]
  check $? "rebased live PR patch is identical to the card patch (stable patch-id)"
fi

echo "\$ git merge-base HEAD BASE"
MB=$(git merge-base "$HEAD" "$BASE"); echo "$MB"
[ "$MB" = "$BASE" ]; check $? "merge base == card base"
echo "\$ git log --format='%H %P %s' BASE..HEAD"
git log --format='%H %P %s' "$BASE..$HEAD"
N=$(git rev-list --count "$BASE..$HEAD")
echo "commits in BASE..HEAD: $N"
echo "\$ git diff --stat BASE HEAD"
git diff --stat "$BASE" "$HEAD"
FILES=$(git diff --name-only "$BASE" "$HEAD")
NF=$(grep -c . <<<"$FILES")
SHORT=$(git diff --shortstat "$BASE" "$HEAD")
[ "$NF" -eq 5 ] && grep -q '2055 insertions(+), 29 deletions(-)' <<<"$SHORT"; check $? "diffstat = 5 files +2055 -29 (PR page)"
echo "\$ git diff --stat PREV HEAD (follow-up commit)"
git diff --stat "$PREV_FULL" "$HEAD"

# Merged PR: record the merge commit, check it brings exactly the card patch into main, and measure drift after it.
MERGE=$(gh pr view "$PR" -R postfiatorg/postfiatl1v2 --json mergeCommit -q '.mergeCommit.oid // empty' 2>/dev/null) || MERGE=
SINCE=$BASE
if [ -n "$MERGE" ]; then
  git cat-file -e "$MERGE^{commit}" 2>/dev/null || git fetch -q "$UPSTREAM" "$MERGE" 2>/dev/null
  echo "\$ merged: git log -1 --format='%H parents %P %s' MERGE"
  git log -1 --format='%H parents %P %s' "$MERGE"
  git merge-base --is-ancestor "$MERGE" "$MAIN"; check $? "merge commit $MERGE is in main"
  read -r _ P1 P2 _ <<<"$(git log -1 --format='%H %P' "$MERGE") x"
  [ "$P2" = "$HEAD" ]; check $? "merge commit's second parent == card head"
  MPID=$(pid "$MERGE^1" "$MERGE")
  echo "merge patch-id (MERGE^1..MERGE) $MPID"
  [ -n "$CARDPID" ] && [ "$CARDPID" = "$MPID" ]; check $? "merge brings exactly the card patch into main (stable patch-id)"
  if [ "$P1" = "$BASE" ]; then
    [ -z "$(git diff --name-only "$HEAD" "$MERGE")" ]; check $? "merge first parent == card base, so the merged tree == card head tree (git diff HEAD MERGE empty)"
  fi
  SINCE=$MERGE
fi
echo "\$ main drift since $([ "$SINCE" = "$BASE" ] && echo base || echo merge): git diff --name-only $SINCE MAIN"
DRIFT=$(git diff --name-only "$SINCE" "$MAIN")
echo "main $MAIN; files changed on main since then: $(grep -c . <<<"$DRIFT")"
OVER=$(comm -12 <(sort <<<"$FILES") <(sort <<<"$DRIFT"))
echo "PR files also changed on main since then: ${OVER:-none}"
[ -z "$OVER" ]; check $? "no reviewed file changed on main since $([ "$SINCE" = "$BASE" ] && echo the base || echo the merge)"

echo "\$ gh pr view $PR state/reviews/comments"
gh pr view "$PR" -R postfiatorg/postfiatl1v2 --json state,author,reviews,comments,headRefOid,mergedAt \
  -q '"state=\(.state) author=\(.author.login) head=\(.headRefOid) mergedAt=\(.mergedAt) reviews=\(.reviews|length) comments=\(.comments|length)"'

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
