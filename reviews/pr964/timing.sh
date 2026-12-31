#!/usr/bin/env bash
# Timing stage of the independent Linux review of postfiatorg/postfiatl1v2 PR #964 (card step 3: re-run and label
# timing-only failures). Two network tests failed in tests.sh/redgreen.sh dev runs with "transport did not progress",
# the panic of the 5 s wall-clock deadline in until() (crates/network/src/cobalt_v2/tests.rs:89-95 at head). This
# stage separates "slow on a capped CPU" from "never progresses":
#   A. the build.sh head binary, each test alone (--exact, --test-threads 1) $N times at --cpus 3 and $N at --cpus 2,
#      with /proc/loadavg before each run; prints rc and libtest's "finished in".
#   B. review-only "deadline" workspace = head with only the until() deadline changed from 5 s to 60 s (exactly one
#      replacement, diff printed); built, then each test alone $N times at --cpus 2. If a test passes every run here
#      and fails in A only with the 5 s panic, the failure is a deadline (TIMING-ONLY), not a logic error.
# Controls: the patch must apply exactly once; the deadline binary must differ from the head binary; build must
# recompile postfiat-network from this workspace.
# Usage: timing.sh <postfiatl1v2 clone> <build.sh scratch dir> <build.sh out dir> <out dir>
# Every container: --network none --memory 4500m --memory-swap 4500m, CARGO_BUILD_JOBS=1. No live node, key, wallet or
# RPC is touched. Prints CHECK lines, ends with "RESULT fails=N".
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8
HOME=${HOME:-$(getent passwd "$(id -u)" | cut -d: -f6)}

HEAD=1e5eec933113491f38e8627f893045993298547b # card head (merged unchanged as 5c500a6a, see pins.sh)
IMG=rust:1.95.0-bookworm
MEM=4500m
N=${TIMING_RUNS:-10}
NETF=crates/network/src/cobalt_v2/tests.rs
OLD='let end = Instant::now() + Duration::from_secs(5);'
NEW='let end = Instant::now() + Duration::from_secs(60); // review-only: deadline 5 s -> 60 s'
TESTS="cobalt_v2::tests::followup_955_2_multi_subset_and_five_round_catchup_exceeds_old_512_limit
cobalt_v2::tests::review_964_point2_coin_holder_outside_view_keeps_k_scaled_allowance"
# every file the PR touches: touched before the build so the shared target dir never serves another workspace's crate
PRFILES="crates/consensus_cobalt/src/v2/blocks.rs crates/consensus_cobalt/src/v2/blocks_tests.rs
crates/consensus_cobalt/src/v2/coin_tests.rs crates/consensus_cobalt/src/v2/handover_tests.rs
crates/consensus_cobalt/src/v2/slots.rs crates/consensus_cobalt/src/v2/slots_tests.rs
crates/consensus_cobalt/src/v2/start_state.rs crates/consensus_cobalt/src/v2/sync.rs crates/network/src/cobalt_v2.rs
$NETF crates/node/src/cobalt_v2_blocks.rs crates/node/src/cobalt_v2_runtime.rs
crates/node/tests/cobalt_v2_blocks.rs crates/node/tests/cobalt_v2_catchup.rs crates/node/tests/cobalt_v2_six_process.rs
crates/storage/src/cobalt_v2_store.rs"

[ $# -eq 4 ] || { echo "usage: $0 <postfiatl1v2 clone> <build scratch> <build out> <out dir>" >&2; exit 2; }
for tool in git docker python3 sha256sum awk sed grep touch tar timeout cmp; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
case "$N" in '' | *[!0-9]* | 0) echo "TIMING_RUNS must be a positive integer" >&2; exit 2 ;; esac
REPO=$(cd "$1" && pwd) && SCR=$(cd "$2" && pwd) && BOUT=$(cd "$3" && pwd) || exit 2
for d in cargo rustup target; do [ -d "$SCR/$d" ] || { echo "not a build.sh scratch dir: $SCR" >&2; exit 2; }; done
[ -x "$BOUT/bin/head-network-lib" ] || { echo "no head-network-lib in $BOUT/bin" >&2; exit 2; }
mkdir -p "$4" && OUT=$(cd "$4" && pwd) || exit 2
[ -z "$(ls -A "$OUT")" ] || { echo "not empty: $OUT" >&2; exit 2; }
[ ! -e "$SCR/deadline" ] || { echo "workspace exists, remove it first: $SCR/deadline" >&2; exit 2; }
mkdir -p "$OUT/bin" "$OUT/json" || exit 2
cp "$BOUT/bin/head-network-lib" "$OUT/bin/head" || exit 2

