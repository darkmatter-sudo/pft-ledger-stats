#!/usr/bin/env bash
# Pins stage of the independent Linux review of postfiatorg/postfiatl1v2 PR #960 (secondfmaster, "cobalt v2: reproducible
# 6-process load benchmark harness and Issue #925 Item #2 evidence"): records the live PR head and main, the task card
# pins (head 160571cf on merge base 7ab5b1a8), the head commit's parents, diffstat, changed files, whether main has
# drifted into any PR file since the base, and the sha256 of every committed benchmark JSON at the head pin. A moved
# live head is reported, not failed: the review stays pinned to the card head. Read-only: git fetch of the public repo and `gh pr view` (no auth needed).
# Usage: pins.sh <postfiatl1v2 clone>
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8

PR=960
HEAD=160571cfdf7ba13cf2ed31bfd8480b4934292ff5 # card head
BASE=7ab5b1a8b00f258e249d877b927b1880b7f7113f # card merge base (main when the PR was opened)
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
if [ "$LIVEHEAD" = "$HEAD" ]; then echo "live PR head == card head"; else echo "NOTE live PR head MOVED to $LIVEHEAD (review stays at card head $HEAD)"; fi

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
[ "$NF" -eq 19 ] && grep -q '6719 insertions(+)$' <<<"$SHORT"; check $? "diffstat = 19 files +6719 -0"

echo "\$ sha256 of every benchmark JSON at the head pin (git show HEAD:path | sha256sum)"
JSONS=$(grep -E '^benchmarks/cobalt-v2-load-2026-12-30/[^/]+\.json$' <<<"$FILES")
NJ=$(grep -c . <<<"$JSONS")
while read -r f; do
  printf '%s  %s\n' "$(git show "$HEAD:$f" | sha256sum | cut -c1-64)" "$f"
done <<<"$JSONS"
[ "$NJ" -eq 17 ]; check $? "17 benchmark JSON files at head (found $NJ)"
DOC=docs/evidence/cobalt-v2-load-2026-12-30.md
grep -qxF "$DOC" <<<"$FILES"; check $? "evidence document $DOC is a PR file"
printf '%s  %s\n' "$(git show "$HEAD:$DOC" | sha256sum | cut -c1-64)" "$DOC"

echo "\$ main drift since base: git diff --name-only BASE MAIN"
DRIFT=$(git diff --name-only "$BASE" "$MAIN")
echo "main $MAIN; files changed on main since base: $(grep -c . <<<"$DRIFT")"
OVER=$(comm -12 <(sort <<<"$FILES") <(sort <<<"$DRIFT"))
echo "PR files also changed on main since base: ${OVER:-none}"

echo "\$ gh pr view $PR state/reviews/comments"
gh pr view "$PR" -R postfiatorg/postfiatl1v2 --json state,author,reviews,comments,headRefOid \
  -q '"state=\(.state) author=\(.author.login) head=\(.headRefOid) reviews=\(.reviews|length) comments=\(.comments|length)"'

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
