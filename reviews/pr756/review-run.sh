#!/usr/bin/env bash
# Independent Linux reproduction of postfiatorg/postfiatl1v2 PR #756 (fee-sizing benchmark suite).
# Usage: review-run.sh <postfiatl1v2 clone> <scratch dir> <out dir>
#   <postfiatl1v2 clone>  any clone that has (or can fetch) the pinned head and base
#   <scratch dir>         new or empty dir: worktree, guard-test and probe scratch
#   <out dir>             new or empty dir: run<N>.jsonl / run<N>.stderr / comparison.csv are written here
# Cargo runs only in throwaway rust:1.95.0-bookworm containers (--rm, CPU and memory capped, nice 15);
# only the two dependency fetches (step 4 probe, step 5 head) use the network (crates.io); builds,
# benchmarks, tests and probes run with --network none.
# The live postfiatd containers are only read (docker inspect) before and after.
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0. Reproduction
# discrepancies (FINDING / DISCREPANCY lines) are reported, not counted as failures.
set -uo pipefail
export TZ=UTC

BASE=13a1affac19915333bf46854d352a5d45d9dff2f
HEAD=f45e96af2739ea0bb63988d339c5afb59231a77a
IMG=rust:1.95.0-bookworm
RUNS=${RUNS:-3}
BENCH_CPUS=${BENCH_CPUS:-3}   # of 4 vCPUs; one is left for the live node
BUILD_CPUS=${BUILD_CPUS:-2}
MEM=${MEM:-4g}
BUILD_JOBS=${BUILD_JOBS:-1}   # 2 parallel opt-level-3 rustc of postfiat-node were OOM-killed at 4g (dev build 2026-12-15)
CACHE=${PR756_CACHE:-$HOME/.cache/pr756}   # default home of the three caches below
RUSTUP_DIR=${RUSTUP_DIR:-$CACHE/rustup}; CARGO_DIR=${CARGO_DIR:-$CACHE/cargo}; TARGET_DIR=${TARGET_DIR:-$CACHE/target}
HERE=$(cd "$(dirname "$0")" && pwd)

