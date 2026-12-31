#!/usr/bin/env bash
# Test-count stage of the independent Linux review of postfiatorg/postfiatl1v2 PR #964: runs every touched target the
# card names from the head test binaries build.sh copied - postfiat-network lib (filter cobalt_v2:: as in the PR, and
# unfiltered), postfiat-consensus-cobalt lib (filter v2:: as in the PR, and unfiltered), postfiat-node lib (filter
# cobalt_v2_runtime as in the PR), and the postfiat-node integration targets cobalt_v2_blocks, cobalt_v2_catchup and
# cobalt_v2_six_process - each in a memory-, swap- and CPU-capped throwaway container with --network none and a
# wall-clock timeout.
# Counts come only from libtest's own "test result:" lines; names come from `--list`. The PR description's GREEN block
# was recorded at 169512b2 (release mode), before two merges of main and two more review rounds, so its counts are
# reconciled, not compared directly: for each suite, tests added after 169512b2 (listed at head, no `fn NAME` at
# 169512b2 in the suite's source path) and #[test] fns removed after it (in that path at 169512b2, no `fn NAME` at
# head) are counted, and claim + added - removed must equal the head list.
# The binaries are debug builds (the PR ran --release). A failed test whose panic message ends in a duration (a
# wall-clock assertion) or that is the network tests' until() 5 s deadline ("transport did not progress" at
# crates/network/src/cobalt_v2/tests.rs:92:9) is re-run alone with --exact --test-threads=1, up to 3 tries, and is labelled TIMING-ONLY if a
# try passes; every try stays in the transcript. A network test that still hits only the 5 s deadline alone is run
# (up to 3 tries) with timing.sh's review-only build of the same head where only that deadline is 60 s (5th argument =
# timing.sh out dir); it is labelled TIMING-ONLY (60 s deadline) only if it passes there. Any other failure is a failure.
# Each run mounts build.sh's head git-archive workspace read-only at /src (the path the binaries were built from).
# Usage: tests.sh <postfiatl1v2 clone> <build.sh scratch dir> <build.sh out dir> <out dir> [<timing.sh out dir>]
# No network, no live node, key, wallet or RPC is touched. Prints CHECK ok/FAIL lines, ends with "RESULT fails=N".
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8
NETTESTS=crates/network/src/cobalt_v2/tests.rs
HOME=${HOME:-$(getent passwd "$(id -u)" | cut -d: -f6)}

HEAD=1e5eec933113491f38e8627f893045993298547b # card head (merged unchanged as 5c500a6a, see pins.sh)
CLAIM=169512b2be820fa66a44f9d289dc329635d890bb # commit the PR description's GREEN block names
IMG=rust:1.95.0-bookworm
MEM=4500m
CPUS=3
TIMEOUT=2400 # seconds per suite run
# label|binary|filter|PR claim ("-" = not in the PR description)|source path of the suite's tests
SUITES="net|head-network-lib|cobalt_v2::|54|crates/network/src/cobalt_v2
net-all|head-network-lib||-|crates/network/src
cobalt|head-cobalt-lib|v2::|290|crates/consensus_cobalt/src/v2
cobalt-all|head-cobalt-lib||-|crates/consensus_cobalt/src
runtime|head-node-lib|cobalt_v2_runtime|49|crates/node/src/cobalt_v2_runtime.rs
blocks|head-node-blocks||17|crates/node/tests/cobalt_v2_blocks.rs
catchup|head-node-catchup||1|crates/node/tests/cobalt_v2_catchup.rs
six_process|head-node-six_process||7|crates/node/tests/cobalt_v2_six_process.rs"

