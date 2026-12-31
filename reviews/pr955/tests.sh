#!/usr/bin/env bash
# Test stage of the independent Linux review of postfiatorg/postfiatl1v2 PR #955: runs, with the PR's own filters, the
# suites its "Local Verification" section claims (network lib cobalt_v2 51, node lib cobalt_v2_runtime 49,
# node --test cobalt_v2_blocks 17, node --test cobalt_v2_six_process six_process_threshold_coins_survive_liar_dealer_
# loss_restarts_and_removal 1) from the test binaries build.sh copied, at head and at base, each in a
# memory-, swap- and CPU-capped throwaway container with --network none and a wall-clock timeout. Counts come only from
# libtest's own "test result:" lines (no --nocapture); per-test names come from `--list`. Records which tests are new
# at head (listed at head, absent at base) and that every base test still exists at head.
# Each run mounts that pin's git-archive workspace from build.sh read-only at /src, the path the binaries were built
# from, because some tests read their own sources via CARGO_MANIFEST_DIR. The six-process test re-executes its own
# binary (std::env::current_exe), so it runs unchanged from the copied binary.
# Usage: tests.sh <build scratch dir> <build out dir> <out dir>
#   <build scratch dir>  the <scratch dir> of build.sh (needs head/ and base/ workspaces)
#   <build out dir>      the <out dir> of build.sh (needs bin/{head,base}-{network-lib,node-lib,blocks,sixproc})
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
# name:filter:claimed passed count at head (PR description, "Local Verification" section, its own filters)
SUITES="network-lib:cobalt_v2:51 node-lib:cobalt_v2_runtime:49 blocks::17 \
sixproc:six_process_threshold_coins_survive_liar_dealer_loss_restarts_and_removal:1"
# the two tests the PR adds (description, "What Changed")
NEWTESTS="network-lib:cobalt_v2::tests::coin_key_allowances_grow_with_k_fade_within_seconds_and_preserve_penalties
network-lib:cobalt_v2::tests::transport_updates_live_member_and_stranger_allowances_when_coin_keys_change
node-lib:cobalt_v2_runtime::tests::connection_point_allowances_scale_with_active_coin_keys_removal_and_restart"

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

echo "pr955 test stage - $(date -u +%FT%TZ)"
echo "bundle: tests.sh=$(sha256sum "$0" | cut -c1-16)"
echo "test container: --memory $MEM --memory-swap $MEM --cpus $CPUS --network none, timeout ${TIMEOUT}s per suite run"

step "1. binaries (from build.sh) and container limits"
for pin in head base; do
  for s in $SUITES; do
    n=${s%%:*}
    [ -x "$BIN/$pin-$n" ]; check $? "binary $pin-$n present"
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
  n=${s%%:*}; rest=${s#*:}; claim=${rest##*:}; filter=${rest%:*}
  for pin in head base; do
    box "$pin" "/b/$pin-$n" --list ${filter:+"$filter"} 2>/dev/null | sed -n 's/: test$//p' | sort > "$OUT/list-$pin-$n.txt"
    echo "$pin-$n lists $(wc -l < "$OUT/list-$pin-$n.txt") tests under '${filter:-<all>}'"
    t0=$(date +%s)
    timeout "$TIMEOUT" docker run --rm --network none --memory "$MEM" --memory-swap "$MEM" --cpus "$CPUS" \
      --user "$(id -u):$(id -g)" -e HOME=/tmp -e RUST_BACKTRACE=0 -v "$BIN:/b:ro" -v "$SCR/$pin:/src:ro" -w /tmp \
      "$IMG" "/b/$pin-$n" ${filter:+"$filter"} > "$OUT/run-$pin-$n.raw" 2>&1
    rc=$?
    red < "$OUT/run-$pin-$n.raw" > "$OUT/run-$pin-$n.txt" && rm -f "$OUT/run-$pin-$n.raw"
    res=$(grep '^test result:' "$OUT/run-$pin-$n.txt" | tail -1)
    passed=$(echo "$res" | sed -nE 's/.* ([0-9]+) passed.*/\1/p'); failed=$(echo "$res" | sed -nE 's/.* ([0-9]+) failed.*/\1/p')
    echo "  $pin-$n: rc=$rc wall=$(( $(date +%s) - t0 ))s | $res"
    grep -E '^test .* FAILED$|panicked at' "$OUT/run-$pin-$n.txt" | head -10 | sed 's/^/    /'
    check "$rc" "$pin-$n '${filter:-<all>}' exits 0"
    [ "${failed:-x}" = 0 ]; check $? "$pin-$n: 0 failed"
    [ "${passed:-x}" = "$(wc -l < "$OUT/list-$pin-$n.txt")" ]; check $? "$pin-$n: passed ($passed) = listed tests"
    if [ $pin = head ]; then
      [ "${passed:-x}" = "$claim" ]; check $? "head-$n: passed $passed = PR claim $claim"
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
  n=${t%%:*}; name=${t#*:}
  grep -qxF "$name" "$OUT/new-$n.txt"; check $? "new at head (absent at base): $name"
  grep -qE "^test $name \.\.\. ok$" "$OUT/run-head-$n.txt"; check $? "passed at head: $name"
done

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
