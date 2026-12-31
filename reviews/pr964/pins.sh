#!/usr/bin/env bash
# Pins stage of the independent Linux review of postfiatorg/postfiatl1v2 PR #964 (secondfmaster, "cobalt v2: close
# seven review follow-ups from PRs #955, #956, and #957"): records the live PR head and main, the task card pins
# (head 1e5eec93 on base e066ca43), the PR commits and their parents, the diffstat, changed files, whether main has
# drifted into any PR file since the base, and the merge: the PR was merged at the card head (merge commit 5c500a6a,
# 2026-12-31T15:11:09Z) before this review started, so the merge commit's tree is compared with the head's tree.
# Read-only: git fetch of the public repo and `gh pr view` (no auth needed).
# Usage: pins.sh <postfiatl1v2 clone>
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8

PR=964
HEAD=1e5eec933113491f38e8627f893045993298547b  # card head
BASE=e066ca43528ac9e77a64a7e3576026af0212b0f9  # card base (main merged into the PR at 1eec6da4)
MERGE=5c500a6ae16cd13f1f40fc0e876cafd46164c79d # merge commit of the PR on main
UPSTREAM=https://github.com/postfiatorg/postfiatl1v2.git

[ $# -eq 1 ] || { echo "usage: $0 <postfiatl1v2 clone>" >&2; exit 2; }
for tool in git gh awk grep comm sort; do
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
ok_ls() { [ -n "$LIVEHEAD" ] && [ -n "$MAIN" ]; }
ok_ls; check $? "ls-remote returned PR head and main"
git fetch -q "$UPSTREAM" "$HEAD" "$BASE" "$MERGE" "refs/pull/$PR/head" main 2>/dev/null
ok_pins() { git cat-file -e "$HEAD^{commit}" && git cat-file -e "$BASE^{commit}" && git cat-file -e "$MERGE^{commit}"; }
ok_pins; check $? "card pins and merge commit fetched"
[ "$LIVEHEAD" = "$HEAD" ]; check $? "live PR head == card head (no head drift; live $LIVEHEAD)"
if [ "$LIVEHEAD" != "$HEAD" ]; then
  echo "NOTE live PR head differs from the card head; commits after the card head (NOT covered by this review):"
  git log --format='  %H %cd %s' --date=format-local:'%FT%TZ' "$HEAD..$LIVEHEAD"
fi

echo "\$ git merge-base HEAD BASE"
MB=$(git merge-base "$HEAD" "$BASE"); echo "$MB"
[ "$MB" = "$BASE" ]; check $? "merge base == card base"
echo "\$ git log --format='%H %P %cd %s' BASE..HEAD"
git log --format='%H %P %cd %s' --date=format-local:'%FT%TZ' "$BASE..$HEAD"
N=$(git rev-list --count "$BASE..$HEAD")
echo "commits in BASE..HEAD: $N (incl. the merge of main $BASE at 1eec6da4)"
echo "\$ git diff --stat BASE HEAD"
git diff --stat "$BASE" "$HEAD"
FILES=$(git diff --name-only "$BASE" "$HEAD")
NF=$(grep -c . <<<"$FILES")
SHORT=$(git diff --shortstat "$BASE" "$HEAD")
ok_stat() { [ "$NF" -eq 16 ] && grep -q '3753 insertions(+), 147 deletions(-)' <<<"$SHORT"; }
ok_stat; check $? "diffstat = 16 files +3753 -147"

echo "\$ main drift since base: git diff --name-only BASE MAIN"
DRIFT=$(git diff --name-only "$BASE" "$MAIN")
echo "main $MAIN; files changed on main since base: $(grep -c . <<<"$DRIFT")"
OVER=$(comm -12 <(sort <<<"$FILES") <(sort <<<"$DRIFT"))
echo "PR files also changed on main since base: ${OVER:-none}"

echo "\$ merge: git log -1 --format='%H %P %cd %s' MERGE"
git log -1 --format='%H %P %cd %s' --date=format-local:'%FT%TZ' "$MERGE"
P2=$(git rev-parse "$MERGE^2")
[ "$P2" = "$HEAD" ]; check $? "merge commit's second parent == card head (merged exactly as reviewed)"
git merge-base --is-ancestor "$MERGE" "$MAIN"; check $? "merge commit is on main ($MAIN)"
echo "\$ git diff --stat HEAD MERGE"
git diff --stat "$HEAD" "$MERGE"
MFILES=$(git diff --name-only "$HEAD" "$MERGE")
MOVER=$(comm -12 <(sort <<<"$FILES") <(sort <<<"$MFILES"))
echo "PR files whose content differs between head and merge: ${MOVER:-none}"
[ -z "$MOVER" ]; check $? "every PR file is byte-identical at head and merge"
ok_rs() { ! grep -qE '\.rs$|Cargo\.(toml|lock)$' <<<"$MFILES"; }
ok_rs; check $? "head..merge changes no Rust source or Cargo file"

echo "\$ gh pr view $PR state/merge/reviews/comments"
gh pr view "$PR" -R postfiatorg/postfiatl1v2 --json state,author,mergedAt,mergeCommit,reviews,comments,headRefOid \
  -q '"state=\(.state) author=\(.author.login) head=\(.headRefOid) merged=\(.mergedAt) merge=\(.mergeCommit.oid) reviews=\(.reviews|length) comments=\(.comments|length)"'

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