[ $# -eq 4 ] || [ $# -eq 5 ] || { echo "usage: $0 <postfiatl1v2 clone> <build scratch> <build out> <out dir> [<timing out>]" >&2; exit 2; }
for tool in git docker sha256sum awk sed grep sort comm timeout; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
docker image inspect "$IMG" >/dev/null 2>&1 || { echo "missing local docker image: $IMG" >&2; exit 2; }
REPO=$(cd "$1" && pwd) && SCR=$(cd "$2" && pwd) && BIN=$(cd "$3/bin" && pwd) || exit 2
[ -f "$SCR/head/Cargo.toml" ] || { echo "missing head workspace: $SCR/head" >&2; exit 2; }
DL= # timing.sh's 60 s deadline binary (optional)
if [ $# -eq 5 ]; then
  DL=$(cd "$5/bin" && pwd)/deadline || exit 2
  if [ ! -x "$DL" ] || [ ! -f "$SCR/deadline/Cargo.toml" ]; then echo "missing $DL or $SCR/deadline" >&2; exit 2; fi
fi
mkdir -p "$4" && OUT=$(cd "$4" && pwd) || exit 2
[ -z "$(ls -A "$OUT")" ] || { echo "not empty: $OUT" >&2; exit 2; }

fails=0
check() { # <0|1> <text>
  if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi
}
step() { echo; echo "## $*"; }
red() { sed -E "s#$OUT#<out>#g; s#$BIN#<bin>#g; s#$SCR#<scratch>#g; s#$REPO#<l1v2>#g; s#(^|[ \"'=(:])$HOME/#\1<home>/#g"; }
box() { # <cmd...>: capped throwaway container, binaries read-only at /b, head workspace read-only at /src
  docker run --rm --network none --memory "$MEM" --memory-swap "$MEM" --cpus "$CPUS" --user "$(id -u):$(id -g)" \
    -e HOME=/tmp -e RUST_BACKTRACE=0 -v "$BIN:/b:ro" -v "$SCR/head:/src:ro" -w /tmp "$IMG" "$@"
}
testfns() { # <commit> <path>: names of fns directly under a #[test] attribute in .rs files below <path>
  git -C "$REPO" ls-tree -r --name-only "$1" -- "$2" | grep '\.rs$' | while read -r f; do
    git -C "$REPO" show "$1:$f" | awk '/^[ \t]*#\[test\]/ {t = 1; next}
      t && /^[ \t]*#\[/ {next}
      t {if (match($0, /fn [A-Za-z0-9_]+/)) print substr($0, RSTART + 3, RLENGTH - 3); t = 0}'
  done | sort -u
}
hasfn() { # <commit> <name>: a `fn <name>` exists anywhere under crates/ at <commit> (set cached in $OUT)
  [ -s "$OUT/fns-$1.txt" ] || git -C "$REPO" grep -ohE '\bfn [A-Za-z0-9_]+' "$1" -- crates/ | sed 's/^fn //' \
    | sort -u > "$OUT/fns-$1.txt"
  grep -qxF "$2" "$OUT/fns-$1.txt"
}
passes_alone() { # <pin label> <binary> <test> <n>: re-run alone up to 3 tries; rc 0 if one passes
  local try arc
  for try in 1 2 3; do
    box "/b/$2" --exact "$3" --test-threads=1 > "$OUT/alone-$1-$4-$try.raw" 2>&1
    arc=$?
    red < "$OUT/alone-$1-$4-$try.raw" > "$OUT/alone-$1-$4-$try.txt" && rm -f "$OUT/alone-$1-$4-$try.raw"
    echo "    re-run alone, try $try/3: rc=$arc | $(grep '^test result:' "$OUT/alone-$1-$4-$try.txt" | tail -1)"
    if [ "$arc" -eq 0 ] && grep -qE '^test result: ok\. 1 passed; 0 failed' "$OUT/alone-$1-$4-$try.txt"; then return 0; fi
  done
  return 1
}
passes_60s() { # <pin label> <test> <n>: run with the 60 s deadline binary alone up to 3 tries; rc 0 if one passes
  local try arc
  for try in 1 2 3; do
    docker run --rm --network none --memory "$MEM" --memory-swap "$MEM" --cpus "$CPUS" --user "$(id -u):$(id -g)" \
      -e HOME=/tmp -e RUST_BACKTRACE=0 -v "$DL:/d/deadline:ro" -v "$SCR/deadline:/src:ro" -w /tmp "$IMG" \
      /d/deadline --exact "$2" --test-threads=1 > "$OUT/d60-$1-$3-$try.raw" 2>&1 </dev/null
    arc=$?
    red < "$OUT/d60-$1-$3-$try.raw" > "$OUT/d60-$1-$3-$try.txt" && rm -f "$OUT/d60-$1-$3-$try.raw"
    echo "    60 s deadline build, alone, try $try/3: rc=$arc | $(grep '^test result:' "$OUT/d60-$1-$3-$try.txt" | tail -1)"
    if [ "$arc" -eq 0 ] && grep -qE '^test result: ok\. 1 passed; 0 failed' "$OUT/d60-$1-$3-$try.txt"; then return 0; fi
  done
  return 1
}

echo "pr964 test-count stage - $(date -u +%FT%TZ)"
echo "head $HEAD | PR description GREEN block at $CLAIM"
echo "bundle: tests.sh=$(sha256sum "$0" | cut -c1-16)"
[ -n "$DL" ] && echo "60 s deadline binary (timing.sh): sha256 $(sha256sum "$DL" | cut -c1-16)"
echo "test container: --memory $MEM --memory-swap $MEM --cpus $CPUS --network none, timeout ${TIMEOUT}s per suite run"

step "1. binaries (from build.sh) and container limits"
for b in head-network-lib head-cobalt-lib head-node-lib head-node-blocks head-node-catchup head-node-six_process; do
  [ -x "$BIN/$b" ]; check $? "binary $b present"
done
(cd "$BIN" && sha256sum ./*) | sed 's/^/  /'
git -C "$REPO" cat-file -e "$CLAIM^{commit}"; check $? "claim commit $CLAIM present in the clone"
git -C "$REPO" merge-base --is-ancestor "$CLAIM" "$HEAD"; check $? "claim commit is an ancestor of head"
# shellcheck disable=SC2016 # expanded inside the container
box bash -c 'echo "memory.max=$(cat /sys/fs/cgroup/memory.max) memory.swap.max=$(cat /sys/fs/cgroup/memory.swap.max) cpu.max=$(cat /sys/fs/cgroup/cpu.max) network=$(ls /sys/class/net | tr "\n" " ")"' \
  2>&1 | sed 's/^/  /' | tee "$OUT/limits.txt"
grep -q 'memory.max=4718592000 ' "$OUT/limits.txt"; check $? "memory.max = 4718592000 (4500m)"
grep -q 'memory.swap.max=0 ' "$OUT/limits.txt"; check $? "memory.swap.max = 0"
grep -q 'cpu.max=300000 100000' "$OUT/limits.txt"; check $? "cpu.max = 300000 100000 (3 cpus)"
grep -q 'network=lo $' "$OUT/limits.txt"; check $? "only the loopback interface (--network none)"

step "2. suites at head"
printf 'suite\tbinary\tfilter\tlisted\tpassed\tfailed\ttiming_only\tpr_claim\tadded_after_claim\tremoved_after_claim\twall_s\n' > "$OUT/counts.tsv"
for s in $SUITES; do
  IFS='|' read -r n b filter claim path <<< "$s"
  box "/b/$b" --list ${filter:+"$filter"} 2>/dev/null | sed -n 's/: test$//p' | sort > "$OUT/list-$n.txt"
  listed=$(wc -l < "$OUT/list-$n.txt")
  echo "$n: $b lists $listed tests under '${filter:-<all>}'"
  [ "$listed" -gt 0 ]; check $? "$n: lists > 0 tests"
  t0=$(date +%s)
  timeout "$TIMEOUT" docker run --rm --network none --memory "$MEM" --memory-swap "$MEM" --cpus "$CPUS" \
    --user "$(id -u):$(id -g)" -e HOME=/tmp -e RUST_BACKTRACE=0 -v "$BIN:/b:ro" -v "$SCR/head:/src:ro" -w /tmp \
    "$IMG" "/b/$b" ${filter:+"$filter"} > "$OUT/run-$n.raw" 2>&1
  rc=$?
  wall=$(( $(date +%s) - t0 ))
  red < "$OUT/run-$n.raw" > "$OUT/run-$n.txt" && rm -f "$OUT/run-$n.raw"
  res=$(grep '^test result:' "$OUT/run-$n.txt" | tail -1)
  passed=$(echo "$res" | sed -nE 's/.* ([0-9]+) passed.*/\1/p'); failed=$(echo "$res" | sed -nE 's/.* ([0-9]+) failed.*/\1/p')
  echo "  $n: rc=$rc wall=${wall}s | $res"
  grep -E '^test .* FAILED$' "$OUT/run-$n.txt" | head -10 | sed 's/^/    /'
  timing=0 other=0 k=0
  while read -r -u 3 t; do
    k=$((k + 1))
    at=$(grep -F "thread '$t' " "$OUT/run-$n.txt" | sed -nE 's/.* panicked at ([^ ]+):$/\1/p' | head -1)
    msg=$(grep -A1 -F "thread '$t' " "$OUT/run-$n.txt" | tail -1 | sed -E 's/[[:space:]]+$//')
    # the network tests' until() helper (cobalt_v2/tests.rs:89-95 at head) panics with this text after a fixed 5 s
    # wall-clock deadline: a deadline, not a value assertion; only this exact text at that exact location counts
    if [ "$msg" = "transport did not progress" ] && [ "$at" = "$NETTESTS:92:9" ]; then
      msg="$msg (5 s deadline in until(), $at)"
    elif ! echo "$msg" | grep -E '[0-9.]+(ns|µs|ms|s)$' >/dev/null; then
      other=$((other + 1)); echo "    not a wall-clock assertion: $t | $msg"; continue
    fi
    echo "    wall-clock assertion: $t | $msg"
    if passes_alone "$n" "$b" "$t" "$k"; then
      timing=$((timing + 1)); echo "    TIMING-ONLY $n $t"
    elif [ -n "$DL" ] && [ "$b" = head-network-lib ] && [ "$at" = "$NETTESTS:92:9" ] \
      && ! grep -h -A1 -F "thread '$t' " "$OUT/alone-$n-$k-"*.txt | grep -F 'panicked at' | grep -vF "$NETTESTS:92:9" >/dev/null \
      && passes_60s "$n" "$t" "$k"; then
      timing=$((timing + 1)); echo "    TIMING-ONLY $n $t (alone: only the 5 s deadline; passes with the 60 s deadline build)"
    else
      other=$((other + 1)); echo "    FAILS ALONE TOO $n $t"
    fi
  done 3< <(sed -nE 's/^test (.*) \.\.\. FAILED$/\1/p' "$OUT/run-$n.txt")
  [ -n "$passed" ] && [ "$(( passed + timing ))" -eq "$listed" ]
  check $? "$n: passed $passed + timing-only $timing = listed $listed"
  [ "$other" -eq 0 ]; check $? "$n: 0 failures other than timing-only ($other)"
  [ "$rc" -eq 0 ] || [ "${failed:-x}" = "$timing" ]
  check $? "$n: suite exit 0, or every failure is timing-only (rc=$rc failed=${failed:-x} timing-only=$timing)"
  # reconciliation with the PR description's counts at the claim commit
  added=0 removed=0
  if [ "$claim" != - ]; then
    while read -r t; do hasfn "$CLAIM" "${t##*::}" || { added=$((added + 1)); echo "    added after claim | $t"; }; done < "$OUT/list-$n.txt"
    while read -r f; do
      hasfn "$HEAD" "$f" || { removed=$((removed + 1)); echo "    removed after claim | $f"; }
    done < <(testfns "$CLAIM" "$path")
    echo "  $n: PR claim $claim at ${CLAIM:0:8}; added after claim $added; removed after claim $removed; head lists $listed"
    [ "$(( claim + added - removed ))" -eq "$listed" ]
    check $? "$n: claim $claim + added $added - removed $removed = head list $listed"
  fi
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$n" "$b" "${filter:--}" "$listed" "${passed:--}" \
    "${failed:--}" "$timing" "$claim" "$added" "$removed" "$wall" >> "$OUT/counts.tsv"
done

step "3. count table"
column -t -s $'\t' "$OUT/counts.tsv" | sed 's/^/  /'
echo "  counts.tsv sha256 $(sha256sum < "$OUT/counts.tsv" | cut -c1-64)"
echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
