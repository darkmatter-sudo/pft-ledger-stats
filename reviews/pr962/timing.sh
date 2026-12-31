#!/usr/bin/env bash
# Timing stage of the independent Linux review of postfiatorg/postfiatl1v2 PR #962. Runs after build.sh and reuses its
# scratch dir (toolchain, crate cache, shared target dir). Appends edge/timing_harness.rs to
# crates/consensus_cobalt/src/v2/sync_tests.rs in fresh git-archive workspaces of BOTH the base and the head pin, builds
# each postfiat-consensus-cobalt lib test binary with --release, and runs the harness RUNS times per pin, alternating
# base/head, each run in its own --cpus 3 throwaway container. The harness builds a 50-pruned-slot store and prints the
# first (compacting) prune, the median of 20 no-op L1 blocks (mark_block_final twice + prune_finalized), and one real
# CHECK prune. Reported as direction only (head faster / slower than base per metric, medians over runs); a 4-core host
# with a live validator on it is not a benchmark machine, and the PR's 6-process load benchmark is not run.
# Usage: timing.sh <postfiatl1v2 clone> <build.sh scratch dir> <out dir>
# Every container: --network none --memory 4500m --memory-swap 4500m, CARGO_BUILD_JOBS=1. No live node, key, wallet or
# RPC is touched. Prints CHECK lines, ends with "RESULT fails=N".
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8
HOME=${HOME:-$(getent passwd "$(id -u)" | cut -d: -f6)}

HEAD=163138462d652d44fac59dfb20dd2d243d5b3563
BASE=7ab5b1a8b00f258e249d877b927b1880b7f7113f
IMG=rust:1.95.0-bookworm
MEM=4500m
CPUS=3
RUNS=5
HARNESS=crates/consensus_cobalt/src/v2/sync_tests.rs
TEST=v2::slots_tests::sync_tests::review_timing_pr962::review_timing_noop_and_check_prune_on_50_pruned_slots
PRFILES="crates/consensus_cobalt/src/v2/slots.rs crates/consensus_cobalt/src/v2/sync.rs crates/consensus_cobalt/src/v2/sync_tests.rs"
METRICS=(first_prune_ms noop_iter_ms check_prune_ms)

