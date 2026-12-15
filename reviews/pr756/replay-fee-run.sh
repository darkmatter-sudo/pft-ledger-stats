#!/usr/bin/env bash
# PR #756 review, supplement to review-run.sh: the PR description's "18/18 replay/fee tests" check.
# The PR does not name those tests, so this runs the non-ignored tests selected by the name filters
# "replay" and "fee" in both benchmark crates, plus every pre-existing test module the PR touched, and
# records pass/fail counts per selection. One test that needs a Go toolchain is skipped by exact name (SKIP_NAME).
# Usage: replay-fee-run.sh <postfiatl1v2 clone> <scratch dir>
# The release test binaries built by review-run.sh step 5 (same cache, same file names as its
# "Executable" lines) are executed directly, without cargo: crates/node/build.rs declares
# rerun-if-changed=../../.git/HEAD, which never exists in a git worktree (.git is a file there), so any
# cargo call would rebuild postfiat-node (~1 h). The tree is a worktree of the pinned head, mounted at
# /src as in review-run.sh, for the tests' runtime fixtures. Pinned image, CPU/memory caps, --network none.
# Set LIST_ONLY=1 for a rehearsal that only lists the selections (never a PASS).
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC

HEAD=f45e96af2739ea0bb63988d339c5afb59231a77a
IMG=rust:1.95.0-bookworm
CPUS=${CPUS:-3}
MEM=${MEM:-5500m}
CACHE=${PR756_CACHE:-$HOME/.cache/pr756}
TARGET_DIR=${TARGET_DIR:-$CACHE/target}
EXEC_BIN=postfiat_execution-43cb2535b08bba4f   # review-run.sh step 5: execution lib tests (new-devnet-accounts)
NODE_BIN=postfiat_node-2120e7e61cde5bba        # review-run.sh step 5: node lib tests
MAIN_BIN=postfiat_node-5b9809f389ca587f        # review-run.sh step 5: node bin (src/main.rs) tests
LIST_ONLY=${LIST_ONLY:-}
# tests that cannot run in this offline Rust-only container, skipped by exact name (with the reason)
SKIP_NAME=pq_payment_local_chain_tests::six_validators_finalize_and_replay_the_published_hop
SKIP_WHY="needs a Go 1.25.1 toolchain (GO_BIN) and a Go module download for 'go run' of tools/pft-binius-shielded-pq/go-verifier (crates/node/src/main_parts/tests/pq_payment_local_chain_tests.rs:913-920); not in the PR diff"

