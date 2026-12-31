#!/usr/bin/env bash
# Fresh anonymous check of the published PR #962 review: clone darkmatter-sudo/pft-ledger-stats at a pinned commit
# with no credentials, verify reviews/pr962/SHA256SUMS and the recorded results in logs/, clone
# postfiatorg/postfiatl1v2 anonymously and confirm the card pins, the 4-file diff, that the later PR head 06d0b76c is a
# direct child of the card head touching only sync_tests.rs and that 699f1077 (pushed after the review pins, not
# reviewed) is a direct child of 06d0b76c, printing its diffstat; re-run claims.sh (claim audit) and its controls
# against the anonymous clone; then confirm every published file of this folder returns HTTP 200 as a raw URL pinned
# to the commit and is byte-identical to the clone, and (if given) that the PR review returns HTTP 200 and is a
# COMMENTED review.
# No rebuild: build + suites + mutants take hours at -j1 in 3-CPU containers; the recorded logs in logs/ are the build
# and test evidence, and section B proves the pins and lines they cite are what a reader gets today.
# Clones live under ~/.cache (/tmp is noexec here) and are removed afterwards.
# Usage: fresh-clone.sh <pft-ledger-stats-commit-sha> [<review id>]   (stdout; tee it)
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8
PIN=${1:?usage: fresh-clone.sh <commit-sha> [<review id>]}
REV=${2:-}
REPO=https://github.com/darkmatter-sudo/pft-ledger-stats.git
L1=https://github.com/postfiatorg/postfiatl1v2.git
RAW=https://raw.githubusercontent.com/darkmatter-sudo/pft-ledger-stats
DIR=reviews/pr962
HEAD=163138462d652d44fac59dfb20dd2d243d5b3563 # card head
BASE=7ab5b1a8b00f258e249d877b927b1880b7f7113f # card merge base
NEWHEAD=06d0b76c58db8a4a84cd6c60f445e2254b8ce236 # PR head pushed 2026-12-31T03:40Z (+1 test)
NEWHEAD2=699f10777ca59c398dbe47d8d65a52b6e2f90426 # PR head pushed 2026-12-31T07:17Z (8 files; NOT covered by this review)
NEWHEAD3=0e0c8913f19869a50286e037019819f9f5d277c1 # PR head pushed 2026-12-31T09:36Z (NOT covered by this review)
# recorded logs that must end 'RESULT fails=0' (08-claims-controls must end 'CONTROL RESULT ok' instead)
RECLOGS=${RECLOGS:-01-pins 02-callsites 03-build 04-tests 05-timing 06-mutants 07-claims 09-m8-kill}
for tool in git curl sha256sum awk sed grep diff python3 cmp; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
FAILS=0
check() { local what=$1; shift
  if "$@"; then echo "CHECK ok   $what"; else echo "CHECK FAIL $what"; FAILS=$((FAILS + 1)); fi; }
anon_git() { GIT_TERMINAL_PROMPT=0 git -c credential.helper= "$@"; }
mkdir -p "$HOME/.cache"
WORK=$(mktemp -d "$HOME/.cache/pr962fresh.XXXXXX"); chmod 755 "$WORK"
trap 'chmod -R u+w "$WORK" 2>/dev/null; rm -rf "$WORK"' EXIT

echo "pr962 fresh clone - $(date -u +%FT%TZ) - $REPO @ $PIN"
echo "## A. anonymous clone of the review repo, checksums, recorded results"
echo "\$ git clone -q $REPO <tmp>/pls && git -C <tmp>/pls checkout -q $PIN"
if ! { anon_git clone -q "$REPO" "$WORK/pls" && git -C "$WORK/pls" checkout -q "$PIN"; }; then echo "clone failed"; exit 1; fi
check "HEAD = $PIN" [ "$(git -C "$WORK/pls" rev-parse HEAD)" = "$PIN" ]
D=$WORK/pls/$DIR
echo "\$ (cd $DIR && sha256sum -c SHA256SUMS)"
(cd "$D" && sha256sum -c SHA256SUMS); rc=$?
check "sha256sum -c SHA256SUMS exit 0" [ $rc = 0 ]
check "SHA256SUMS lists every other file of the folder" \
  diff <(cd "$D" && git ls-files | grep -vx SHA256SUMS | sort) \
       <(awk '{print $2}' "$D/SHA256SUMS" | sed 's/^\*//' | sort)
for log in $RECLOGS; do
  check "logs/$log.log ends RESULT fails=0" [ "$(grep '^RESULT ' "$D/logs/$log.log" | tail -n 1)" = "RESULT fails=0" ]
