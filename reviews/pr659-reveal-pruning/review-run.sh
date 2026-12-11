#!/usr/bin/env bash
# Recorded verification of postfiatorg/postfiatl1v2 PR #659 (squash merge 13437877, "add governed
# deterministic pruning for version fences and recovery reveals") against open issue #376 (a full
# FastPay recovery reveal table, 4,096 rows, refuses every later reveal).
#   0. live-node guard (before): read-only docker inspect of the validator and sentry node containers
#   1. anonymous postfiatl1v2 clone; merge commit and its only parent; toolchain from rust-toolchain.toml;
#      per-suite counts at both commits (one cargo job, 4 GiB throwaway rust container, l1v2-cargo.sh):
#      postfiat-execution lib filters owned_transfer, recovery_v2::fastpay_pruning::, recovery_v2::
#      (the module of fastpay_recovery_v2_tests.rs) and postfiat-types filter fastpay
#   2. out-of-tree #376 attack test (tests/): RED at the parent (full table, every lock decided, a new
#      valid reveal is ResourceLimitExceeded), GREEN at the merge (same refusal before activation;
#      after the activation block the decided locks are pruned and the new reveal is accepted)
#   3. named safety tests at the merge (undecided/unfenced reveal retained, decided-lock reveal pruned,
#      reveal on a spent input pruned, byte-identical pre-activation replay); mutation M1 removes only
#      #659's reveal-pruning block (mutate.py prints the exact diff), mutation M2 (control) prunes every
#      reveal; the failing sets are compared with the expected ones
#   4. rustfmt --check of the out-of-tree tests; live-node guard (after); cleanup
# Usage: review-run.sh   (prints to stdout; the caller tees it to a log)
set -uo pipefail
export TZ=UTC
PARENT=a7927494730d42e81c1fbded3461f0d4f2268e9b
MERGE=134378772d7c3fbeac00d19799a1099af4ea8ce6
L1V2=https://github.com/postfiatorg/postfiatl1v2.git
V2=crates/execution/src/fastpay_recovery_v2_tests.rs
ANCHOR='    use postfiat_crypto_provider::{bytes_to_hex, ml_dsa_65_keygen_from_seed, MlDsa65KeyPair};'
P=owned_transfer_recovery_tests::recovery_v2::pr659_review
HERE=$(cd "$(dirname "$0")" && pwd)
WORK=$(mktemp -d "$HOME/.cache/pr659rec.XXXXXX"); chmod 755 "$WORK"
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
CARGO="$HERE/l1v2-cargo.sh"
IMG=rust:1.95.0-bookworm
export L1V2_JOBS=1
FAILS=0
x() { printf '$'; printf ' %q' "$@"; printf '\n'; "$@"; rc=$?; echo "# exit=$rc"; [ $rc = 0 ] || FAILS=$((FAILS + 1)); return $rc; }
check() { local what=$1; shift
  if "$@"; then echo "CHECK ok   $what"; else echo "CHECK FAIL $what"; FAILS=$((FAILS + 1)); fi; }