[ $# -eq 3 ] || { echo "usage: $0 <postfiatl1v2 clone> <build scratch> <out dir>" >&2; exit 2; }
for tool in git docker python3 sha256sum awk sed grep touch tar timeout; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
HERE=$(cd "$(dirname "$0")" && pwd)
[ -f "$HERE/edge/timing_harness.rs" ] || { echo "missing bundle file: edge/timing_harness.rs" >&2; exit 2; }
REPO=$(cd "$1" && pwd) && SCR=$(cd "$2" && pwd) || exit 2
for d in cargo rustup target; do [ -d "$SCR/$d" ] || { echo "not a build.sh scratch dir: $SCR" >&2; exit 2; }; done
mkdir -p "$3" && OUT=$(cd "$3" && pwd) || exit 2
[ -z "$(ls -A "$OUT")" ] || { echo "not empty: $OUT" >&2; exit 2; }
for ws in tbase thead; do [ ! -e "$SCR/$ws" ] || { echo "workspace exists, remove it first: $SCR/$ws" >&2; exit 2; }; done
mkdir -p "$OUT/bin" "$OUT/json" || exit 2

fails=0
check() { if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi; }
step() { echo; echo "## $*"; }
red() { sed -E "s#$SCR#<scratch>#g; s#$OUT#<out>#g; s#$REPO#<l1v2>#g; s#(^|[ \"'=(:])$HOME/#\1<home>/#g"; }
box() { # <workspace> <cmd...>
  docker run --rm --network none --memory "$MEM" --memory-swap "$MEM" --cpus "$CPUS" --user "$(id -u):$(id -g)" \
    -e HOME=/tmp -e RUSTUP_HOME=/rustup -e CARGO_HOME=/cargo -e PATH=/usr/local/cargo/bin:/usr/bin:/bin \
    -e CARGO_TARGET_DIR=/target -e CARGO_BUILD_JOBS=1 -e CARGO_INCREMENTAL=0 -e CARGO_TERM_COLOR=never \
    -e CARGO_PROFILE_RELEASE_DEBUG=0 -e RUST_BACKTRACE=0 \
    -v "$SCR/rustup:/rustup" -v "$SCR/cargo:/cargo" -v "$SCR/target:/target" -v "$OUT:/out" \
    -v "$SCR/$1:/src" -w /src "$IMG" nice -n 15 "${@:2}"
}
workspace() { # <name> <sha>: fresh git-archive workspace of <sha> with the timing harness appended
  mkdir -p "$SCR/$1" && git -C "$REPO" archive "$2" | tar -x -C "$SCR/$1" || return 1
  mkdir -p "$SCR/$1/.git/refs/heads" && echo "$2" > "$SCR/$1/.git/HEAD"
  touch -d "@$(git -C "$REPO" log -1 --format=%ct "$2")" "$SCR/$1/.git/HEAD"
  cat "$HERE/edge/timing_harness.rs" >> "$SCR/$1/$HARNESS"
}
build() { # <workspace> <tag>
  local ws=$1 tag=$2 t0 rc exe f
  for f in $PRFILES; do touch "$SCR/$ws/$f"; done
  t0=$(date +%s)
  box "$ws" bash -c "cargo test --release -p postfiat-consensus-cobalt --lib --locked --offline --no-run \
    --message-format=json-render-diagnostics > /out/json/$tag.json 2> /tmp/b.err; rc=\$?; cat /tmp/b.err; exit \$rc" \
    > "$OUT/build-$tag.raw" 2>&1
  rc=$?
  red < "$OUT/build-$tag.raw" > "$OUT/build-$tag.txt" && rm -f "$OUT/build-$tag.raw"
  echo "  build $tag: rc=$rc wall=$(( $(date +%s) - t0 ))s compiled=$(grep -cE '^ *(Compiling|Checking) ' "$OUT/build-$tag.txt")"
  grep -A1 -E '^error(\[E[0-9]+\])?:' "$OUT/build-$tag.txt" | grep -vE '^--$' | head -12 | sed 's/^/    /'
  check "$rc" "release build $tag exits 0"
  grep -qE '^ *Compiling postfiat-consensus-cobalt ' "$OUT/build-$tag.txt"
  check $? "build $tag compiled postfiat-consensus-cobalt from this workspace (not served stale)"
  exe=$(python3 -I -c 'import json,sys
for l in open(sys.argv[1]):
    try: m = json.loads(l)
    except ValueError: continue
    if m.get("reason") == "compiler-artifact" and m.get("executable") and m["target"]["kind"] == ["lib"]: print(m["executable"])' "$OUT/json/$tag.json" | tail -1)
  [ -n "$exe" ] && cp "$SCR$exe" "$OUT/bin/$tag"; check $? "build $tag test binary copied"
}

echo "pr962 timing stage - $(date -u +%FT%TZ)"
echo "head $HEAD"
echo "base $BASE"
echo "bundle: timing.sh=$(sha256sum "$0" | cut -c1-16) timing_harness.rs=$(sha256sum "$HERE/edge/timing_harness.rs" | cut -c1-16)"
echo "containers: --network none --memory $MEM --memory-swap $MEM --cpus $CPUS, CARGO_BUILD_JOBS=1; runs: $RUNS per pin, alternating"
echo "host: $(nproc) cpus, load $(cut -d' ' -f1-3 /proc/loadavg)"

step "1. release builds with the harness appended (base, head)"
workspace tbase "$BASE"; check $? "base workspace + harness"
workspace thead "$HEAD"; check $? "head workspace + harness"
build tbase base
build thead head
# shellcheck disable=SC2016 # expanded inside the container
docker run --rm --network none --memory "$MEM" --memory-swap "$MEM" --cpus "$CPUS" "$IMG" bash -c \
  'echo "memory.max=$(cat /sys/fs/cgroup/memory.max) memory.swap.max=$(cat /sys/fs/cgroup/memory.swap.max) cpu.max=$(cat /sys/fs/cgroup/cpu.max)"' \
  2>&1 | sed 's/^/  /' | tee "$OUT/limits.txt"
grep -q 'memory.max=4718592000 ' "$OUT/limits.txt"; check $? "memory.max = 4718592000 (4500m)"
grep -q 'memory.swap.max=0 ' "$OUT/limits.txt"; check $? "memory.swap.max = 0"
grep -q 'cpu.max=300000 100000' "$OUT/limits.txt"; check $? "cpu.max = 300000 100000 (3 cpus)"

step "2. $RUNS alternating runs per pin"
for i in $(seq 1 "$RUNS"); do
  for pin in base head; do
    ws=tbase; [ $pin = head ] && ws=thead
    timeout 900 docker run --rm --network none --memory "$MEM" --memory-swap "$MEM" --cpus "$CPUS" \
      --user "$(id -u):$(id -g)" -e RUST_BACKTRACE=0 -v "$OUT/bin:/b:ro" -v "$SCR/$ws:/src:ro" -w /tmp "$IMG" \
      "/b/$pin" --exact "$TEST" --nocapture --test-threads 1 > "$OUT/run-$pin-$i.raw" 2>&1
    rc=$?
    red < "$OUT/run-$pin-$i.raw" > "$OUT/run-$pin-$i.txt" && rm -f "$OUT/run-$pin-$i.raw"
    check "$rc" "run $i $pin exits 0 ($(grep -c '^TIMING ' "$OUT/run-$pin-$i.txt") TIMING lines, load $(cut -d' ' -f1 /proc/loadavg))"
    grep -q '^test result: ok. 1 passed' "$OUT/run-$pin-$i.txt"; check $? "run $i $pin: harness test passed"
    grep '^TIMING ' "$OUT/run-$pin-$i.txt" | sed "s/^/  $pin $i | /"
  done
done

step "3. medians over runs and direction (head vs base)"
python3 -I - "$OUT" "$RUNS" "${METRICS[@]}" <<'PY' | tee "$OUT/summary.txt"
import re, statistics, sys
out, runs, metrics = sys.argv[1], int(sys.argv[2]), sys.argv[3:]
vals = {}
for pin in ("base", "head"):
    for i in range(1, runs + 1):
        for line in open(f"{out}/run-{pin}-{i}.txt"):
            if not line.startswith("TIMING "):
                continue
            words = line.split()
            m = words[1].split("=")[0]
            if m == "noop_iter_ms":
                v = float(re.search(r"median=([0-9.]+)", line).group(1))
            elif m in metrics:
                v = float(words[1].split("=")[1])
            else:
                continue
            vals.setdefault((m, pin), []).append(v)
ok = True
for m in metrics:
    b, h = vals.get((m, "base"), []), vals.get((m, "head"), [])
    if len(b) != runs or len(h) != runs:
        print(f"CHECK FAIL {m}: {len(b)} base / {len(h)} head values, expected {runs} each")
        ok = False
        continue
    mb, mh = statistics.median(b), statistics.median(h)
    direction = "head FASTER" if mh < mb else "head SLOWER" if mh > mb else "equal"
    overlap = "ranges overlap" if min(b) <= max(h) and min(h) <= max(b) else "ranges disjoint"
    print(f"DIRECTION {m}: base median {mb:.3f} ms (min {min(b):.3f} max {max(b):.3f}) | "
          f"head median {mh:.3f} ms (min {min(h):.3f} max {max(h):.3f}) | {direction}, {overlap}")
sys.exit(0 if ok else 1)
PY
check $? "every metric has $RUNS base and $RUNS head values"

step "4. binaries"
(cd "$OUT/bin" && sha256sum ./*) | sed 's/^/  /'
cmp -s "$OUT/bin/base" "$OUT/bin/head"; [ $? -eq 1 ]; check $? "base and head binaries differ"

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