done
check "logs/08-claims-controls.log ends CONTROL RESULT ok" grep -q '^CONTROL RESULT ok' "$D/logs/08-claims-controls.log"
# Each log header names the scripts it ran as <file>=<first 16 hex of sha256>; they must match the files at PIN.
bundle_matches() { # <log>
  local pairs n=0 name hex f
  pairs=$(grep '^bundle' "$1" | grep -oE '[A-Za-z0-9_.-]+\.(sh|py|rs)=[0-9a-f]{16}') || return 1
  for pr in $pairs; do
    name=${pr%%=*}; hex=${pr#*=}; f=$D/$name; [ -f "$f" ] || f=$D/edge/$name
    [ "$(sha256sum "$f" | cut -c1-16)" = "$hex" ] || { echo "  $name: log $hex != file $(sha256sum "$f" | cut -c1-16)"; return 1; }
    n=$((n + 1))
  done
  echo "  $(basename "$1"): $n script hash(es) match"; [ $n -gt 0 ]
}
for log in $RECLOGS 08-claims-controls; do
  check "logs/$log.log ran the scripts committed at PIN" bundle_matches "$D/logs/$log.log"
done

echo "## B. anonymous postfiatl1v2 clone: pins, diff, later head, claim audit"
echo "\$ git clone -q --filter=blob:none $L1 <tmp>/l1 && git fetch -q origin pull/962/head:pr962"
anon_git clone -q --filter=blob:none "$L1" "$WORK/l1" || { echo "postfiatl1v2 clone failed"; exit 1; }
p() { git -C "$WORK/l1" "$@"; }
anon_git -C "$WORK/l1" fetch -q origin pull/962/head:pr962 || { echo "PR fetch failed"; exit 1; }
for s in $HEAD $BASE $NEWHEAD $NEWHEAD2 $NEWHEAD3; do check "commit $s present" p cat-file -e "$s^{commit}"; done
check "merge-base(card head, card base) = card base" [ "$(p merge-base $HEAD $BASE)" = $BASE ]
echo "  pull/962/head = $(p rev-parse pr962)"
echo "\$ git diff --shortstat $BASE $HEAD"
p diff --shortstat $BASE $HEAD
check "base..head = 4 files, +541 -41" [ "$(p diff --shortstat $BASE $HEAD)" = \
  " 4 files changed, 541 insertions(+), 41 deletions(-)" ]
check "later head $NEWHEAD is a direct child of the card head" [ "$(p rev-parse $NEWHEAD^)" = $HEAD ]
check "card head..later head touches only crates/consensus_cobalt/src/v2/sync_tests.rs" \
  [ "$(p diff --name-only $HEAD $NEWHEAD)" = crates/consensus_cobalt/src/v2/sync_tests.rs ]
check "later head $NEWHEAD2 is a direct child of $NEWHEAD (drift recorded, not reviewed)" [ "$(p rev-parse $NEWHEAD2^)" = $NEWHEAD ]
echo "\$ git diff --stat $NEWHEAD $NEWHEAD2   (outside the review pins)"
p diff --stat $NEWHEAD $NEWHEAD2
check "later head $NEWHEAD3 is a direct child of $NEWHEAD2 (drift recorded, not reviewed)" [ "$(p rev-parse $NEWHEAD3^)" = $NEWHEAD2 ]
echo "\$ git diff --stat $NEWHEAD2 $NEWHEAD3   (outside the review pins)"
p diff --stat $NEWHEAD2 $NEWHEAD3
echo "\$ bash $DIR/claims.sh <tmp>/l1"
bash "$D/claims.sh" "$WORK/l1" > "$WORK/claims.out"; rc=$?
grep -E '^(CHECK FAIL|UNSUPPORTED|claims|RESULT)' "$WORK/claims.out"
check "claims.sh against the anonymous clone exits 0" [ $rc = 0 ]
echo "\$ bash $DIR/claims.sh <tmp>/l1 $DIR/claims-controls.tsv   (wrong rows: every one must FAIL)"
bash "$D/claims.sh" "$WORK/l1" "$D/claims-controls.tsv" > "$WORK/controls.out"; rc=$?
grep -E '^(CHECK|RESULT)' "$WORK/controls.out"
controls_ok() {
  [ "$1" = 1 ] && [ "$(grep -c '^CHECK ok' "$WORK/controls.out")" = 0 ] &&
    [ "$(grep -c '^CHECK FAIL' "$WORK/controls.out")" = "$(grep -cv '^#' "$D/claims-controls.tsv")" ]
}
check "claims controls: exit 1 and every control row FAILs" controls_ok $rc

echo "## D. raw URLs pinned to $PIN (unauthenticated)"
while read -r f; do
  code=$(curl -s -o "$WORK/raw.bin" -w '%{http_code}' "$RAW/$PIN/$DIR/$f")
  same=no; cmp -s "$WORK/raw.bin" "$D/$f" && same=identical
  echo "$code $same $RAW/$PIN/$DIR/$f"
  if [ "$code" != 200 ] || [ $same != identical ]; then echo "CHECK FAIL raw $f -> $code $same"; FAILS=$((FAILS + 1)); fi
done < <(git -C "$D" ls-files)
echo "# raw URLs checked: $(git -C "$D" ls-files | wc -l)"

if [ -n "$REV" ]; then
  echo "## E. PR #962 review $REV (unauthenticated)"
  for u in "https://github.com/postfiatorg/postfiatl1v2/pull/962#pullrequestreview-$REV" \
           "https://api.github.com/repos/postfiatorg/postfiatl1v2/pulls/962/reviews/$REV"; do
    code=$(curl -s -o /dev/null -w '%{http_code}' "$u"); echo "$code $u"
    [ "$code" = 200 ] || { echo "CHECK FAIL review URL -> $code"; FAILS=$((FAILS + 1)); }
  done
  curl -s -o "$WORK/review.json" "https://api.github.com/repos/postfiatorg/postfiatl1v2/pulls/962/reviews/$REV"
  python3 -I -c '
import json, sys
r = json.load(open(sys.argv[1], encoding="utf-8"))
print("review state=%s user=%s commit_id=%s submitted_at=%s" % (r["state"], r["user"]["login"], r["commit_id"], r["submitted_at"]))
for n, line in enumerate(r["body"].splitlines(), 1):
    print("review body L%d: %s" % (n, line))' "$WORK/review.json"
  check "PR #962 review is COMMENTED by darkmatter-sudo" python3 -I -c '
import json, sys
r = json.load(open(sys.argv[1], encoding="utf-8"))
sys.exit(r["state"] != "COMMENTED" or r["user"]["login"] != "darkmatter-sudo")' "$WORK/review.json"
  check "review body discloses the AI coding agent" grep -q 'AI coding agent operated by darkmatter-sudo' "$WORK/review.json"
fi

echo
echo "FRESH CLONE $PIN fails=$FAILS"
[ "$FAILS" = 0 ]
