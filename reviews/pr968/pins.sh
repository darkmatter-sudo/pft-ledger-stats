#!/usr/bin/env bash
# Pins stage of the read-only re-derivation review of postfiatorg/postfiatl1v2 PR #968 (secondfmaster, "docs(evidence):
# merged-main (e066ca43) real-ext4 Cobalt v2 before/after benchmark"): records the live PR head and main, the task card
# pins (head 53d416a4 on base e066ca43), the head commits and their parents, the diffstat, whether main has drifted
# into any PR file since the base, the sha256 of the 4 after-run JSON files at the head and of the 4 before-run JSON
# files at the base (the pinned 2026-12-30 baseline the PR compares with), and that the baseline folder is untouched
# by the PR. A moved live head is reported, not failed: the review stays pinned to the card head.
# Read-only: git fetch / ls-remote of the public repo and `gh pr view` (no auth needed).
# Usage: pins.sh <postfiatl1v2 clone>
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8

PR=968
HEAD=53d416a4fa0d93cac61e2514d16862aac6445642 # card head
BASE=e066ca43528ac9e77a64a7e3576026af0212b0f9 # card base (main when the PR was opened)
UPSTREAM=https://github.com/postfiatorg/postfiatl1v2.git
AFTER=benchmarks/cobalt-v2-main-e066ca43-2026-12-31
BEFORE=benchmarks/cobalt-v2-load-2026-12-30
SCEN="off_20tps full_pruned_50_amend_20tps full_pruned_100_amend_20tps fault_max_flood_confirmed_20tps"

[ $# -eq 1 ] || { echo "usage: $0 <postfiatl1v2 clone>" >&2; exit 2; }
for tool in git gh awk grep sha256sum comm sort; do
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
ok() { git cat-file -e "$HEAD^{commit}" && git cat-file -e "$BASE^{commit}"; }
ok; check $? "both card pins fetched"
if [ "$LIVEHEAD" = "$HEAD" ]; then echo "live PR head == card head"; else echo "NOTE live PR head MOVED to $LIVEHEAD (review stays at card head $HEAD)"; fi

echo "\$ git merge-base HEAD BASE"
MB=$(git merge-base "$HEAD" "$BASE"); echo "$MB"
[ "$MB" = "$BASE" ]; check $? "merge base == card base"
echo "\$ git log --format='%H %P %s' BASE..HEAD"
git log --format='%H %P %s' "$BASE..$HEAD"
echo "commits in BASE..HEAD: $(git rev-list --count "$BASE..$HEAD")"
echo "\$ git diff --stat BASE HEAD"
git diff --stat "$BASE" "$HEAD"
FILES=$(git diff --name-only "$BASE" "$HEAD")
NF=$(grep -c . <<<"$FILES")
SHORT=$(git diff --shortstat "$BASE" "$HEAD")
diffstat_ok() { [ "$NF" -eq 5 ] && grep -q '966 insertions(+)$' <<<"$SHORT"; }
diffstat_ok; check $? "diffstat = 5 files +966 -0 ($SHORT)"

echo "\$ sha256 of the 4 after-run JSON files at the head pin (git show HEAD:path | sha256sum)"
n=0
for s in $SCEN; do
  f="$AFTER/$s.json"
  if grep -qxF "$f" <<<"$FILES"; then n=$((n + 1)); fi
  printf '%s  %s\n' "$(git show "$HEAD:$f" | sha256sum | cut -c1-64)" "$f"
done
[ "$n" -eq 4 ]; check $? "4 after-run JSON files are PR files ($n)"
DOC=docs/evidence/cobalt-v2-main-e066ca43-2026-12-31.md
grep -qxF "$DOC" <<<"$FILES"; check $? "evidence document $DOC is a PR file"
printf '%s  %s\n' "$(git show "$HEAD:$DOC" | sha256sum | cut -c1-64)" "$DOC"

echo "\$ sha256 of the 4 before-run JSON files at the base pin, and at the head (must be identical)"
same=0
for s in $SCEN; do
  f="$BEFORE/$s.json"
  b=$(git show "$BASE:$f" | sha256sum | cut -c1-64); h=$(git show "$HEAD:$f" | sha256sum | cut -c1-64)
  printf '%s  %s (base)\n%s  %s (head)\n' "$b" "$f" "$h" "$f"
  [ "$b" = "$h" ] && same=$((same + 1))
done
[ "$same" -eq 4 ]; check $? "4/4 before-run JSON files byte-identical at base and head ($same)"
OVERB=$(grep -c "^$BEFORE/" <<<"$FILES")
[ "$OVERB" -eq 0 ]; check $? "the PR changes no file in $BEFORE/ ($OVERB)"
echo "\$ git log -1 --format='%H %s' BASE -- $BEFORE/"
git log -1 --format='%H %s' "$BASE" -- "$BEFORE/"

echo "\$ main drift since base: git diff --name-only BASE MAIN"
DRIFT=$(git diff --name-only "$BASE" "$MAIN")
echo "main $MAIN; files changed on main since base: $(grep -c . <<<"$DRIFT")"
OVER=$(comm -12 <(sort <<<"$FILES") <(sort <<<"$DRIFT"))
echo "PR files also changed on main since base: ${OVER:-none}"
OVERB2=$(grep -c "^$BEFORE/" <<<"$DRIFT")
echo "baseline files changed on main since base: $OVERB2"

echo "\$ gh pr view $PR state/reviews/comments"
gh pr view "$PR" -R postfiatorg/postfiatl1v2 --json state,author,reviews,comments,headRefOid \
  -q '"state=\(.state) author=\(.author.login) head=\(.headRefOid) reviews=\(.reviews|length) comments=\(.comments|length)"'

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