tgt() { echo "pr659-rec-$STAMP-$1"; }
# cargo_test <tree> <target> <name> <cargo test args...>: full output kept in $WORK/<name>.txt
cargo_test() {
  local tree=$1 t=$2 name=$3 t0 rc; shift 3; t0=$(date +%s)
  echo "\$ l1v2-cargo.sh <work>/$tree $t test $*"
  "$CARGO" "$WORK/$tree" "$t" test "$@" > "$WORK/$name.txt" 2>&1; rc=$?
  grep -E '^(running [0-9]|test result:|error(\[|:)|PR659 )|^test .* \.\.\. (FAILED|ignored)$' "$WORK/$name.txt"
  grep -E "^thread '.*' \([0-9]+\) panicked at|^thread '.*' panicked at" "$WORK/$name.txt" | sed 's/ ([0-9]*) panicked/ panicked/'
  echo "# exit=$rc seconds=$(( $(date +%s) - t0 ))"
  return 0
}
# sums of every "test result" line of a cargo test output: passed failed ignored
counts() { awk '/^test result:/ { for (i = 1; i <= NF; i++) { if ($(i+1) ~ /^passed;/) p += $i; if ($(i+1) ~ /^failed;/) f += $i; if ($(i+1) ~ /^ignored;/) g += $i } }
  END { printf "%d %d %d\n", p, f, g }' "$WORK/$1.txt"; }
failed_set() { sed -n 's/^test \(.*\) \.\.\. FAILED$/\1/p' "$WORK/$1.txt" | sort; }
live() {
  echo "# live node containers ($1): read-only docker inspect (no exec, stop or restart)"
  docker inspect -f '{{.Name}} id={{.Id}} started={{.State.StartedAt}} restarts={{.RestartCount}} running={{.State.Running}}' postfiatd | tee "$WORK/live-$1-validator.txt"
  ssh relay "docker inspect -f '{{.Name}} id={{.Id}} started={{.State.StartedAt}} restarts={{.RestartCount}} running={{.State.Running}}' postfiatd-sentry" </dev/null | tee "$WORK/live-$1-sentry.txt"
}
# tree <name> <commit> <test file...>: worktree of the anonymous clone, optional out-of-tree tests
tree() {
  local name=$1 sha=$2 n; shift 2
  git -C "$WORK/l1v2" worktree add -q --detach "$WORK/$name" "$sha" || { echo "worktree $name failed"; FAILS=$((FAILS + 1)); return 1; }
  [ $# -gt 0 ] || return 0
  cp "$HERE/tests/pr659_setup.rs" "$@" "$WORK/$name/crates/execution/src/"
  n=$(grep -cxF "$ANCHOR" "$WORK/$name/$V2")
  check "$name: include anchor found once in $V2" [ "$n" = 1 ]
  ANCHOR="$ANCHOR" INC="    include!(\"$(basename "${@: -1}")\");" python3 -I -c '
import os, sys
p = sys.argv[1]; a = os.environ["ANCHOR"] + "\n"; s = open(p).read()
open(p, "w").write(s.replace(a, a + os.environ["INC"] + "\n", 1))' "$WORK/$name/$V2"
  echo "\$ git -C <work>/$name diff; git -C <work>/$name status --short"
  git -C "$WORK/$name" diff
  git -C "$WORK/$name" status --short
}

echo "# task_e654 PR #659 verification run start $(date -u +%FT%TZ)"
for f in review-run.sh l1v2-cargo.sh mutate.py tests/pr659_setup.rs tests/pr659_attack_parent.rs tests/pr659_review_tests.rs; do
  echo "# script sha256 $(sha256sum "$HERE/$f" | cut -c1-64) $f"
done
x nproc
echo "## 0. live-node guard (before)"
live before

echo "## 1. anonymous clone, commits, toolchain, per-suite counts"
echo "\$ git clone -q $L1V2 <work>/l1v2"
GIT_TERMINAL_PROMPT=0 git -c credential.helper= clone -q "$L1V2" "$WORK/l1v2" || { echo "clone failed"; exit 1; }
echo "\$ git -C <work>/l1v2 rev-list --parents -n 1 $MERGE"
parents=$(git -C "$WORK/l1v2" rev-list --parents -n 1 "$MERGE"); echo "$parents"
check "merge $MERGE has exactly one parent = $PARENT" [ "$parents" = "$MERGE $PARENT" ]
check "merge is an ancestor of origin/main" git -C "$WORK/l1v2" merge-base --is-ancestor "$MERGE" origin/main
echo "\$ git -C <work>/l1v2 log -1 --format='%H %s' $MERGE"
git -C "$WORK/l1v2" log -1 --format='%H %s' "$MERGE"
echo "\$ git -C <work>/l1v2 diff --stat $PARENT $MERGE -- crates/execution crates/types/src/fastpay_recovery_types.rs"
git -C "$WORK/l1v2" diff --stat "$PARENT" "$MERGE" -- crates/execution crates/types/src/fastpay_recovery_types.rs
tree parent "$PARENT"; tree merge "$MERGE"
for side in parent merge; do
  echo "\$ cat <work>/$side/rust-toolchain.toml"; cat "$WORK/$side/rust-toolchain.toml"
  echo "\$ [rust container, /src = $side] rustc -V; cargo -V"
  docker run --rm --user "$(id -u):$(id -g)" -e RUSTUP_HOME=/rustup -e CARGO_HOME=/cargo \
    -v "$HOME/.cache/l1v2-rustup:/rustup" -v "$HOME/.cache/l1v2-cargo:/cargo" -v "$WORK/$side:/src" -w /src \
    "$IMG" sh -c 'rustc -V; cargo -V' | tee "$WORK/toolchain-$side.txt"
done
check "rust-toolchain.toml channel 1.95.0 at both commits" \
  [ "$(grep -h '^channel' "$WORK/parent/rust-toolchain.toml" "$WORK/merge/rust-toolchain.toml" | sort -u)" = 'channel = "1.95.0"' ]
check "rustc 1.95.0 at both commits" grep -q '^rustc 1.95.0 ' "$WORK/toolchain-parent.txt"
check "rustc identical at both commits" cmp -s "$WORK/toolchain-parent.txt" "$WORK/toolchain-merge.txt"
check "fastpay_pruning_tests.rs does not exist at the parent (added by #659)" \
  bash -c "! git -C '$WORK/l1v2' cat-file -e $PARENT:crates/execution/src/fastpay_pruning_tests.rs 2>/dev/null"
SUITES="owned_transfer:postfiat-execution:owned_transfer fastpay_pruning:postfiat-execution:recovery_v2::fastpay_pruning:: fastpay_recovery_v2:postfiat-execution:recovery_v2:: types_fastpay:postfiat-types:fastpay"
for side in parent merge; do
  for s in $SUITES; do
    label=${s%%:*}; rest=${s#*:}; pkg=${rest%%:*}; filter=${rest#*:}
    echo "--- side=$side suite=$label (-p $pkg, filter '$filter')"
    if [ "$pkg" = postfiat-execution ]; then
      cargo_test "$side" "$(tgt "$side")" "s1-$side-$label" -p "$pkg" --lib -- "$filter"
    else
      cargo_test "$side" "$(tgt "$side")" "s1-$side-$label" -p "$pkg" -- "$filter"
    fi
    read -r p f g < <(counts "s1-$side-$label")
    echo "COUNTS side=$side commit=$(git -C "$WORK/$side" rev-parse HEAD) suite=$label passed=$p failed=$f ignored=$g"
    echo "$side $label $p $f $g" >> "$WORK/counts.txt"
    check "$side $label: failed=0" [ "$f" = 0 ]
    if [ "$side" = merge ] || [ "$label" != fastpay_pruning ]; then
      check "$side $label: passed > 0" [ "$p" -gt 0 ]
    else
      check "parent fastpay_pruning: 0 tests (suite added by #659)" [ "$p" = 0 ]
    fi
  done
done
echo "# per-suite counts (side suite passed failed ignored)"; cat "$WORK/counts.txt"

echo "## 2. #376 attack test: RED at the parent, GREEN at the merge"
tree red "$PARENT" "$HERE/tests/pr659_attack_parent.rs"
tree green "$MERGE" "$HERE/tests/pr659_review_tests.rs"
cargo_test red "$(tgt parent)" s2-red -p postfiat-execution --lib -- pr659_review --nocapture
check "red: 1 passed, 0 failed" grep -q '^test result: ok. 1 passed; 0 failed' "$WORK/s2-red.txt"
check "red: full table (4096 reveals, 4096 decided fences) refuses the new reveal" \
  grep -qx 'PR659 parent: reveals=4096 fences=4096 new reveal at 102 -> ResourceLimitExceeded' "$WORK/s2-red.txt"
cargo_test green "$(tgt merge)" s2-green -p postfiat-execution --lib -- pr659_review --nocapture
check "green: 5 passed, 0 failed" grep -q '^test result: ok. 5 passed; 0 failed' "$WORK/s2-green.txt"
check "green: after activation the table is pruned and the new reveal accepted" \
  grep -qx 'PR659 merge: after activation at 102 reveals=1 fences=0 new reveal accepted' "$WORK/s2-green.txt"

echo "## 3. safety tests and mutations at the merge"
cargo_test green "$(tgt merge)" s3-base -p postfiat-execution --lib -- recovery_v2::
read -r p f g < <(counts s3-base)
check "mutation baseline (unmutated merge + tests, recovery_v2::): passed=$p > 0, failed=$f = 0" [ "$p" -gt 0 -a "$f" = 0 ]
for t in pr659_attack_full_reveal_table_recovers_after_activation pr659_safety_undecided_unfenced_reveal_is_retained \
  pr659_safety_decided_lock_reveal_is_pruned pr659_safety_reveal_on_spent_input_is_pruned pr659_safety_pre_activation_replay_is_byte_identical; do
  check "baseline: $t ok" grep -qx "test $P::$t ... ok" "$WORK/s3-base.txt"
done
M1_EXPECT="owned_transfer_recovery_tests::recovery_v2::fastpay_pruning::both_full_tables_release_capacity_for_successive_recoveries
owned_transfer_recovery_tests::recovery_v2::fastpay_pruning::governed_activation_preserves_legacy_bytes_until_the_scheduled_block
$P::pr659_attack_full_reveal_table_recovers_after_activation
$P::pr659_safety_decided_lock_reveal_is_pruned
$P::pr659_safety_reveal_on_spent_input_is_pruned
$P::pr659_safety_undecided_unfenced_reveal_is_retained"
for m in revert-reveal-pruning prune-all-reveals; do
  tree "m-$m" "$MERGE" "$HERE/tests/pr659_review_tests.rs"
  echo "\$ python3 -I mutate.py <work>/m-$m $m"
  python3 -I "$HERE/mutate.py" "$WORK/m-$m" "$m"; rc=$?
  check "mutant $m applied exactly once" [ $rc = 0 ]
  cargo_test "m-$m" "$(tgt merge)" "s3-$m" -p postfiat-execution --lib -- recovery_v2::
  read -r p f g < <(counts "s3-$m")
  echo "# mutant $m: passed=$p failed=$f ignored=$g; failing set:"
  failed_set "s3-$m" | tee "$WORK/failed-$m.txt"
  check "mutant $m: tests ran (passed+failed = baseline $(counts s3-base | awk '{print $1}'))" \
    [ $((p + f)) = "$(counts s3-base | awk '{print $1}')" ]
done
check "M1 revert-reveal-pruning failing set = the expected 6 tests" \
  diff <(echo "$M1_EXPECT" | sort) "$WORK/failed-revert-reveal-pruning.txt"
check "M1: byte-identical pre-activation replay still passes (pruning is gated)" \
  grep -qx "test $P::pr659_safety_pre_activation_replay_is_byte_identical ... ok" "$WORK/s3-revert-reveal-pruning.txt"
check "M2 prune-all-reveals: undecided/unfenced retention test FAILS" \
  grep -qx "$P::pr659_safety_undecided_unfenced_reveal_is_retained" "$WORK/failed-prune-all-reveals.txt"
check "M2 prune-all-reveals: decided-lock pruning test still passes" \
  grep -qx "test $P::pr659_safety_decided_lock_reveal_is_pruned ... ok" "$WORK/s3-prune-all-reveals.txt"

echo "## 4. rustfmt of the out-of-tree tests, live-node guard (after), cleanup"
echo "\$ [rust container] rustfmt --edition 2021 --check tests/*.rs"
docker run --rm --network none --user "$(id -u):$(id -g)" -e RUSTUP_HOME=/rustup -v "$HOME/.cache/l1v2-rustup:/rustup" \
  -v "$HERE/tests:/t:ro" -v "$WORK/merge/rust-toolchain.toml:/w/rust-toolchain.toml:ro" -w /w "$IMG" \
  sh -c 'rustup component list --installed 2>/dev/null | grep -q rustfmt || exit 3; rustfmt --edition 2021 --check /t/pr659_setup.rs /t/pr659_attack_parent.rs /t/pr659_review_tests.rs'
rc=$?; echo "# exit=$rc"
check "rustfmt --check of the out-of-tree tests exit 0" [ $rc = 0 ]
live after
check "validator node container unchanged (id, start time, restarts)" cmp -s "$WORK/live-before-validator.txt" "$WORK/live-after-validator.txt"
check "sentry node container unchanged (id, start time, restarts)" cmp -s "$WORK/live-before-sentry.txt" "$WORK/live-after-sentry.txt"
for t in parent merge; do rm -rf "$HOME/.cache/$(tgt "$t")"; done
rm -rf "$WORK"
echo "# end $(date -u +%FT%TZ)"
echo "REVIEW RUN fails=$FAILS"
[ "$FAILS" = 0 ]
