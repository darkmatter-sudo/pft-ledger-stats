#!/usr/bin/env bash
# Timing stage of the independent Linux review of postfiatorg/postfiatl1v2 PR #981. tests.sh hands over every test
# that was not green in a suite run and failed only at a wall-clock assertion in test code that is byte-identical at
# base and head (same method as reviews/pr964/timing.sh):
#   crates/consensus_cobalt/src/v2/value_tests.rs:264  cob_20_...: assert!(elapsed < Duration::from_secs(1))
#   crates/network/src/cobalt_v2/tests.rs:92           until(): 5 s deadline, panic "transport did not progress"
# This stage separates "slow on a capped CPU" from "never correct":
#   A. the build.sh base and head binaries, each test alone (--exact, --test-threads 1) $N times at --cpus 3, with
#      /proc/loadavg before each run: the failure rate is the same kind at both pins (pre-existing, not the PR).
#   B. review-only "deadline" workspace = head with exactly two test-side lines changed (1 s -> 30 s, 5 s -> 60 s,
#      diff printed); built, then each test alone $N times at --cpus 3. Every run must pass: the failures in A are
#      deadlines (TIMING-ONLY), not logic errors.
# Controls: each replacement applies exactly once; each deadline binary differs from the head binary; each build
# recompiles its crate from this workspace.
# Usage: timing.sh <postfiatl1v2 clone> <build.sh scratch dir> <build.sh out dir> <out dir>
# Every container: --network none --memory 4500m --memory-swap 4500m, CARGO_BUILD_JOBS=1, one at a time. No live
# node, key, wallet or RPC is touched. Prints CHECK lines, ends with "RESULT fails=N". Exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8
HOME=${HOME:-$(getent passwd "$(id -u)" | cut -d: -f6)}

HEAD=cfa614461cc52e88dc629153dbcf90540b8a726f
BASE=58758e58dbb74ca681310c08c2e1e2f871c3b04c
IMG=rust:1.95.0-bookworm
MEM=4500m
N=${TIMING_RUNS:-10}
VALF=crates/consensus_cobalt/src/v2/value_tests.rs
VALOLD='elapsed < std::time::Duration::from_secs(1),'
VALNEW='elapsed < std::time::Duration::from_secs(30), // review-only: deadline 1 s -> 30 s'
NETF=crates/network/src/cobalt_v2/tests.rs
NETOLD='let end = Instant::now() + Duration::from_secs(5);'
NETNEW='let end = Instant::now() + Duration::from_secs(60); // review-only: deadline 5 s -> 60 s'
# <kind>|<test>|<panic location of its wall-clock assertion>
TESTS="cobalt-lib|v2::value_tests::cob_20_nested_cont_chains_scale_in_arrival_and_scrambled_order|$VALF:264
network-lib|cobalt_v2::tests::followup_955_2_multi_subset_and_five_round_catchup_exceeds_old_512_limit|$NETF:92
network-lib|cobalt_v2::tests::review_964_point2_coin_holder_outside_view_keeps_k_scaled_allowance|$NETF:92"
# every file the PR touches: touched before the build so the shared target dir never serves another workspace's crate
PRFILES="crates/consensus_cobalt/src/v2/slots.rs crates/consensus_cobalt/src/v2/sync.rs
crates/consensus_cobalt/src/v2/sync_tests.rs crates/network/src/cobalt_v2.rs crates/node/src/cobalt_v2_runtime.rs
$VALF $NETF"

[ $# -eq 4 ] || { echo "usage: $0 <postfiatl1v2 clone> <build scratch> <build out> <out dir>" >&2; exit 2; }
for tool in git docker python3 sha256sum awk sed grep touch tar timeout cmp; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
case "$N" in '' | *[!0-9]* | 0) echo "TIMING_RUNS must be a positive integer" >&2; exit 2 ;; esac
REPO=$(cd "$1" && pwd) && SCR=$(cd "$2" && pwd) && BOUT=$(cd "$3" && pwd) || exit 2
for d in cargo rustup target base head; do [ -d "$SCR/$d" ] || { echo "not a build.sh scratch dir: $SCR" >&2; exit 2; }; done
for b in base-cobalt-lib head-cobalt-lib base-network-lib head-network-lib; do
  [ -x "$BOUT/bin/$b" ] || { echo "no $b in $BOUT/bin" >&2; exit 2; }