[ $# -eq 2 ] || { echo "usage: $0 <postfiatl1v2 clone> <scratch dir>" >&2; exit 2; }
for tool in git docker grep awk sed find xargs touch sha256sum stat; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
REPO=$(cd "$1" && pwd) || exit 2
mkdir -p "$2" && SCR=$(cd "$2" && pwd) || exit 2
[ -z "$(ls -A "$SCR")" ] || { echo "not empty: $SCR" >&2; exit 2; }

fails=0
check() { # <0|1> <text>
  if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi
}
bin_c() { # <crate dir> <binary> <args...> : run a test binary in the pinned image, cwd = crate dir as under cargo test
  local crate=$1 bin=$2; shift 2
  docker run --rm --network none --cpus "$CPUS" --memory "$MEM" --memory-swap "$MEM" \
    --user "$(id -u):$(id -g)" -e HOME=/tmp -e TMPDIR=/target/track1b-tmp \
    -e CARGO_MANIFEST_DIR="/src/crates/$crate" -v "$TARGET_DIR:/target" -v "$SCR/head:/src" -w "/src/crates/$crate" \
    "$IMG" nice -n 15 "/target/release/deps/$bin" "$@"
}

echo "## 1. worktree at the pinned head, test binaries  ($(date -u +%FT%TZ))"
git -C "$REPO" cat-file -e "$HEAD^{commit}" 2>/dev/null; check $? "commit $HEAD present"
git -C "$REPO" worktree add -q --detach "$SCR/head" "$HEAD" || exit 2
check "$([ "$(git -C "$SCR/head" rev-parse HEAD)" = "$HEAD" ]; echo $?)" "worktree HEAD = $HEAD"
docker image inspect -f 'image {{index .RepoDigests 0}}' "$IMG"
for b in "$EXEC_BIN" "$NODE_BIN" "$MAIN_BIN"; do
  f=$TARGET_DIR/release/deps/$b
  [ -x "$f" ]; check $? "test binary $b present"
  [ -x "$f" ] && echo "BIN $b sha256=$(sha256sum < "$f" | cut -d' ' -f1) bytes=$(stat -c %s "$f") built=$(date -u -d "@$(stat -c %Y "$f")" +%FT%TZ)"
done

n=$(bin_c node "$MAIN_BIN" "$SKIP_NAME" --exact --list 2>&1 </dev/null | grep -c ': test$')
echo "ENV-SKIP $MAIN_BIN $SKIP_NAME: $SKIP_WHY"
[ "$n" = 1 ]; check $? "the skipped test exists in $MAIN_BIN (exact name listed once)"

# <label> | <crate dir> | <binary> | <test name filter>
SELECTIONS="replay-exec|execution|$EXEC_BIN|replay
replay-node|node|$NODE_BIN|replay
replay-node-bin|node|$MAIN_BIN|replay
fee-exec|execution|$EXEC_BIN|fee
fee-node|node|$NODE_BIN|fee
fee-node-bin|node|$MAIN_BIN|fee
governance_amendment_replay_tests|node|$NODE_BIN|governance_amendment_replay_tests::
recovery_v2|execution|$EXEC_BIN|recovery_v2::
navcoin_vault_safety|execution|$EXEC_BIN|navcoin_vault_safety::
fastswap_service|node|$MAIN_BIN|fastswap_service::tests::"

echo; echo "## 2. selections: non-ignored tests listed, then run  ($(date -u +%FT%TZ))"
total_p=0; total_f=0
while IFS='|' read -r label crate bin filter; do
  bin_c "$crate" "$bin" "$filter" --skip "$SKIP_NAME" --list > "$SCR/$label.list" 2>&1 </dev/null; rc=$?
  bin_c "$crate" "$bin" "$filter" --skip "$SKIP_NAME" --ignored --list > "$SCR/$label.ign" 2>&1 </dev/null; rc2=$?
  all=$(grep -c ': test$' "$SCR/$label.list"); ign=$(grep -c ': test$' "$SCR/$label.ign"); n=$((all - ign))
  echo "SELECT $label ($crate) filter=$filter listed=$all ignored=$ign to_run=$n list_exit=$rc/$rc2"
  case $filter in
    *::) [ "$rc" = 0 ] && [ "$rc2" = 0 ] && [ "$n" -gt 0 ]; check $? "$label: module selection lists > 0 non-ignored tests" ;;
    *)   [ "$rc" = 0 ] && [ "$rc2" = 0 ]; check $? "$label: name filter listed (0 tests allowed in this binary)" ;;
  esac
  [ -n "$LIST_ONLY" ] && continue
  [ "$n" = 0 ] && { echo "RUN $label skipped: 0 non-ignored tests selected"; continue; }
  t0=$(date -u +%s)
  bin_c "$crate" "$bin" "$filter" --skip "$SKIP_NAME" --test-threads=2 > "$SCR/$label.out" 2>&1 </dev/null; rc=$?
  read -r p f < <(awk '/^test result:/{for(i=1;i<NF;i++){if($(i+1) ~ /^passed/)p+=$i; if($(i+1) ~ /^failed/)f+=$i}} END{print p+0, f+0}' "$SCR/$label.out")
  echo "RUN $label exit=$rc passed=$p failed=$f seconds=$(( $(date -u +%s) - t0 ))"
  grep -E '^test result:|^failures:|FAILED|panicked at' "$SCR/$label.out" | sed "s/^/RUN $label /"
  total_p=$((total_p + p)); total_f=$((total_f + f))
  [ "$rc" = 0 ] && [ "$f" = 0 ] && [ "$p" = "$n" ]; check $? "$label: $p/$n passed, $f failed"
done <<< "$SELECTIONS"
if [ -n "$LIST_ONLY" ]; then
  git -C "$REPO" worktree remove --force "$SCR/head"
  echo; echo "RESULT fails=$fails PARTIAL (LIST_ONLY rehearsal)"; exit 3
fi
echo "TOTAL passed=$total_p failed=$total_f (selections overlap; a test can count more than once)"
echo "FINDING the PR's '18/18 replay/fee tests' does not name its tests; none of the selections above is claimed to be that set"

echo; echo "## 3. cleanup  ($(date -u +%FT%TZ))"
git -C "$REPO" worktree remove --force "$SCR/head"; check $? "worktree removed"
left=$(docker ps --filter ancestor="$IMG" -q | wc -l); [ "$left" = 0 ]; check $? "no $IMG container left running"
echo
echo "RESULT fails=$fails"
[ "$fails" = 0 ]