[ $# -eq 3 ] || { echo "usage: $0 <postfiatl1v2 clone> <scratch dir> <out dir>" >&2; exit 2; }
for tool in git docker python3 sha256sum grep awk sed sort nproc; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
REPO=$(cd "$1" && pwd) || exit 2
mkdir -p "$2" "$3" && SCR=$(cd "$2" && pwd) && OUT=$(cd "$3" && pwd) || exit 2
for d in "$SCR" "$OUT"; do [ -z "$(ls -A "$d")" ] || { echo "not empty: $d" >&2; exit 2; }; done
mkdir -p "$RUSTUP_DIR" "$CARGO_DIR" "$TARGET_DIR/track1b-tmp"

fails=0
check() { # <0|1> <text>
  if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi
}
STOP_AFTER=${STOP_AFTER:-}   # rehearsal only: stop after step N, exit 3 (never a PASS)
step() {
  local n=${1%%.*}
  if [ -n "$STOP_AFTER" ] && [ "$n" -gt "$STOP_AFTER" ]; then
    echo; echo "RESULT fails=$fails PARTIAL (STOP_AFTER=$STOP_AFTER, rehearsal only)"; exit 3
  fi
  echo; echo "## $*  ($(date -u +%FT%TZ))"
}
cargo_c() { # <cpus> <network: bridge|none> <args...> : cargo in the pinned image, tree at /src
  local cpus=$1 net=$2; shift 2
  docker run --rm --network "$net" --cpus "$cpus" --memory "$MEM" --memory-swap "$MEM" \
    --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -e RUSTUP_HOME=/rustup -e CARGO_HOME=/cargo -e CARGO_TARGET_DIR=/target -e TMPDIR=/target/track1b-tmp \
    -e CARGO_BUILD_JOBS="$BUILD_JOBS" -e CARGO_INCREMENTAL=0 -e CARGO_PROFILE_DEV_DEBUG=0 -e CARGO_PROFILE_TEST_DEBUG=0 \
    -e PATH=/usr/local/cargo/bin:/usr/bin:/bin \
    -v "$RUSTUP_DIR:/rustup" -v "$CARGO_DIR:/cargo" -v "$TARGET_DIR:/target" -v "$SCR/head:/src" -w /src \
    "$IMG" nice -n 15 "$@"
}
live_nodes() { # read-only: name, state, start time of local postfiatd containers (no exec)
  docker ps -a --filter name=postfiatd --format '{{.Names}}' | sort | while read -r c; do
    docker inspect -f '{{.Name}} {{.State.Status}} {{.State.StartedAt}} restarts={{.RestartCount}}' "$c"
  done
}

step "1. guard, pins, environment"
BEFORE=$(live_nodes); echo "# live node containers (before):"; echo "${BEFORE:-<none>}"
git -C "$REPO" fetch -q origin main 2>/dev/null || true
git -C "$REPO" fetch -q origin "pull/756/head" 2>/dev/null || true
echo "base=$BASE head=$HEAD origin/main(now)=$(git -C "$REPO" rev-parse origin/main 2>/dev/null)"
for c in "$BASE" "$HEAD"; do git -C "$REPO" cat-file -e "$c^{commit}" 2>/dev/null; check $? "commit $c present"; done
[ "$(git -C "$REPO" merge-base "$BASE" "$HEAD")" = "$BASE" ]; check $? "base is an ancestor of head"
git -C "$REPO" log --format='%h %ad %s' --date=iso-strict "$BASE..$HEAD"
git -C "$REPO" worktree add -q --detach "$SCR/head" "$HEAD" || exit 2
# cargo rebuilds path crates whose sources are newer than their artifacts; a new worktree has fresh mtimes,
# so pin every tracked file to the head commit time (same bytes -> a warm target cache stays valid)
ct=$(git -C "$SCR/head" log -1 --format=%ct HEAD)
git -C "$SCR/head" ls-files -z | (cd "$SCR/head" && xargs -0 touch -h -d "@$ct")
newer=$(find "$SCR/head" -path "$SCR/head/.git" -prune -o -type f -newermt "@$((ct + 1))" -print | wc -l)
echo "worktree mtimes pinned to head commit time $(date -u -d "@$ct" +%FT%TZ): files newer=$newer"
[ "$newer" = 0 ]; check $? "worktree sources carry the head commit time"
echo "host: nproc=$(nproc) $(grep -m1 'model name' /proc/cpuinfo | sed 's/.*: //') mem=$(awk '/MemTotal/{printf "%.1f GiB", $2/1048576}' /proc/meminfo) kernel=$(uname -r | sed 's/-[0-9]*-generic$/-generic/')"
echo "container caps: benchmarks --cpus $BENCH_CPUS, build --cpus $BUILD_CPUS -j $BUILD_JOBS, --memory $MEM (no swap), nice 15"
docker image inspect -f 'image {{index .RepoDigests 0}}' "$IMG"
docker run --rm --network none "$IMG" sh -c 'rustc --version; cargo --version; echo "container nproc=$(nproc)"'
python3 --version

step "2. non-test diff: consensus, replay and fee code"
git -C "$REPO" diff --stat "$BASE" "$HEAD" | sed 's/^/DIFF /'
mapfile -t nontest < <(git -C "$REPO" diff --name-only "$BASE" "$HEAD" -- '*.rs' | grep -vE '_tests\.rs$|/tests/')
echo "non-test-named .rs files changed: ${nontest[*]:-<none>}"
ok=0
for f in "${nontest[@]}"; do
  if [ "$f" = benchmarks/fee-sizing/measure.rs ]; then echo "  $f: benchmark helper, compiled only via #[path] from test modules"; continue; fi
  if [ "$f" = crates/execution/src/tests.rs ]; then
    # included as a whole by lib.rs inside #[cfg(test)] mod tests { include!("tests.rs"); }
    inc=$(grep -n -B2 'include!("tests.rs");' "$SCR/head/crates/execution/src/lib.rs" | tr '\n' ' ')
    echo "  $f: whole file included by lib.rs: $inc"
    grep -B2 'include!("tests.rs");' "$SCR/head/crates/execution/src/lib.rs" | grep -q '^#\[cfg(test)\]$' || ok=1
    continue
  fi
  # every added line must sit after the file's #[cfg(test)] mod tests opener
  cfg=$(grep -n -A1 '^#\[cfg(test)\]' "$SCR/head/$f" | grep -E '^[0-9]+-mod tests \{' | head -1 | cut -d- -f1)
  added=$(git -C "$REPO" diff -U0 "$BASE" "$HEAD" -- "$f" | awk '/^@@/{split($3,a,","); sub(/\+/,"",a[1]); print a[1]}')
  echo "  $f: #[cfg(test)] mod tests at L$cfg; added hunks start at L$(echo "$added" | tr '\n' ' ')"
  for l in $added; do [ -n "$cfg" ] && [ "$l" -gt "$cfg" ] || ok=1; done
done
check $ok "every non-test-named .rs change is inside #[cfg(test)] mod tests or is the benchmark helper"
for f in crates/execution/src/fees_offer_planning.rs crates/execution/src/owned_transfer.rs crates/execution/src/fastswap.rs \
         crates/node/src/orchard_state_application.rs crates/execution/src/pq_proof_quota.rs; do
  mapfile -t p < <(git -C "$REPO" ls-tree -r --name-only "$HEAD" | grep -E "(^|/)$(basename "$f")$")
  n=0; [ ${#p[@]} = 0 ] || n=$(git -C "$REPO" diff --name-only "$BASE" "$HEAD" -- "${p[@]}" | wc -l)
  echo "  fee-rule file named by the report: $(basename "$f") at ${p[*]:-<not found>} -> changed files: $n"
  [ ${#p[@]} -gt 0 ] && [ "$n" = 0 ]; check $? "report fee-rule file $(basename "$f") exists at head and is unchanged"
done
cn=$(git -C "$REPO" diff -U0 "$BASE" "$HEAD" -- "${nontest[@]}" | grep -E '^\+' | grep -vE '^\+\+\+' | grep -ciE 'const .*(fee|atom)|consensus|replay' || true)
echo "  added lines in non-test-named files mentioning const fee/atom, consensus or replay: $cn"
[ "$cn" = 0 ]; check $? "no fee constant, consensus or replay code added outside test modules"

step "3. report and PR-description figures recomputed from the baseline (claims.py)"
python3 -I "$HERE/claims.py" "$SCR/head/docs/status/empirical-fee-sizing-and-soak-20261215.md" \
  "$SCR/head/benchmarks/fee-sizing/baseline-20261215.jsonl" "$SCR/head/benchmarks/fee-sizing/run" | tee "$OUT/claims.txt"
check "${PIPESTATUS[0]}" "claims.py ran (structure found)"
echo "# floors passed to measure() as literals instead of a fee-function result:"
grep -rn -A6 'measure($' "$SCR/head/crates" --include='*.rs' | grep -E '^\S+-[0-9]+-\s+[0-9]+,$' | sed "s#$SCR/head/##; s/^/FINDING literal-floor /"

step "4. offline unit tests of the review scripts and probes of the PR's run/measure.rs"
docker run --rm --network none --user "$(id -u):$(id -g)" -e PYTHONDONTWRITEBYTECODE=1 -v "$HERE:/r:ro" -w /r \
  python:3.12-slim python -I -m unittest discover -s tests -v 2>&1 | tail -4
check "${PIPESTATUS[0]}" "compare.py unit tests (python:3.12-slim, offline)"
docker run --rm --network none --user "$(id -u):$(id -g)" -e HOME=/tmp -v "$HERE/tests:/t:ro" \
  -v "$SCR/head/benchmarks/fee-sizing/run:/run.sh:ro" --tmpfs /s:exec "$IMG" bash /t/guard_test.sh /run.sh /s/g
check $? "guard_test.sh: run exits 0 only for exactly 14 rows; 13/15/0 rows and a cargo failure exit non-zero"
cp -r "$HERE/tests/measure_probe" "$SCR/probe" && cp "$SCR/head/benchmarks/fee-sizing/measure.rs" "$SCR/probe/src/measure.rs"
# same toolchain pin as the PR tree: a fresh rustup cache has no default toolchain outside it
cp "$SCR/head/rust-toolchain.toml" "$SCR/probe/rust-toolchain.toml"
probe_c() { # <network: bridge|none> <args...> : cargo in the pinned image, probe crate at /p
  local net=$1; shift
  docker run --rm --network "$net" --cpus 1 --memory 2g --user "$(id -u):$(id -g)" -e HOME=/tmp -e RUSTUP_HOME=/rustup \
    -e CARGO_HOME=/cargo -e CARGO_TARGET_DIR=/p/target -e PATH=/usr/local/cargo/bin:/usr/bin:/bin \
    -v "$RUSTUP_DIR:/rustup" -v "$CARGO_DIR:/cargo" -v "$SCR/probe:/p" -w /p "$IMG" "$@"
}
# the probe's own Cargo.lock (serde_json) is not part of the head's lock: fetch it first, a fresh cache has neither
probe_c bridge cargo fetch --locked > "$SCR/probe-fetch.out" 2>&1; check $? "probe cargo fetch --locked"
probe_c none \
  cargo test --offline --locked -q -- --nocapture --test-threads=1 > "$SCR/probe.out" 2>&1; rc=$?
grep -E 'panicked at|state drift|^test result|^PROBE' "$SCR/probe.out"
row=$(grep -m1 '"family":"probe_constant"' "$SCR/probe.out")
python3 -I -c 'import json,sys; r=json.loads(sys.argv[1]); s=r["sorted_ns"]
ok = len(s)==40 and r["warmup"]==3 and r["p50_ms"]==s[19]/1e6 and r["p95_ms"]==s[37]/1e6 and r["state_delta_bytes"]==3
print("probe row:", {k: r[k] for k in r if k != "sorted_ns"}, "p50==sorted_ns[19]/1e6 and p95==sorted_ns[37]/1e6:", ok)
sys.exit(0 if ok else 1)' "$row" 2>&1; prc=$?
[ "$rc" = 0 ] && [ "$prc" = 0 ] && grep -q '^PROBE prepared=43 executed=43$' "$SCR/probe.out" && grep -q 'test result: ok. 4 passed' "$SCR/probe.out"
check $? "measure.rs probe: 43 prepares/executes, drift in a warm-up or timed sample panics, p50/p95 = samples 20/38"

step "5. build the pinned head (release, locked; network for crates.io only)"
cargo_c "$BUILD_CPUS" bridge cargo fetch --locked > "$SCR/fetch.out" 2>&1; check $? "cargo fetch --locked"
cargo_c "$BUILD_CPUS" none cargo test --release --locked --offline -p postfiat-execution --features new-devnet-accounts --lib --no-run > "$SCR/b1.out" 2>&1
check $? "release build: postfiat-execution lib tests (new-devnet-accounts)"
cargo_c "$BUILD_CPUS" none cargo test --release --locked --offline -p postfiat-node --lib --bin postfiat-node --no-run > "$SCR/b2.out" 2>&1
check $? "release build: postfiat-node lib + bin tests"
grep -hE '^ *(Finished|Executable)' "$SCR/b1.out" "$SCR/b2.out" | sed "s#(/target/#(<target>/#"

step "6. stated checks: fmt, clippy -D warnings, measurement test count"
cargo_c "$BUILD_CPUS" none cargo fmt --all -- --check > "$SCR/fmt.out" 2>&1; rc=$?
echo "cargo fmt --all -- --check exit=$rc diff_lines=$(grep -c '^Diff in' "$SCR/fmt.out")"; check $rc "cargo fmt --all --check"
cargo_c "$BUILD_CPUS" none cargo clippy --release --locked --offline -p postfiat-execution -p postfiat-node \
  --features postfiat-execution/new-devnet-accounts --lib --tests -- -D warnings > "$SCR/clippy.out" 2>&1; rc=$?
echo "cargo clippy (execution+node lib and tests, release, -D warnings) exit=$rc warnings=$(grep -c '^warning' "$SCR/clippy.out") errors=$(grep -c '^error' "$SCR/clippy.out")"
check $rc "clippy -D warnings on the two benchmark crates"
for spec in "postfiat-execution --features new-devnet-accounts --lib" "postfiat-node --lib --bin postfiat-node"; do
  # shellcheck disable=SC2086
  cargo_c 1 none cargo test --release --locked --offline -p $spec empirical_fee -- --ignored --list > "$SCR/list.out" 2>/dev/null
  grep ': test$' "$SCR/list.out" | sed "s/^/LIST ${spec%% *} /"
done | tee "$SCR/lists.out"
n=$(grep -c ': test$' "$SCR/lists.out")
echo "measurement tests selected by the run filter: $n"; [ "$n" = 9 ]; check $? "9 measurement tests (PR: 9/9)"

step "7. $RUNS benchmark runs of benchmarks/fee-sizing/run as committed (--cpus $BENCH_CPUS, --network none)"
for i in $(seq 1 "$RUNS"); do
  t0=$(date -u +%s)
  # shellcheck disable=SC2016  # $TMPDIR expands inside the container
  cargo_c "$BENCH_CPUS" none bash -c 'mkdir -p "$TMPDIR" && benchmarks/fee-sizing/run' > "$OUT/run$i.jsonl" 2> "$OUT/run$i.stderr"; rc=$?
  echo "RUN $i exit=$rc rows=$(wc -l < "$OUT/run$i.jsonl") seconds=$(( $(date -u +%s) - t0 )) stdout_sha256=$(sha256sum < "$OUT/run$i.jsonl" | cut -c1-16)"
  grep -E '^test .* \.\.\. |^test result:' "$OUT/run$i.stderr" | sed "s/^/RUN $i /"
  check $rc "run $i: benchmarks/fee-sizing/run exit 0 (14-row guard passed)"
  sed -i "s#$TARGET_DIR#<target>#g; s#$CARGO_DIR#<cargo>#g; s#$SCR#<scratch>#g; s#$HOME#<home>#g" "$OUT/run$i.stderr"
done

step "8. comparison with baseline-20261215.jsonl (compare.py, tolerance x2)"
runs=(); for i in $(seq 1 "$RUNS"); do runs+=("$OUT/run$i.jsonl"); done
python3 -I "$HERE/compare.py" "$SCR/head/benchmarks/fee-sizing/baseline-20261215.jsonl" "${runs[@]}" \
  --csv "$OUT/comparison.csv" | sed "s#$OUT/#<out>/#" | tee "$OUT/compare.txt"
check "${PIPESTATUS[0]}" "compare.py: every run well formed (schema, 14 families, nearest-rank p50/p95)"
if grep -q 'deterministic_discrepancies=0 ' "$OUT/compare.txt"; then
  echo "FINDING none: payload, state delta, floor, warmup and samples match the baseline in every run"
else
  grep '^DISCREPANCY' "$OUT/compare.txt" | sed 's/^/FINDING /'
fi

step "9. eight Rayon workers vs the CPU cap (proof families, one extra pass each)"
for t in 8 "$BENCH_CPUS"; do
  cargo_c "$BENCH_CPUS" none env RAYON_NUM_THREADS="$t" cargo test --release --locked --offline -p postfiat-node --lib \
    empirical_fee:: -- --ignored --nocapture --test-threads=1 2> "$SCR/rayon$t.err" | grep -E '^\{.*"family":' > "$OUT/rayon$t.jsonl"
  python3 -I -c 'import json,sys
for l in open(sys.argv[1]): r=json.loads(l); print("RAYON", sys.argv[2], r["family"], "p50_ms=%.3f p95_ms=%.3f" % (r["p50_ms"], r["p95_ms"]))' "$OUT/rayon$t.jsonl" "$t"
  n=$(wc -l < "$OUT/rayon$t.jsonl"); [ "$n" = 3 ]; check $? "RAYON_NUM_THREADS=$t pass produced the 3 proof rows"
done

step "10. live node untouched"
AFTER=$(live_nodes); echo "${AFTER:-<none>}"
[ "$BEFORE" = "$AFTER" ]; check $? "local postfiatd containers: same state, start time and restart count"
git -C "$REPO" worktree remove --force "$SCR/head"
left=$(docker ps --filter ancestor="$IMG" -q | wc -l); [ "$left" = 0 ]; check $? "no $IMG container left running"

echo
echo "RESULT fails=$fails"
[ "$fails" = 0 ]