done
mkdir -p "$4" && OUT=$(cd "$4" && pwd) || exit 2
[ -z "$(ls -A "$OUT")" ] || { echo "not empty: $OUT" >&2; exit 2; }
[ ! -e "$SCR/deadline" ] || { echo "workspace exists, remove it first: $SCR/deadline" >&2; exit 2; }
mkdir -p "$OUT/bin" "$OUT/json" || exit 2
for b in base-cobalt-lib head-cobalt-lib base-network-lib head-network-lib; do cp "$BOUT/bin/$b" "$OUT/bin/$b" || exit 2; done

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
runbin() { # <workspace> <binary> <args...>: run a copied test binary capped, its source read-only at /src
  timeout 900 docker run --rm --network none --memory "$MEM" --memory-swap "$MEM" --cpus 3 \
    --user "$(id -u):$(id -g)" -e RUST_BACKTRACE=0 -v "$OUT/bin:/b:ro" -v "$SCR/$1:/src:ro" -w /src "$IMG" \
    "/b/$2" "${@:3}" </dev/null
}
series() { # <label> <workspace> <binary prefix>: each test alone N times; appends to timing.tsv / summary.tsv
  local label=$1 ws=$2 pre=$3 kind t loc i o rc fin res pass load
  while IFS='|' read -r kind t loc; do
    pass=0
    for i in $(seq 1 "$N"); do
      load=$(cut -d' ' -f1-3 /proc/loadavg)
      o=$(runbin "$ws" "$pre-$kind" --exact "$t" --test-threads 1 2>&1); rc=$?
      fin=$(sed -nE 's/^test result: .* finished in ([0-9.]+)s$/\1/p' <<<"$o" | tail -1)
      if [ "$rc" -eq 0 ] && grep -E '^test result: ok\. 1 passed; 0 failed' <<<"$o" >/dev/null; then
        res=PASS; pass=$((pass + 1))
      elif grep -E "panicked at $loc:[0-9]+:" <<<"$o" >/dev/null; then
        res=DEADLINE
      else
        res="FAIL($(grep -m1 'panicked at' <<<"$o" | red | cut -c1-160))"
      fi
      printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$label" "${t##*::}" "$i" "$res" "${fin:--}" "$load" >> "$OUT/timing.tsv"
      echo "  $label run $i/$N ${t##*::}: $res finished=${fin:--}s loadavg=$load"
    done
    echo "  $label ${t##*::}: $pass/$N passed"
    printf '%s\t%s\t%s\t%s\n' "$label" "${t##*::}" "$pass" "$N" >> "$OUT/summary.tsv"
  done <<< "$TESTS"
}
patch1() { # <file> <old> <new>: replace exactly one occurrence, print the diff
  local c
  c=$(grep -cF -- "$2" "$SCR/deadline/$1")
  [ "$c" -eq 1 ]; check $? "deadline line occurs exactly once in $1 ($c)"
  cp "$SCR/deadline/$1" "$OUT/orig.tmp"
  python3 -I -c 'import sys
p, old, new = sys.argv[1:4]
s = open(p).read()
open(p, "w").write(s.replace(old, new, 1))' "$SCR/deadline/$1" "$2" "$3"
  diff -u "$OUT/orig.tmp" "$SCR/deadline/$1" | sed -n '3,$p' | grep -E '^[-+]' | sed 's/^/  diff | /'
  [ "$(diff "$OUT/orig.tmp" "$SCR/deadline/$1" | grep -c '^[<>]')" -eq 2 ]; check $? "$1: exactly one line changed"
  rm -f "$OUT/orig.tmp"
}
build() { # <crate> <kind>: cargo test -p <crate> --lib --no-run in the deadline workspace, copy the lib test binary
  local crate=$1 kind=$2 rc t0 exe
  for f in $PRFILES; do touch "$SCR/deadline/$f"; done
  t0=$(date +%s)
  box deadline bash -c "cargo test -p $crate --lib --locked --offline --no-run \
    --message-format=json-render-diagnostics > /out/json/$kind.json 2> /tmp/b.err; rc=\$?; cat /tmp/b.err; exit \$rc" \
    > "$OUT/build-$kind.raw" 2>&1
  rc=$?
  red < "$OUT/build-$kind.raw" > "$OUT/build-$kind.txt" && rm -f "$OUT/build-$kind.raw"
  echo "  build deadline $kind: rc=$rc wall=$(( $(date +%s) - t0 ))s"
  check "$rc" "build deadline $kind exits 0"
  grep -E "^ *Compiling $crate " "$OUT/build-$kind.txt" >/dev/null
  check $? "build deadline $kind compiled $crate from this workspace (not served stale)"
  exe=$(python3 -I -c 'import json,sys
for l in open(sys.argv[1]):
    try: m = json.loads(l)
    except ValueError: continue
    if m.get("reason") == "compiler-artifact" and m.get("executable") and m["target"]["kind"] == ["lib"]: print(m["executable"])' "$OUT/json/$kind.json" | tail -1)
  [ -n "$exe" ] && cp "$SCR$exe" "$OUT/bin/deadline-$kind"; check $? "deadline-$kind test binary copied"
  [ -x "$OUT/bin/deadline-$kind" ] && ! cmp -s "$OUT/bin/head-$kind" "$OUT/bin/deadline-$kind"
  check $? "deadline-$kind binary differs from head-$kind"
}

echo "pr981 timing stage - $(date -u +%FT%TZ)"
echo "base $BASE, head $HEAD"
echo "bundle: timing.sh=$(sha256sum "$0" | cut -c1-16) runs per series N=$N"
echo "host: $(nproc) cpus; containers --network none --memory $MEM --memory-swap $MEM --cpus 3, CARGO_BUILD_JOBS=1"
printf 'series\ttest\trun\tresult\tfinished_s\tloadavg_1_5_15\n' > "$OUT/timing.tsv"
: > "$OUT/summary.tsv"

step "0. the wall-clock assertions are unchanged test code"
for f in "$VALF" "$NETF"; do
  git -C "$REPO" diff --quiet "$BASE" "$HEAD" -- "$f"; check $? "$f identical at base and head"
done
git -C "$REPO" show "$HEAD:$VALF" | sed -n '264,267p' | sed "s#^#  $VALF | #"
git -C "$REPO" show "$HEAD:$NETF" | sed -n '89,95p' | sed "s#^#  $NETF | #"

step "A. build.sh base and head binaries, each test alone, deadlines as in the code"
(cd "$OUT/bin" && sha256sum base-* head-*) | sed 's/^/  /'
series base base base
series head head head

step "B. review-only deadline workspace: head with two test-side deadline lines relaxed, nothing else changed"
mkdir -p "$SCR/deadline" && git -C "$REPO" archive "$HEAD" | tar -x -C "$SCR/deadline"
check $? "head workspace extracted"
patch1 "$VALF" "$VALOLD" "$VALNEW"
patch1 "$NETF" "$NETOLD" "$NETNEW"
build postfiat-consensus-cobalt cobalt-lib
build postfiat-network network-lib
if [ -x "$OUT/bin/deadline-cobalt-lib" ] && [ -x "$OUT/bin/deadline-network-lib" ]; then
  series deadline deadline deadline
fi

step "C. summary (series, test, passed, runs)"
sed 's/^/  /' "$OUT/summary.tsv"
awk -F'\t' 'NR > 1 && $4 != "PASS" && $4 != "DEADLINE" {n++} END {exit n > 0}' "$OUT/timing.tsv"
check $? "every non-pass is the test's own wall-clock assertion panic (no other failure)"
nd=$(awk -F'\t' '$1 == "deadline"' "$OUT/summary.tsv" | wc -l)
awk -F'\t' '$1 == "deadline" && $3 != $4 {n++} END {exit n > 0}' "$OUT/summary.tsv" && [ "$nd" -eq 3 ]
check $? "with the relaxed deadlines every run of every test passes ($nd tests)"
(cd "$OUT/bin" && sha256sum ./*) | sed 's/^/  /'
rm -rf "${SCR:?}/deadline"
echo
echo "$(date -u +%FT%TZ) RESULT fails=$fails"
[ "$fails" -eq 0 ]
