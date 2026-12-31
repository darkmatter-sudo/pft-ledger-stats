#!/usr/bin/env bash
# Test stage of the independent Linux review of postfiatorg/postfiatl1v2 PR #962: runs, with the PR's own filters, the
# lib suites its "Verification" section claims (postfiat-consensus-cobalt lib v2:: 289, postfiat-node lib
# cobalt_v2_runtime 50, postfiat-node lib cobalt_v2_blocks 17) from the test binaries build.sh copied, at head and at
# base, each in a memory-, swap- and CPU-capped throwaway container with --network none and a wall-clock timeout. The
# separate cobalt_v2_six_process integration binary (7 tests) and the 6-process load benchmark are not run (4-core host).
# The PR's literal `--lib cobalt_v2_blocks` command selects 0 tests: its 17 tests live in the postfiat-node integration
# test target tests/cobalt_v2_blocks.rs, so that literal command is run (expected 0) and the target is run as well
# (expected 17). The binaries are debug builds (the PR ran --release); a failed test whose panic message ends in a
# duration (a wall-clock assertion) is re-run alone with --exact --test-threads=1, up to 3 tries, and counts as passed
# only if one try passes; every try stays in the transcript.
# Counts come only from libtest's own "test result:" lines (no --nocapture); per-test names come from `--list`. Records
# which tests are new at head (listed at head, absent at base) and that every base test still exists at head.
# Each run mounts that pin's git-archive workspace from build.sh read-only at /src, the path the binaries were built
# from, because some tests read their own sources via CARGO_MANIFEST_DIR.
# Usage: tests.sh <build scratch dir> <build out dir> <out dir>
#   <build scratch dir>  the <scratch dir> of build.sh (needs head/ and base/ workspaces)
#   <build out dir>      the <out dir> of build.sh (needs bin/{head,base}-{cobalt-lib,node-lib})
#   <out dir>            new or empty dir; receives one raw transcript and one --list file per suite and pin
# No network, no live node, key, wallet or RPC is touched.
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8
HOME=${HOME:-$(getent passwd "$(id -u)" | cut -d: -f6)}

IMG=rust:1.95.0-bookworm
MEM=4500m
CPUS=3
TIMEOUT=1800 # seconds per suite run
# label|binary|filter|expected passed count at head|claimed count (PR description, "Verification" section)
SUITES="cobalt-v2|cobalt-lib|v2::|289|289 node-runtime|node-lib|cobalt_v2_runtime|50|50
node-lib-blocks|node-lib|cobalt_v2_blocks|0|17 node-blocks|node-blocks||17|17"
# the five tests the PR adds (description, "Regression tests")
NEWTESTS="cobalt-v2|v2::slots_tests::sync_tests::noop_mark_block_final_and_prune_do_zero_rebuilds_and_zero_verifies
cobalt-v2|v2::slots_tests::sync_tests::real_prune_skips_redundant_sig_verifies_and_matches_cold_recovery
cobalt-v2|v2::slots_tests::sync_tests::prune_finalized_advancing_only_checks_through_skips_rebuild_and_matches_cold_recovery
cobalt-v2|v2::slots_tests::sync_tests::prune_finalized_compacts_unreferenced_fetched_amendment_after_recovery_and_then_is_noop
node-runtime|cobalt_v2_runtime::tests::noop_mark_block_final_and_prune_skip_disk_commit"

