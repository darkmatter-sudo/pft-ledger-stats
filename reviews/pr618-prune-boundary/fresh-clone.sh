#!/usr/bin/env bash
# Fresh anonymous check of the published PR #618 review: clone darkmatter-sudo/pft-ledger-stats at a
# pinned commit with no credentials, verify reviews/pr618-prune-boundary/SHA256SUMS, then use the CLONED
# l1v2-cargo.sh to run the PR's test at head 95585e6 from an anonymous postfiatl1v2 clone in an empty
# target dir, and confirm every published file of this folder returns HTTP 200 as a raw URL pinned to
# the commit. Clones live under ~/.cache (/tmp is noexec here) and are removed afterwards.
# Usage: fresh-clone.sh <pft-ledger-stats-commit-sha>   (prints to stdout; the caller tees it to a log)
set -uo pipefail
export TZ=UTC
PIN=${1:?usage: fresh-clone.sh <commit-sha>}
REPO=https://github.com/darkmatter-sudo/pft-ledger-stats.git
RAW=https://raw.githubusercontent.com/darkmatter-sudo/pft-ledger-stats
DIR=reviews/pr618-prune-boundary
HEAD_SHA=95585e65a7ac66bee97a1cdccc902396844e668a
TEST=tests::history_prune_plan_refuses_a_boundary_that_removes_no_block
FAILS=0
check() { local what=$1; shift
  if "$@"; then echo "CHECK ok   $what"; else echo "CHECK FAIL $what"; FAILS=$((FAILS + 1)); fi; }
anon_clone() { GIT_TERMINAL_PROMPT=0 git -c credential.helper= clone -q "$@"; }
WORK=$(mktemp -d "$HOME/.cache/pr618fresh.XXXXXX")
TGT=pr618-fresh-$(basename "$WORK")
trap 'rm -rf "$WORK" "$HOME/.cache/$TGT"' EXIT

echo "pr618-prune-boundary fresh clone - $(date -u +%FT%TZ) - $REPO @ $PIN"
echo "## 1. anonymous clone of the review repo, checksums"
echo "\$ git clone -q $REPO <tmp>/stats && git -C <tmp>/stats checkout -q $PIN"
if ! { anon_clone "$REPO" "$WORK/stats" && git -C "$WORK/stats" checkout -q "$PIN"; }; then echo "clone failed"; exit 1; fi
check "HEAD = $PIN" [ "$(git -C "$WORK/stats" rev-parse HEAD)" = "$PIN" ]
echo "\$ (cd $DIR && sha256sum -c SHA256SUMS)"
(cd "$WORK/stats/$DIR" && sha256sum -c SHA256SUMS); rc=$?
check "sha256sum -c SHA256SUMS exit 0" [ $rc = 0 ]
check "SHA256SUMS lists every other file of the folder" \
  diff <(cd "$WORK/stats/$DIR" && git ls-files | grep -vx SHA256SUMS | sort) \
       <(awk '{print $2}' "$WORK/stats/$DIR/SHA256SUMS" | sed 's/^\*//' | sort)

echo "## 2. PR #618 test at head, from an anonymous postfiatl1v2 clone, empty target dir"
echo "\$ git clone -q https://github.com/postfiatorg/postfiatl1v2.git <tmp>/l1v2 && fetch pull/618/head && checkout $HEAD_SHA"
if ! { anon_clone https://github.com/postfiatorg/postfiatl1v2.git "$WORK/l1v2" \
  && git -C "$WORK/l1v2" fetch -q origin pull/618/head \
  && git -C "$WORK/l1v2" checkout -q "$HEAD_SHA"; }; then echo "l1v2 clone failed"; exit 1; fi
check "l1v2 HEAD = $HEAD_SHA" [ "$(git -C "$WORK/l1v2" rev-parse HEAD)" = "$HEAD_SHA" ]
echo "\$ $DIR/l1v2-cargo.sh <tmp>/l1v2 <empty target> test --locked -p postfiat-node --lib $TEST -- --exact --test-threads 1"
t0=$(date +%s)
bash "$WORK/stats/$DIR/l1v2-cargo.sh" "$WORK/l1v2" "$TGT" test --locked -p postfiat-node --lib "$TEST" \
  -- --exact --test-threads 1 > "$WORK/test.txt" 2>&1; rc=$?
grep -E '^(test |running |test result:|error)' "$WORK/test.txt"
echo "# exit=$rc seconds=$(( $(date +%s) - t0 ))"
check "PR test at head: 1 passed, 0 failed" grep -q '^test result: ok. 1 passed; 0 failed' "$WORK/test.txt"

echo "## 3. raw URLs pinned to $PIN (unauthenticated)"
while read -r f; do
  code=$(curl -s -o /dev/null -w '%{http_code}' "$RAW/$PIN/$DIR/$f")
  echo "$code $RAW/$PIN/$DIR/$f"
  [ "$code" = 200 ] || { echo "CHECK FAIL raw $f -> $code"; FAILS=$((FAILS + 1)); }
done < <(git -C "$WORK/stats/$DIR" ls-files)
echo "# raw URLs checked: $(git -C "$WORK/stats/$DIR" ls-files | wc -l)"

echo
echo "FRESH CLONE $PIN failures=$FAILS"
[ "$FAILS" = 0 ]
