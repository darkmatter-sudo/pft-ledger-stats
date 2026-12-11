#!/usr/bin/env bash
# Fresh anonymous check of the published PR #659 review: clone darkmatter-sudo/pft-ledger-stats at a
# pinned commit with no credentials, verify reviews/pr659-reveal-pruning/SHA256SUMS, then use the CLONED
# l1v2-cargo.sh and tests/ to re-run the #376 attack test from an anonymous postfiatl1v2 clone in empty
# target dirs: RED side at the parent a7927494, GREEN side at the merge 13437877. Finally confirm every
# published file of this folder returns HTTP 200 as a raw URL pinned to the commit.
# Clones live under ~/.cache (/tmp is noexec here) and are removed afterwards.
# Usage: fresh-clone.sh <pft-ledger-stats-commit-sha>   (prints to stdout; the caller tees it to a log)
set -uo pipefail
export TZ=UTC
PIN=${1:?usage: fresh-clone.sh <commit-sha>}
REPO=https://github.com/darkmatter-sudo/pft-ledger-stats.git
RAW=https://raw.githubusercontent.com/darkmatter-sudo/pft-ledger-stats
DIR=reviews/pr659-reveal-pruning
PARENT=a7927494730d42e81c1fbded3461f0d4f2268e9b
MERGE=134378772d7c3fbeac00d19799a1099af4ea8ce6
V2=crates/execution/src/fastpay_recovery_v2_tests.rs
ANCHOR='    use postfiat_crypto_provider::{bytes_to_hex, ml_dsa_65_keygen_from_seed, MlDsa65KeyPair};'
P=owned_transfer_recovery_tests::recovery_v2::pr659_review
export L1V2_JOBS=1
FAILS=0
check() { local what=$1; shift
  if "$@"; then echo "CHECK ok   $what"; else echo "CHECK FAIL $what"; FAILS=$((FAILS + 1)); fi; }
anon_clone() { GIT_TERMINAL_PROMPT=0 git -c credential.helper= clone -q "$@"; }
WORK=$(mktemp -d "$HOME/.cache/pr659fresh.XXXXXX"); chmod 755 "$WORK"
TGT=pr659-fresh-$(basename "$WORK")
trap 'rm -rf "$WORK" "$HOME/.cache/$TGT-red" "$HOME/.cache/$TGT-green"' EXIT

echo "pr659-reveal-pruning fresh clone - $(date -u +%FT%TZ) - $REPO @ $PIN"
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

echo "## 2. #376 attack test from the cloned tests/, anonymous postfiatl1v2 clone, empty target dirs"
echo "\$ git clone -q https://github.com/postfiatorg/postfiatl1v2.git <tmp>/l1v2"
anon_clone https://github.com/postfiatorg/postfiatl1v2.git "$WORK/l1v2" || { echo "l1v2 clone failed"; exit 1; }
for side in red:"$PARENT":pr659_attack_parent.rs:pr659_attack_full_reveal_table_halts_new_reveals \
  green:"$MERGE":pr659_review_tests.rs:pr659_attack_full_reveal_table_recovers_after_activation; do
  IFS=: read -r name sha file test <<< "$side"
  echo "--- $name: $sha + tests/pr659_setup.rs tests/$file"
  git -C "$WORK/l1v2" worktree add -q --detach "$WORK/$name" "$sha" || { echo "worktree failed"; exit 1; }
  check "$name: HEAD = $sha" [ "$(git -C "$WORK/$name" rev-parse HEAD)" = "$sha" ]
  cp "$WORK/stats/$DIR/tests/pr659_setup.rs" "$WORK/stats/$DIR/tests/$file" "$WORK/$name/crates/execution/src/"
  n=$(grep -cxF "$ANCHOR" "$WORK/$name/$V2")
  check "$name: include anchor found once in $V2" [ "$n" = 1 ]
  ANCHOR="$ANCHOR" INC="    include!(\"$file\");" python3 -I -c '
import os, sys
p = sys.argv[1]; a = os.environ["ANCHOR"] + "\n"; s = open(p).read()
open(p, "w").write(s.replace(a, a + os.environ["INC"] + "\n", 1))' "$WORK/$name/$V2"
  echo "\$ git -C <tmp>/$name diff --stat; git -C <tmp>/$name status --short"
  git -C "$WORK/$name" diff --stat
  git -C "$WORK/$name" status --short
  echo "\$ $DIR/l1v2-cargo.sh <tmp>/$name <empty target> test -p postfiat-execution --lib $P::$test -- --exact --nocapture"
  t0=$(date +%s)
  bash "$WORK/stats/$DIR/l1v2-cargo.sh" "$WORK/$name" "$TGT-$name" test -p postfiat-execution --lib "$P::$test" \
    -- --exact --nocapture > "$WORK/$name.txt" 2>&1; rc=$?
  grep -E '^(running [0-9]|test result:|error(\[|:)|PR659 )|^test .* \.\.\. ' "$WORK/$name.txt"
  echo "# exit=$rc seconds=$(( $(date +%s) - t0 ))"
  check "$name: 1 passed, 0 failed" grep -q '^test result: ok. 1 passed; 0 failed' "$WORK/$name.txt"
  rm -rf "${HOME:?}/.cache/$TGT-$name"
done
check "red: full table (4096 reveals, 4096 decided fences) refuses the new reveal" \
  grep -qx 'PR659 parent: reveals=4096 fences=4096 new reveal at 102 -> ResourceLimitExceeded' "$WORK/red.txt"
check "green: after activation the table is pruned and the new reveal accepted" \
  grep -qx 'PR659 merge: after activation at 102 reveals=1 fences=0 new reveal accepted' "$WORK/green.txt"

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
