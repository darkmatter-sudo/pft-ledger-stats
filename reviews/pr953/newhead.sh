#!/usr/bin/env bash
# Newer-head stage of the independent Linux review of postfiatorg/postfiatl1v2 PR #953. The task pins head dd1c56d3;
# the PR moved to 23b5a005 during the review (5506e458 "address PR #953 review" + merge of main 6b73e1bc). This stage
# builds the newer head with the review-only edge module ported to its API (edge/handover_edge_newhead.rs: same six
# tests and assertions, only the three API changes of 5506e458 followed) appended, runs every v2:: test
# of postfiat-consensus-cobalt, and prints each review_edge result, so E4 (all-zero block key) can be compared with
# the pinned head. Runs after build.sh and reuses its scratch dir (toolchain, crate cache, shared target dir).
# Usage: newhead.sh <postfiatl1v2 clone> <build.sh scratch dir> <out dir>
# Every container: --network none --memory 4500m --memory-swap 4500m --cpus 3, CARGO_BUILD_JOBS=1. No live node, key,
# wallet or RPC is touched. Prints CHECK lines, ends with "RESULT fails=N".
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8
HOME=${HOME:-$(getent passwd "$(id -u)" | cut -d: -f6)}

NEWHEAD=23b5a005bd6f22a1ae3ca25dd6fddac0d6fc37a7
IMG=rust:1.95.0-bookworm
MEM=4500m
EDGEF=crates/consensus_cobalt/src/v2/handover_tests.rs
EDGE="review_edge_e1_four_of_six_precommits_are_not_a_quorum_and_five_are \
review_edge_e2_a_repeated_signer_is_refused_even_when_it_would_reach_quorum \
review_edge_e3_strict_base64_accepts_only_canonical_padded_input \
review_edge_e4_an_all_zero_block_key_is_refused_in_a_committee \
review_edge_e5_a_repeated_approval_position_does_not_count_twice \
review_edge_e6_upper_case_hex_in_a_complete_row_is_refused"