fails=0
check() { if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi; }
step() { echo; echo "## $*"; }
red() { sed -E "s#$SCR#<scratch>#g; s#$OUT#<out>#g; s#$BOUT#<build-out>#g; s#$REPO#<l1v2>#g; s#(^|[ \"'=(:])$HOME/#\1<home>/#g"; }
box() { # <workspace> <cmd...>: capped build container
  docker run --rm --network none --memory "$MEM" --memory-swap "$MEM" --cpus 3 --user "$(id -u):$(id -g)" \
    -e HOME=/tmp -e RUSTUP_HOME=/rustup -e CARGO_HOME=/cargo -e PATH=/usr/local/cargo/bin:/usr/bin:/bin \
    -e CARGO_TARGET_DIR=/target -e CARGO_BUILD_JOBS=1 -e CARGO_INCREMENTAL=0 -e CARGO_TERM_COLOR=never \
    -e CARGO_PROFILE_DEV_DEBUG=0 -e CARGO_PROFILE_TEST_DEBUG=0 -e RUST_BACKTRACE=0 \
    -v "$SCR/rustup:/rustup" -v "$SCR/cargo:/cargo" -v "$SCR/target:/target" -v "$OUT:/out" \
    -v "$SCR/$1:/src" -w /src "$IMG" nice -n 15 "${@:2}"
}
runbin() { # <cpus> <workspace> <binary> <args...>: run a copied test binary capped, its source read-only at /src
  timeout 900 docker run --rm --network none --memory "$MEM" --memory-swap "$MEM" --cpus "$1" \
    --user "$(id -u):$(id -g)" -e RUST_BACKTRACE=0 -v "$OUT/bin:/b:ro" -v "$SCR/$2:/src:ro" -w /tmp "$IMG" \
    "/b/$3" "${@:4}" </dev/null
}
series() { # <label> <cpus> <workspace> <binary>: each test alone N times; appends to timing.tsv
  local label=$1 cpus=$2 ws=$3 b=$4 t i o rc fin res pass load
  for t in $TESTS; do
    pass=0
    for i in $(seq 1 "$N"); do
      load=$(cut -d' ' -f1-3 /proc/loadavg)
      o=$(runbin "$cpus" "$ws" "$b" --exact "$t" --test-threads 1 2>&1); rc=$?
      fin=$(sed -nE 's/^test result: .* finished in ([0-9.]+)s$/\1/p' <<<"$o" | tail -1)
      if [ "$rc" -eq 0 ] && grep -E '^test result: ok\. 1 passed; 0 failed' <<<"$o" >/dev/null; then
        res=PASS; pass=$((pass + 1))
      elif grep -F 'panicked at crates/network/src/cobalt_v2/tests.rs:92:9:' <<<"$o" >/dev/null &&
        grep -F 'transport did not progress' <<<"$o" >/dev/null; then
        res=DEADLINE
      else
        res="FAIL($(grep -m1 'panicked at' <<<"$o" | red | cut -c1-160))"
      fi
      printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$label" "$cpus" "${t##*::}" "$i" "$res" "${fin:--}" "$load" >> "$OUT/timing.tsv"
      echo "  $label cpus=$cpus run $i/$N ${t##*::}: $res finished=${fin:--}s loadavg=$load"
    done
    echo "  $label cpus=$cpus ${t##*::}: $pass/$N passed"
    echo "$label	$cpus	${t##*::}	$pass	$N" >> "$OUT/summary.tsv"
  done
}

echo "pr964 timing stage - $(date -u +%FT%TZ)"
echo "head $HEAD"
echo "bundle: timing.sh=$(sha256sum "$0" | cut -c1-16) runs per series N=$N"
echo "host: $(nproc) cpus; containers --network none --memory $MEM --memory-swap $MEM, CARGO_BUILD_JOBS=1"
printf 'series\tcpus\ttest\trun\tresult\tfinished_s\tloadavg_1_5_15\n' > "$OUT/timing.tsv"
: > "$OUT/summary.tsv"

step "A. head binary (build.sh), each test alone, 5 s deadline as in the PR"
echo "  head-network-lib sha256 $(sha256sum "$OUT/bin/head" | cut -c1-16)"
mkdir -p "$SCR/deadline" && git -C "$REPO" archive "$HEAD" | tar -x -C "$SCR/deadline"
check $? "head workspace extracted (read-only source for the test binaries)"
series head-5s 3 deadline head
series head-5s 2 deadline head

step "B. review-only deadline workspace: until() 5 s -> 60 s, nothing else changed"
c=$(grep -cF "$OLD" "$SCR/deadline/$NETF")
[ "$c" -eq 1 ]; check $? "until() deadline line occurs exactly once in $NETF ($c)"
cp "$SCR/deadline/$NETF" "$OUT/tests.rs.orig"
python3 -I -c 'import sys
p, old, new = sys.argv[1:4]
s = open(p).read()
open(p, "w").write(s.replace(old, new, 1))' "$SCR/deadline/$NETF" "$OLD" "$NEW"
diff -u "$OUT/tests.rs.orig" "$SCR/deadline/$NETF" | sed -n '3,$p' | grep -E '^[-+]' | sed 's/^/  diff | /'
[ "$(diff "$OUT/tests.rs.orig" "$SCR/deadline/$NETF" | grep -c '^[<>]')" -eq 2 ]
check $? "patch changed exactly one line"
for f in $PRFILES; do touch "$SCR/deadline/$f"; done
t0=$(date +%s)
box deadline bash -c "cargo test -p postfiat-network --lib --locked --offline --no-run \
  --message-format=json-render-diagnostics > /out/json/deadline.json 2> /tmp/b.err; rc=\$?; cat /tmp/b.err; exit \$rc" \
  > "$OUT/build-deadline.raw" 2>&1
rc=$?
red < "$OUT/build-deadline.raw" > "$OUT/build-deadline.txt" && rm -f "$OUT/build-deadline.raw"
echo "  build deadline: rc=$rc wall=$(( $(date +%s) - t0 ))s"
check "$rc" "build deadline exits 0"
grep -E '^ *Compiling postfiat-network ' "$OUT/build-deadline.txt" >/dev/null
check $? "build deadline compiled postfiat-network from this workspace (not served stale)"
exe=$(python3 -I -c 'import json,sys
for l in open(sys.argv[1]):
    try: m = json.loads(l)
    except ValueError: continue
    if m.get("reason") == "compiler-artifact" and m.get("executable") and m["target"]["kind"] == ["lib"]: print(m["executable"])' "$OUT/json/deadline.json" | tail -1)
[ -n "$exe" ] && cp "$SCR$exe" "$OUT/bin/deadline"; check $? "deadline test binary copied"
if [ -x "$OUT/bin/deadline" ]; then
  ! cmp -s "$OUT/bin/head" "$OUT/bin/deadline"; check $? "deadline binary differs from the head binary"
  series deadline-60s 2 deadline deadline
fi

step "C. summary (series, cpus, test, passed, runs)"
sed 's/^/  /' "$OUT/summary.tsv"
awk -F'\t' 'NR > 1 && $5 != "PASS" && $5 != "DEADLINE" {n++} END {exit n > 0}' "$OUT/timing.tsv"
check $? "every non-pass is the 5 s until() deadline panic (no other failure)"
awk -F'\t' '$1 == "deadline-60s" && $4 != $5 {n++} END {exit n > 0}' "$OUT/summary.tsv"
check $? "with the 60 s deadline every run of every test passes"
(cd "$OUT/bin" && sha256sum ./*) | sed 's/^/  /'
echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
