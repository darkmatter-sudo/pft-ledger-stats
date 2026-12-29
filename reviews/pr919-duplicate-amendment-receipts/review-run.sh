#!/usr/bin/env bash
# Independent Linux review of postfiatorg/postfiatl1v2 PR #919 (secondfmaster, "storage/governance: preserve rejected
# duplicate_amendment receipts and add BFT quorum negative tests"): red/green of the PR's receipt and
# governance_bft_quorum tests, the three storage guards reverted one at a time, review-only exactness edges, the
# maintainer's file-store refused -> accepted -> repeated recovery case and the replay test on a transactional store.
# Usage: review-run.sh <postfiatl1v2 clone> <scratch dir> <out dir>
#   <postfiatl1v2 clone>  any full clone of the public repo (the pinned commits are fetched by SHA)
#   <scratch dir>         new or empty dir with >= 25 GiB free (git-archive workspaces; Rust target unless TARGET_CACHE)
#   <out dir>             new or empty dir; receives every cargo test transcript
# Optional env: CARGO_CACHE=<dir> with subdirs cargo/ (registry) and rustup/ (toolchain 1.95.0) and TARGET_CACHE=<dir>
#   (cargo target dir; cargo rebuilds whatever differs from the sources under test). Both default to <scratch>.
# Network: git fetch / ls-remote of the public repo, one unauthenticated GitHub API read of the PR, crates.io via
# `cargo fetch --locked` in a throwaway container of the local image rust:1.95.0-bookworm (never pulled here).
# Every build and test runs with --network none, offline and --locked. No live node, key, wallet or RPC is touched:
# the tests create throwaway chains with generated keys under the container's /tmp.
# Builds set CARGO_PROFILE_{DEV,TEST}_DEBUG=0 (no debuginfo): with debuginfo the postfiat-node lib test crate is
# OOM-killed under the 4.5 GiB container cap this 8 GiB host allows. No code, feature or test changes.
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N" (N = failed CHECK lines); exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8

PR=919
HEAD=6103f191b233f5a6c81e15bd9bdac1e30ed38638   # PR head reviewed (source + two merges of main)
SRC=11f6692d237b515f9ab33e982fa82eb89a00d2a1    # the PR's only non-merge commit (approved by the maintainer)
BASE=92479fca1eb020d0905900b002ed02da64ea7578   # main when the review was requested (= merge base of HEAD)
MERGE=a86c34832ed6346f43a1bee5f519dfedf20d4145  # squash merge of HEAD into main (2026-12-29T01:49:53Z), parent BASE
API=https://api.github.com/repos/postfiatorg/postfiatl1v2/pulls/$PR
IMG=rust:1.95.0-bookworm
GOV=crates/node/src/tests/governance_bft_quorum.rs
NEW_GOV="governance_bft_expired_vote_is_refused_at_build_vote_and_apply
governance_bft_prior_epoch_votes_are_refused_even_with_current_slot_and_keys
governance_bft_replay_and_fresh_duplicate_have_distinct_outcomes
governance_bft_unexpired_vote_for_previous_slot_is_refused"
RED_GOV=governance_bft_replay_and_fresh_duplicate_have_distinct_outcomes
HERE=$(cd "$(dirname "$0")" && pwd)