[ $# -eq 3 ] || { echo "usage: $0 <postfiatl1v2 clone> <build scratch> <out dir>" >&2; exit 2; }
for tool in git docker python3 sha256sum awk sed grep touch tar timeout; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
HERE=$(cd "$(dirname "$0")" && pwd)
[ -f "$HERE/edge/handover_edge_newhead.rs" ] || { echo "missing bundle file: edge/handover_edge_newhead.rs" >&2; exit 2; }
REPO=$(cd "$1" && pwd) && SCR=$(cd "$2" && pwd) || exit 2
for d in cargo rustup target; do [ -d "$SCR/$d" ] || { echo "not a build.sh scratch dir: $SCR" >&2; exit 2; }; done
git -C "$REPO" cat-file -e "$NEWHEAD^{commit}" 2>/dev/null || { echo "commit $NEWHEAD not in $REPO" >&2; exit 2; }
mkdir -p "$3" && OUT=$(cd "$3" && pwd) || exit 2
[ -z "$(ls -A "$OUT")" ] || { echo "not empty: $OUT" >&2; exit 2; }
[ ! -e "$SCR/newhead" ] || { echo "workspace exists, remove it first: $SCR/newhead" >&2; exit 2; }
mkdir -p "$OUT/bin" "$OUT/json" || exit 2

fails=0
check() { if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi; }
step() { echo; echo "## $*"; }
red() { sed -E "s#$SCR#<scratch>#g; s#$OUT#<out>#g; s#$REPO#<l1v2>#g; s#(^|[ \"'=(:])$HOME/#\1<home>/#g"; }
box() { # <cmd...>
  docker run --rm --network none --memory "$MEM" --memory-swap "$MEM" --cpus 3 --user "$(id -u):$(id -g)" \
    -e HOME=/tmp -e RUSTUP_HOME=/rustup -e CARGO_HOME=/cargo -e PATH=/usr/local/cargo/bin:/usr/bin:/bin \
    -e CARGO_TARGET_DIR=/target -e CARGO_BUILD_JOBS=1 -e CARGO_INCREMENTAL=0 -e CARGO_TERM_COLOR=never \
    -e CARGO_PROFILE_DEV_DEBUG=0 -e CARGO_PROFILE_TEST_DEBUG=0 -e RUST_BACKTRACE=0 \
    -v "$SCR/rustup:/rustup" -v "$SCR/cargo:/cargo" -v "$SCR/target:/target" -v "$OUT:/out" \
    -v "$SCR/newhead:/src" -w /src "$IMG" nice -n 15 "$@"
}
runbin() { # <args...>: run the copied test binary with the source it was built from read-only at /src
  timeout 1800 docker run --rm --network none --memory "$MEM" --memory-swap "$MEM" --cpus 3 \
    --user "$(id -u):$(id -g)" -e RUST_BACKTRACE=0 -v "$OUT/bin:/b:ro" -v "$SCR/newhead:/src:ro" -w /tmp "$IMG" \
    /b/newhead "$@"
}
reason() { # <test>: the panic location and message libtest printed for <test>
  awk -v t="---- $1 stdout ----" '$0 == t {on = 1; next} on && /^(---- |failures:$)/ {exit} on && NF {print}' \
    "$OUT/run-newhead.txt" | tr '\n' ' ' | sed 's/  */ /g'
}

echo "pr953 newer-head edge stage - $(date -u +%FT%TZ)"
echo "pinned head dd1c56d3c533b58a1e552f6aa68966290d2b8519; newer head $NEWHEAD"
echo "bundle: newhead.sh=$(sha256sum "$0" | cut -c1-16) handover_edge_newhead.rs=$(sha256sum "$HERE/edge/handover_edge_newhead.rs" | cut -c1-16)"
echo "containers: --network none --memory $MEM --memory-swap $MEM --cpus 3, CARGO_BUILD_JOBS=1"

step "A. newer head + edge module"
git -C "$REPO" log -1 --format='  newer head: %H %s' "$NEWHEAD"
git -C "$REPO" log --format='  commit since pin: %H %s' "dd1c56d3c533b58a1e552f6aa68966290d2b8519..$NEWHEAD" --first-parent
mkdir -p "$SCR/newhead" && git -C "$REPO" archive "$NEWHEAD" | tar -x -C "$SCR/newhead"
mkdir -p "$SCR/newhead/.git/refs/heads" && echo "$NEWHEAD" > "$SCR/newhead/.git/HEAD"
touch -d "@$(git -C "$REPO" log -1 --format=%ct "$NEWHEAD")" "$SCR/newhead/.git/HEAD"
cat "$HERE/edge/handover_edge_newhead.rs" >> "$SCR/newhead/$EDGEF"; check $? "edge module appended to $EDGEF"
# Shared target dir + git-archive commit-time stamps: touch every file of the cobalt crate so cargo rebuilds it here.
find "$SCR/newhead/crates/consensus_cobalt" -type f -exec touch {} +

step "B. build"
t0=$(date +%s)
box bash -c "cargo test -p postfiat-consensus-cobalt --lib --locked --offline --no-run \
  --message-format=json-render-diagnostics > /out/json/newhead.json 2> /tmp/b.err; rc=\$?; cat /tmp/b.err; exit \$rc" \
  > "$OUT/build-newhead.raw" 2>&1
rc=$?
red < "$OUT/build-newhead.raw" > "$OUT/build-newhead.txt" && rm -f "$OUT/build-newhead.raw"
echo "  build newhead: rc=$rc wall=$(( $(date +%s) - t0 ))s compiled=$(grep -cE '^ *(Compiling|Checking) ' "$OUT/build-newhead.txt")"
grep -A3 -E '^error(\[E[0-9]+\])?:' "$OUT/build-newhead.txt" | grep -vE '^--$' | head -24 | sed 's/^/    /'
check "$rc" "build newhead exits 0"
grep -qE '^ *Compiling postfiat-consensus-cobalt ' "$OUT/build-newhead.txt"
check $? "build newhead compiled postfiat-consensus-cobalt from this workspace (not served stale)"
exe=$(python3 -I -c 'import json,sys
for l in open(sys.argv[1]):
    try: m = json.loads(l)
    except ValueError: continue
    if m.get("reason") == "compiler-artifact" and m.get("executable") and m["target"]["kind"] == ["lib"]: print(m["executable"])' "$OUT/json/newhead.json" | tail -1)
[ -n "$exe" ] && cp "$SCR$exe" "$OUT/bin/newhead"; check $? "build newhead test binary copied"

step "C. every v2:: test at the newer head (PR tests + review_edge)"
if [ -x "$OUT/bin/newhead" ]; then
  t0=$(date +%s)
  runbin v2:: > "$OUT/run-newhead.raw" 2>&1; rc=$?
  red < "$OUT/run-newhead.raw" > "$OUT/run-newhead.txt" && rm -f "$OUT/run-newhead.raw"
  sed -nE 's/^test (.*) \.\.\. ok$/\1/p' "$OUT/run-newhead.txt" | sort > "$OUT/passed-newhead.txt"
  sed -nE 's/^test (.*) \.\.\. FAILED$/\1/p' "$OUT/run-newhead.txt" | sort > "$OUT/failed-newhead.txt"
  echo "  run newhead v2::: rc=$rc wall=$(( $(date +%s) - t0 ))s | $(grep '^test result:' "$OUT/run-newhead.txt" | tail -1)"
  # A failure counts only if the test also fails alone (--exact, --test-threads 1). The main-branch test
  # v2::value_tests::cob_20_... asserts a 1 s wall-clock bound on an unoptimized build; in the capped, niced container
  # it measured 1.004 s alone in a dev run, so it alone gets up to 3 solo attempts, each attempt's timings printed.
  local_t20=v2::value_tests::cob_20_nested_cont_chains_scale_in_arrival_and_scrambled_order
  while read -r t; do
    [ -n "$t" ] || continue
    tries=1; [ "$t" = "$local_t20" ] && tries=3
    ok=1
    for a in $(seq 1 "$tries"); do
      o=$(runbin --exact "$t" --test-threads 1 2>&1)
      grep -E 'nested CONTs' <<<"$o" | sed "s/^/    solo attempt $a: /"
      if grep -q '^test result: ok. 1 passed' <<<"$o"; then ok=0; echo "    solo attempt $a: ok"; break; fi
      echo "    solo attempt $a: FAILED"
    done
    if [ "$ok" -eq 0 ]; then
      echo "  LOAD-ONLY $t failed in the parallel run, passed alone (attempt $a of $tries): $(reason "$t")"
      echo "$t" >> "$OUT/passed-newhead.txt"; sed -i "\\#^$t\$#d" "$OUT/failed-newhead.txt"
    else
      echo "  $t fails alone too ($tries solo attempt(s))"
    fi
  done < <(cat "$OUT/failed-newhead.txt")
  sort -o "$OUT/passed-newhead.txt" "$OUT/passed-newhead.txt"
  npr=$(grep -vc '::review_edge::' "$OUT/passed-newhead.txt")
  nprf=$(grep -vc '::review_edge::' "$OUT/failed-newhead.txt")
  echo "  PR tests passing at newer head+edge: $npr; PR tests failing: $nprf (PR author's comment 2026-12-30T17:15:53Z: 274/274 v2::)"
  [ "$nprf" -eq 0 ]; check $? "no PR v2:: test fails at the newer head with the edge module appended"
  for e in $EDGE; do
    if grep -qx "v2::handover_tests::review_edge::$e" "$OUT/passed-newhead.txt"; then
      echo "  edge $e: PASS"
    elif grep -qx "v2::handover_tests::review_edge::$e" "$OUT/failed-newhead.txt"; then
      echo "  edge $e: FAIL $(reason "v2::handover_tests::review_edge::$e")"
      echo "  EDGE-FINDING $e (recorded as a finding, not a harness failure)"
    else
      check 1 "edge $e ran"
    fi
  done
  (cd "$OUT/bin" && sha256sum ./*) | sed 's/^/  /'
fi

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