[ $# -eq 3 ] || { echo "usage: $0 <build scratch dir> <build out dir> <out dir>" >&2; exit 2; }
for tool in docker sha256sum awk sed grep sort comm timeout; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
docker image inspect "$IMG" >/dev/null 2>&1 || { echo "missing local docker image: $IMG" >&2; exit 2; }
SCR=$(cd "$1" && pwd) && BIN=$(cd "$2/bin" && pwd) || exit 2
for pin in head base; do [ -f "$SCR/$pin/Cargo.toml" ] || { echo "missing workspace: $SCR/$pin" >&2; exit 2; }; done
mkdir -p "$3" && OUT=$(cd "$3" && pwd) || exit 2
[ -z "$(ls -A "$OUT")" ] || { echo "not empty: $OUT" >&2; exit 2; }

fails=0
check() { # <0|1> <text>
  if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi
}
step() { echo; echo "## $*"; }
red() { sed -E "s#$OUT#<out>#g; s#$BIN#<bin>#g; s#$SCR#<scratch>#g; s#(^|[ \"'=(:])$HOME/#\1<home>/#g"; }
box() { # <pin> <cmd...>: capped throwaway container, binaries read-only at /b, <pin> workspace read-only at /src
  docker run --rm --network none --memory "$MEM" --memory-swap "$MEM" --cpus "$CPUS" --user "$(id -u):$(id -g)" \
    -e HOME=/tmp -e RUST_BACKTRACE=0 -v "$BIN:/b:ro" -v "$SCR/$1:/src:ro" -w /tmp "$IMG" "${@:2}"
}

echo "pr962 test stage - $(date -u +%FT%TZ)"
echo "bundle: tests.sh=$(sha256sum "$0" | cut -c1-16)"
echo "test container: --memory $MEM --memory-swap $MEM --cpus $CPUS --network none, timeout ${TIMEOUT}s per suite run"

step "1. binaries (from build.sh) and container limits"
for pin in head base; do
  for b in cobalt-lib node-lib node-blocks; do
    [ -x "$BIN/$pin-$b" ]; check $? "binary $pin-$b present"
  done
done
(cd "$BIN" && sha256sum ./*) | sed 's/^/  /'
# shellcheck disable=SC2016 # expanded inside the container
box head bash -c 'echo "memory.max=$(cat /sys/fs/cgroup/memory.max) memory.swap.max=$(cat /sys/fs/cgroup/memory.swap.max) cpu.max=$(cat /sys/fs/cgroup/cpu.max) network=$(ls /sys/class/net | tr "\n" " ")"' \
  2>&1 | sed 's/^/  /' | tee "$OUT/limits.txt"
grep -q 'memory.max=4718592000 ' "$OUT/limits.txt"; check $? "memory.max = 4718592000 (4500m)"
grep -q 'memory.swap.max=0 ' "$OUT/limits.txt"; check $? "memory.swap.max = 0"
grep -q 'cpu.max=300000 100000' "$OUT/limits.txt"; check $? "cpu.max = 300000 100000 (3 cpus)"
grep -q 'network=lo $' "$OUT/limits.txt"; check $? "only the loopback interface (--network none)"

step "2. suites at head and base"
for s in $SUITES; do
  IFS='|' read -r n b filter expect claim <<< "$s"
  for pin in head base; do
    box "$pin" "/b/$pin-$b" --list ${filter:+"$filter"} 2>/dev/null | sed -n 's/: test$//p' | sort > "$OUT/list-$pin-$n.txt"
    echo "$pin-$n lists $(wc -l < "$OUT/list-$pin-$n.txt") tests under '${filter:-<all>}'"
    t0=$(date +%s)
    timeout "$TIMEOUT" docker run --rm --network none --memory "$MEM" --memory-swap "$MEM" --cpus "$CPUS" \
      --user "$(id -u):$(id -g)" -e HOME=/tmp -e RUST_BACKTRACE=0 -v "$BIN:/b:ro" -v "$SCR/$pin:/src:ro" -w /tmp \
      "$IMG" "/b/$pin-$b" ${filter:+"$filter"} > "$OUT/run-$pin-$n.raw" 2>&1
    rc=$?
    red < "$OUT/run-$pin-$n.raw" > "$OUT/run-$pin-$n.txt" && rm -f "$OUT/run-$pin-$n.raw"
    res=$(grep '^test result:' "$OUT/run-$pin-$n.txt" | tail -1)
    passed=$(echo "$res" | sed -nE 's/.* ([0-9]+) passed.*/\1/p'); failed=$(echo "$res" | sed -nE 's/.* ([0-9]+) failed.*/\1/p')
    echo "  $pin-$n: rc=$rc wall=$(( $(date +%s) - t0 ))s | $res"
    grep -E '^test .* FAILED$|panicked at' "$OUT/run-$pin-$n.txt" | head -10 | sed 's/^/    /'
    # failures that are wall-clock assertions: re-run each alone; any other failure stays a failure
    alone=0 other=0
    while read -r -u 3 t; do
      msg=$(grep -A1 -F "thread '$t' " "$OUT/run-$pin-$n.txt" | tail -1)
      if ! echo "$msg" | grep -Eq '[0-9.]+(ns|µs|ms|s)$'; then other=$((other + 1)); echo "    not a wall-clock assertion: $t | $msg"; continue; fi
      ok=1
      for try in 1 2 3; do
        box "$pin" "/b/$pin-$b" --exact "$t" --test-threads=1 > "$OUT/alone-$pin-$n-$t-$try.raw" 2>&1
        arc=$?
        red < "$OUT/alone-$pin-$n-$t-$try.raw" > "$OUT/alone-$pin-$n-$t-$try.txt" && rm -f "$OUT/alone-$pin-$n-$t-$try.raw"
        echo "    wall-clock assertion ($msg) re-run alone, try $try/3: rc=$arc | $(grep '^test result:' "$OUT/alone-$pin-$n-$t-$try.txt" | tail -1)"
        grep -F "$t" "$OUT/alone-$pin-$n-$t-$try.txt" | grep -v '^test ' | sed 's/^/      /'
        if [ "$arc" -eq 0 ] && grep -qE '^test result: ok\. 1 passed; 0 failed' "$OUT/alone-$pin-$n-$t-$try.txt"; then ok=0; break; fi
      done
      if [ "$ok" -eq 0 ]; then
        alone=$((alone + 1)); check 0 "$pin-$n: $t passes alone"
      else
        other=$((other + 1)); check 1 "$pin-$n: $t passes alone"
      fi
    done 3< <(sed -nE 's/^test (.*) \.\.\. FAILED$/\1/p' "$OUT/run-$pin-$n.txt")
    [ "$rc" -eq 0 ] || { [ "${failed:-x}" = "$alone" ] && [ "$other" -eq 0 ]; }
    check $? "$pin-$n '${filter:-<all>}' exits 0, or every failure is a wall-clock assertion that passes alone ($alone)"
    [ "$other" -eq 0 ]; check $? "$pin-$n: 0 failed other than wall-clock re-runs that pass alone (failed ${failed:-x}, alone-ok $alone)"
    [ "$(( ${passed:-0} + alone ))" = "$(wc -l < "$OUT/list-$pin-$n.txt")" ] && [ -n "$passed" ]
    check $? "$pin-$n: passed ($passed + $alone alone) = listed tests"
    if [ $pin = head ]; then
      [ "$(( ${passed:-0} + alone ))" = "$expect" ]; check $? "head-$n: passed $passed + $alone alone = expected $expect (PR claims $claim)"
    fi
  done
  comm -13 "$OUT/list-base-$n.txt" "$OUT/list-head-$n.txt" > "$OUT/new-$n.txt"
  gone=$(comm -23 "$OUT/list-base-$n.txt" "$OUT/list-head-$n.txt" | wc -l)
  echo "  $n: $(wc -l < "$OUT/new-$n.txt") tests new at head, $gone base tests absent at head"
  sed 's/^/    new | /' "$OUT/new-$n.txt"
  comm -23 "$OUT/list-base-$n.txt" "$OUT/list-head-$n.txt" | sed 's/^/    gone | /'
done


step "3. the PR's new tests: listed and passed at head, absent at base"
for t in $NEWTESTS; do
  n=${t%%|*}; name=${t#*|}
  grep -qxF "$name" "$OUT/new-$n.txt"; check $? "new at head (absent at base): $name"
  grep -qE "^test $name \.\.\. ok$" "$OUT/run-head-$n.txt"; check $? "passed at head: $name"
done

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