[ $# -eq 3 ] || { echo "usage: $0 <postfiatl1v2 clone> <scratch dir> <out dir>" >&2; exit 2; }
for tool in git curl python3 grep sed sort comm awk sha256sum docker tar cmp df; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
docker image inspect "$IMG" >/dev/null 2>&1 || { echo "missing local docker image: $IMG" >&2; exit 2; }
REPO=$(cd "$1" && pwd) || exit 2
mkdir -p "$2" "$3" && SCR=$(cd "$2" && pwd) && OUT=$(cd "$3" && pwd) || exit 2
[ -z "$(ls -A "$SCR")" ] || { echo "not empty: $SCR" >&2; exit 2; }
[ -z "$(ls -A "$OUT")" ] || { echo "not empty: $OUT" >&2; exit 2; }
CC=${CARGO_CACHE:-$SCR/cargo-cache}; TGT=${TARGET_CACHE:-$SCR/target}
mkdir -p "$CC/cargo" "$CC/rustup" "$TGT" || exit 2
CC=$(cd "$CC" && pwd); TGT=$(cd "$TGT" && pwd)
AVAIL_GIB=$(df -Pk "$SCR" | awk 'NR == 2 {print int($4 / 1048576)}')
[ "$AVAIL_GIB" -ge 25 ] || { echo "need >= 25 GiB free under $SCR (have $AVAIL_GIB)" >&2; exit 2; }

fails=0
check() { # <0|1> <text>
  if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi
}
step() { echo; echo "## $*"; }
red() { sed "s|$SCR|<scratch>|g; s|$OUT|<out>|g; s|$HERE|<bundle>|g; s|$REPO|<l1v2>|g; s|$TGT|<target>|g; s|$CC|<cargo-cache>|g; s|$HOME|<home>|g"; }
box() { # <net|none> <workspace> <cmd...>: throwaway rust container as this user, 4.5 GiB, 2 jobs
  docker run --rm --network "$( [ "$1" = net ] && echo bridge || echo none )" --memory 4500m --memory-swap 4500m \
    --cpus 3 --user "$(id -u):$(id -g)" -e HOME=/tmp -e RUSTUP_HOME=/rustup -e CARGO_HOME=/cargo \
    -e CARGO_TARGET_DIR=/target -e CARGO_BUILD_JOBS=2 -e CARGO_INCREMENTAL=0 -e CARGO_TERM_COLOR=never \
    -e CARGO_PROFILE_DEV_DEBUG=0 -e CARGO_PROFILE_TEST_DEBUG=0 -e RUST_BACKTRACE=0 \
    -e PATH=/usr/local/cargo/bin:/usr/bin:/bin -v "$CC/rustup:/rustup" -v "$CC/cargo:/cargo" -v "$TGT:/target" \
    -v "$SCR/$2:/src" -w /src "$IMG" nice -n 15 "${@:3}"
}
ctest() { # <label> <workspace> <cargo test args...>: runs, saves <out>/<label>.txt, prints counts and rc
  local t0 rc
  t0=$(date +%s)
  # All workspaces mount at /src and share one target dir; git archive stamps files with the commit time, so cargo's
  # mtime check could reuse another workspace's build. The four PR files (+ review modules) are the only sources that
  # differ between workspaces: make them newer than any earlier build so storage and node always rebuild.
  (cd "$SCR/$2" && xargs touch <<<"$EXPECTED_FILES" && find crates -name 'review_pr919_*.rs' -exec touch {} +)
  echo "\$ ($2) cargo test --locked --offline ${*:3}"
  box none "$2" cargo test --locked --offline "${@:3}" > "$SCR/$1.raw" 2>&1; rc=$?
  red < "$SCR/$1.raw" > "$OUT/$1.txt"
  grep -E '^test .* \.\.\. (ok|FAILED|ignored)$' "$OUT/$1.txt" | sed -E 's/^test ([^ ]+) \.\.\. (.*)$/\2 \1/' | sort -k2 > "$OUT/$1.tests"
  grep -E '^test result: ' "$OUT/$1.txt" | grep -vE ' 0 passed; 0 failed; 0 ignored; 0 measured; [0-9]+ filtered out' | sed 's/^/  /'
  grep -E '^error(\[|:)|SIGKILL' "$OUT/$1.txt" | head -3 | sed 's/^/  /'
  # Counts are summed from cargo's "test result:" lines: with --nocapture the per-test "... ok" lines are split by the
  # test's own output, so <label>.tests lists only tests run without --nocapture.
  echo "  $1: rc=$rc passed=$(tsum "$1" passed) failed=$(tsum "$1" failed) in $(( $(date +%s) - t0 )) s"
  return $rc
}
tsum() { grep -E '^test result: ' "$OUT/$1.txt" | sed -nE "s/.* ([0-9]+) $2;.*/\1/p" | awk '{s += $1} END {print s + 0}'; }
n_ok() { grep -c "^ok .*$2$" "$OUT/$1.tests"; }
failed() { sed -n 's/^FAILED //p' "$OUT/$1.tests"; }
fresh_ws() { # <name> <commit>
  mkdir -p "$SCR/$1" && git -C "$REPO" archive "$2" | tar -x -C "$SCR/$1"
}

echo "pr919 duplicate_amendment receipts review run - $(date -u +%FT%TZ)"
echo "head $HEAD"
echo "source $SRC"
echo "base $BASE"
echo "bundle files: $(cd "$HERE" && sha256sum review-run.sh guards_pr919.py review/*.rs | awk '{printf "%s=%s ", $2, substr($1, 1, 16)}')"
# shellcheck disable=SC1091
echo "host: $(. /etc/os-release && echo "$PRETTY_NAME"), $(nproc) cpus, $(awk '/MemTotal/ {printf "%.1f GiB", $2/1048576}' /proc/meminfo), docker $(docker version --format '{{.Server.Version}}' 2>/dev/null), image $IMG $(docker image inspect -f '{{.Id}}' "$IMG" | cut -c1-19)"
echo "caches: cargo $( [ "$CC" = "$SCR/cargo-cache" ] && echo fresh || echo reused) target $( [ "$TGT" = "$SCR/target" ] && echo fresh || echo reused)"

step "1. pins and diff scope"
git -C "$REPO" fetch -q origin "$HEAD" "$SRC" "$BASE" "$MERGE" 2>/dev/null || echo "fetch by SHA failed (using local objects)"
LS=$(git -C "$REPO" ls-remote origin "refs/pull/$PR/head" refs/heads/main)
while read -r line; do echo "ls-remote $line"; done <<<"$LS"
if grep -q "^$HEAD	refs/pull/$PR/head$" <<<"$LS"; then
  check 0 "PR #$PR head is still $HEAD"
else
  NEWER=$(awk -v r="refs/pull/$PR/head" '$2 == r {print $1}' <<<"$LS")
  echo "NEWER HEAD $NEWER (this run reviews the pinned $HEAD; see the README)"
  git -C "$REPO" fetch -q origin "$NEWER" 2>/dev/null
  git -C "$REPO" diff --stat "$HEAD" "$NEWER" | sed 's/^/  newer /'
  check 1 "PR #$PR head is still $HEAD"
fi
PRJ=$(curl -fsS --retry 3 --max-time 30 "$API")
python3 -I -c 'import json, sys
p = json.load(sys.stdin)
print("api state=%s merged=%s head=%s base_ref=%s author=%s changed_files=%s additions=%s deletions=%s" % (p["state"],
      p["merged"], p["head"]["sha"], p["base"]["ref"], p["user"]["login"], p["changed_files"], p["additions"], p["deletions"]))' <<<"$PRJ" | tee "$SCR/api.txt"
grep -q "^api state=closed merged=True head=$HEAD base_ref=main author=secondfmaster changed_files=4 additions=315 deletions=3$" "$SCR/api.txt"
check $? "API: PR merged, head $HEAD, base main, author secondfmaster, 4 files +315 -3"
python3 -I -c 'import json, sys; print("api merge_commit_sha=%s" % json.load(sys.stdin)["merge_commit_sha"])' <<<"$PRJ" | tee -a "$SCR/api.txt"
grep -q "^api merge_commit_sha=$MERGE$" "$SCR/api.txt"; check $? "API: merge commit is $MERGE"
[ "$(git -C "$REPO" rev-parse "$MERGE^")" = "$BASE" ]; check $? "parent(merge) = base $BASE"
[ -z "$(git -C "$REPO" diff "$HEAD" "$MERGE" -- crates/node/src/storage_commit.rs "$GOV" crates/storage/src/lib.rs crates/storage/src/transactional.rs)" ]
check $? "merged code = reviewed head for the 4 PR files"
[ "$(git -C "$REPO" merge-base "$HEAD" "$BASE")" = "$BASE" ]; check $? "merge-base(head, base) = base $BASE"
git -C "$REPO" diff --numstat "$BASE" "$HEAD" | sed 's/^/diff /'
EXPECTED_FILES="crates/node/src/storage_commit.rs
$GOV
crates/storage/src/lib.rs
crates/storage/src/transactional.rs"
[ "$(git -C "$REPO" diff --name-only "$BASE" "$HEAD")" = "$EXPECTED_FILES" ]; check $? "diff base..head is exactly the four PR files"
PID_HEAD=$(git -C "$REPO" diff "$BASE" "$HEAD" | git -C "$REPO" patch-id --stable | cut -d' ' -f1)
PID_SRC=$(git -C "$REPO" diff "$SRC^" "$SRC" | git -C "$REPO" patch-id --stable | cut -d' ' -f1)
echo "patch-id base..head $PID_HEAD, source commit $PID_SRC"
[ -n "$PID_HEAD" ] && [ "$PID_HEAD" = "$PID_SRC" ]; check $? "the merges add nothing to the PR files: base..head has the same patch-id as source commit $SRC"
for w in base:$BASE head:$HEAD; do fresh_ws "${w%%:*}" "${w#*:}"; done
cmp -s "$SCR/base/Cargo.lock" "$SCR/head/Cargo.lock" && cmp -s "$SCR/base/rust-toolchain.toml" "$SCR/head/rust-toolchain.toml"
check $? "Cargo.lock and rust-toolchain.toml identical at base and head"
echo "\$ cargo fetch --locked (head, network on)"
box net head cargo fetch --locked > "$SCR/fetch.txt" 2>&1; rc=$?
tail -2 "$SCR/fetch.txt" | red
check $rc "cargo fetch --locked"

step "2. head: the PR's verification commands (--locked, offline, no network)"
ctest head-storage-receipt head -p postfiat-storage receipt; rc=$?
[ $rc -eq 0 ] && [ "$(grep -c '^FAILED ' "$OUT/head-storage-receipt.tests")" -eq 0 ] && [ "$(n_ok head-storage-receipt receipt_append_log_keeps_repeated_amendment_rejections_in_order)" -eq 1 ] && [ "$(n_ok head-storage-receipt receipt_history_keeps_the_rejection_after_a_committed_amendment)" -eq 1 ]
check $? "head postfiat-storage receipt: exit 0, 0 failed, both new storage tests pass"
ctest head-gov head -p postfiat-node --lib governance_bft_quorum; rc=$?
HG=$(grep -c '^ok ' "$OUT/head-gov.tests")
[ $rc -eq 0 ] && [ "$HG" -eq 28 ] && [ "$(grep -c '^FAILED ' "$OUT/head-gov.tests")" -eq 0 ]
check $? "head postfiat-node --lib governance_bft_quorum: exit 0, 28 passed, 0 failed (PR text: 28 passed)"
NEW_OK=0; while read -r t; do NEW_OK=$((NEW_OK + $(n_ok head-gov "::$t"))); done <<<"$NEW_GOV"
[ "$NEW_OK" -eq 4 ]; check $? "all 4 new governance_bft tests are among them"
ctest head-gov-devnet head -p postfiat-node --features new-devnet-accounts --lib governance_bft_quorum; rc=$?
[ $rc -eq 0 ] && [ "$(grep -c '^ok ' "$OUT/head-gov-devnet.tests")" -eq 31 ] && [ "$(grep -c '^FAILED ' "$OUT/head-gov-devnet.tests")" -eq 0 ]
check $? "head --features new-devnet-accounts governance_bft_quorum: exit 0, 31 passed, 0 failed (PR text: 31 passed)"

step "3. base: the PR's governance test file copied onto main unchanged (required base failure)"
cp "$SCR/head/$GOV" "$SCR/base/$GOV"
ctest base-gov base -p postfiat-node --lib governance_bft_quorum; rc=$?
echo "  base failing tests:"; failed base-gov | sed 's/^/    /'
[ $rc -ne 0 ] && [ "$(failed base-gov)" = "tests::governance_bft_quorum::$RED_GOV" ] && [ "$(grep -c '^ok ' "$OUT/base-gov.tests")" -eq 27 ]
check $? "base + copied test: exit != 0, exactly $RED_GOV fails, the other 27 pass"
grep -m1 -E "conflicts with materialized receipt|conflicting journal receipt|panicked at" "$OUT/base-gov.txt" | sed 's/^/  base error: /'
grep -q "appended receipt .* conflicts with materialized receipt" "$OUT/base-gov.txt"
check $? "base failure is the file-store read error the PR describes (appended receipt ... conflicts with materialized receipt)"
ctest base-storage-receipt base -p postfiat-storage receipt; rc=$?
[ $rc -eq 0 ]; check $? "base postfiat-storage receipt (main's own tests): exit 0"

step "4. guard reverts: each storage guard of PR #919 reverted alone (production code only), PR tests re-run"
for g in G1 G2 G3; do
  rm -rf "$SCR/mut" && fresh_ws mut "$HEAD"
  python3 -I "$HERE/guards_pr919.py" "$SCR/mut" "$g"; prc=$?
  find "$SCR/mut" -name '*.pr919-orig' -delete
  git -C "$REPO" diff --no-index --stat "$SCR/head/crates" "$SCR/mut/crates" | red | sed 's/^/  /'
  ctest "$g-storage" mut -p postfiat-storage receipt
  ctest "$g-gov" mut -p postfiat-node --lib governance_bft_quorum
  K=$( { failed "$g-storage"; failed "$g-gov"; } | sort)
  echo "$g killing tests: $( [ -n "$K" ] && tr '\n' ' ' <<<"$K" || echo none)" | tee -a "$OUT/guards.md"
  [ $prc -eq 0 ] && [ -n "$K" ]; check $? "$g reverted -> killed by at least one PR test"
done

step "5. review-only edges (head + review/*.rs wired in as test modules; the PR's code unchanged)"
fresh_ws rev "$HEAD"
cp "$HERE/review/review_pr919_storage.rs" "$HERE/review/review_pr919_txn.rs" "$SCR/rev/crates/storage/src/"
cp "$HERE/review/review_pr919_node.rs" "$SCR/rev/crates/node/src/tests/"
printf '\n#[cfg(test)]\n#[path = "review_pr919_storage.rs"]\nmod review_pr919_storage;\n' >> "$SCR/rev/crates/storage/src/lib.rs"
printf '\n#[cfg(test)]\n#[path = "review_pr919_txn.rs"]\nmod review_pr919_txn;\n' >> "$SCR/rev/crates/storage/src/transactional.rs"
printf '\n#[path = "review_pr919_node.rs"]\nmod review_pr919_node;\n' >> "$SCR/rev/$GOV"
ctest rev-storage rev -p postfiat-storage review_pr919 -- --nocapture --test-threads=1; rc=$?
grep -oE 'EDGE.*$' "$OUT/rev-storage.txt"
[ $rc -eq 0 ] && grep -qx 'EDGE_RESULT storage unexpected=0' "$OUT/rev-storage.txt" && grep -qx 'EDGE_RESULT transactional unexpected=0' "$OUT/rev-storage.txt"
check $? "storage edges S01-S20 and transactional edges T01-T18: 0 unexpected"
ctest rev-node rev -p postfiat-node --lib review_pr919 -- --nocapture --test-threads=1; rc=$?
grep -oE 'N[12] .*$' "$OUT/rev-node.txt"
grep -q '^N1 control accepted->repeated recovery: Ok("ok")$' "$OUT/rev-node.txt"
check $? "N1 control: the PR's accepted -> repeated journal recovery succeeds on the file store"
grep -E '^N1 refused->accepted->repeated recovery: ' "$OUT/rev-node.txt" > "$OUT/n1-error.txt"
grep -q 'Err: conflicting journal receipt' "$OUT/n1-error.txt"
check $? "N1 maintainer point 1 reproduced: refused -> accepted -> repeated recovery fails with 'conflicting journal receipt'"
grep -q '^N2 raw replay of the h1 batch refused at apply: ' "$OUT/rev-node.txt"
check $? "N2: the raw old batch is still refused on the transactional store (reason recorded above)"
grep -qx 'N2 RESULT ok' "$OUT/rev-node.txt"
check $? "N2 maintainer point 2: replay + fresh duplicate + journal replay on a transactional store keep both receipts"
[ $rc -eq 0 ]; check $? "review node tests exit 0"

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
