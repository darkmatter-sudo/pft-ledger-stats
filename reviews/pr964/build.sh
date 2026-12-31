#!/usr/bin/env bash
# Build stage of the independent Linux review of postfiatorg/postfiatl1v2 PR #964 (secondfmaster, "cobalt v2: close
# seven review follow-ups from PRs #955, #956, and #957"): runs `cargo fmt --all -- --check` and `cargo clippy ...
# -D warnings` for the four touched crates at the head pin, then builds at head the test binaries of every touched
# target the card names (postfiat-network lib, postfiat-consensus-cobalt lib, postfiat-node lib, and the postfiat-node
# integration targets cobalt_v2_blocks, cobalt_v2_catchup and cobalt_v2_six_process) with --locked --offline and
# CARGO_BUILD_JOBS=1 in a memory- and CPU-capped throwaway container, and records toolchain versions, the container's
# own cgroup memory.max / memory.swap.max / cpu.max readback, per-build exit codes and wall times, and the SHA256 of
# each test binary. Base builds for the red-green stage are done by redgreen.sh, not here.
# Usage: build.sh <postfiatl1v2 clone> <scratch dir> <out dir>
#   <postfiatl1v2 clone>  any full clone of the public repo (pins are fetched by SHA)
#   <scratch dir>         new or empty dir (git-archive workspace, cargo/rustup homes, target dir); >= 15 GiB free
#   <out dir>             new or empty dir; receives build transcripts and bin/ (copied test binaries)
# Head = the task card pin 1e5eec93 (merged unchanged as 5c500a6a, see pins.sh).
# Network: git fetch of the public repo, plus one throwaway container of the local image rust:1.95.0-bookworm (never
# pulled here) that installs the pinned toolchain from rust-toolchain.toml into a scratch RUSTUP_HOME and runs
# `cargo fetch --locked`. Every build runs with --network none. No live node, key, wallet or RPC is touched.
# Host limitation (disclosed): 4 cores / 7.6 GiB; builds use 3 CPUs.
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8
HOME=${HOME:-$(getent passwd "$(id -u)" | cut -d: -f6)}

PR=964
HEAD=1e5eec933113491f38e8627f893045993298547b # card head (merged unchanged as 5c500a6a)
BASE=e066ca43528ac9e77a64a7e3576026af0212b0f9 # card base
IMG=rust:1.95.0-bookworm
MEM=4500m
BUILD_CPUS=3

[ $# -eq 3 ] || { echo "usage: $0 <postfiatl1v2 clone> <scratch dir> <out dir>" >&2; exit 2; }
for tool in git docker sha256sum awk sed grep df touch tar; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
docker image inspect "$IMG" >/dev/null 2>&1 || { echo "missing local docker image: $IMG" >&2; exit 2; }
REPO=$(cd "$1" && pwd) || exit 2
mkdir -p "$2" "$3" && SCR=$(cd "$2" && pwd) && OUT=$(cd "$3" && pwd) || exit 2
[ -z "$(ls -A "$SCR")" ] || { echo "not empty: $SCR" >&2; exit 2; }
[ -z "$(ls -A "$OUT")" ] || { echo "not empty: $OUT" >&2; exit 2; }
AVAIL_GIB=$(df -Pk "$SCR" | awk 'NR == 2 {print int($4 / 1048576)}')
[ "$AVAIL_GIB" -ge 15 ] || { echo "need >= 15 GiB free under $SCR (have $AVAIL_GIB)" >&2; exit 2; }
mkdir -p "$SCR/cargo" "$SCR/rustup" "$SCR/target" "$OUT/bin" || exit 2

fails=0
check() { # <0|1> <text>
  if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi
}
step() { echo; echo "## $*"; }
red() { sed -E "s#$SCR#<scratch>#g; s#$OUT#<out>#g; s#$REPO#<l1v2>#g; s#(^|[ \"'=(:])$HOME/#\1<home>/#g"; }
box() { # <net|none> <workspace> <cmd...>: throwaway rust container as this user, workspace mounted at /src
  docker run --rm --network "$( [ "$1" = net ] && echo bridge || echo none )" --memory "$MEM" --memory-swap "$MEM" \
    --cpus "$BUILD_CPUS" --user "$(id -u):$(id -g)" -e HOME=/tmp -e RUSTUP_HOME=/rustup -e CARGO_HOME=/cargo \
    -e PATH=/usr/local/cargo/bin:/usr/bin:/bin -e CARGO_TARGET_DIR=/target \
    -e CARGO_BUILD_JOBS=1 -e CARGO_INCREMENTAL=0 -e CARGO_TERM_COLOR=never -e CARGO_PROFILE_DEV_DEBUG=0 \
    -e CARGO_PROFILE_TEST_DEBUG=0 -e RUST_BACKTRACE=0 -v "$SCR/rustup:/rustup" -v "$SCR/cargo:/cargo" \
    -v "$SCR/target:/target" \
    -v "$SCR/$2:/src" -w /src "$IMG" nice -n 15 "${@:3}"
}

echo "pr$PR build stage - $(date -u +%FT%TZ)"
echo "head $HEAD"
echo "card base $BASE (base builds: redgreen.sh)"
echo "bundle: build.sh=$(sha256sum "$0" | cut -c1-16)"
# shellcheck disable=SC1091
echo "host: $(. /etc/os-release && echo "$PRETTY_NAME"), $(nproc) cpus, $(awk '/MemTotal/ {printf "%.1f GiB", $2/1048576}' /proc/meminfo), docker $(docker version --format '{{.Server.Version}}' 2>/dev/null), image $IMG $(docker image inspect -f '{{.Id}}' "$IMG" | cut -c1-19)"
echo "build container: --memory $MEM --memory-swap $MEM --cpus $BUILD_CPUS, CARGO_BUILD_JOBS=1, debuginfo 0, --network none"

step "1. pin and workspace"
git -C "$REPO" fetch -q origin "$BASE" "$HEAD" 2>/dev/null || echo "fetch failed (using local objects)"
pins_present() { git -C "$REPO" cat-file -e "$HEAD^{commit}" && git -C "$REPO" cat-file -e "$BASE^{commit}"; }
pins_present; check $? "both card pins present in the clone"
[ "$(git -C "$REPO" merge-base "$HEAD" "$BASE")" = "$BASE" ]; check $? "merge-base(head, base) = base"
mkdir -p "$SCR/head" && git -C "$REPO" archive "$HEAD" | tar -x -C "$SCR/head"
# crates/node build.rs declares rerun-if-changed=../../.git/HEAD: give the archive a stable stub
mkdir -p "$SCR/head/.git/refs/heads" && echo "$HEAD" > "$SCR/head/.git/HEAD"
touch -d "@$(git -C "$REPO" log -1 --format=%ct "$HEAD")" "$SCR/head/.git/HEAD"
echo "head workspace: $(git -C "$REPO" log -1 --format='%H %cI %s' "$HEAD" | red)"
sed 's/^/  toolchain file | /' "$SCR/head/rust-toolchain.toml"

step "2. toolchain install + cargo fetch --locked (network, head workspace)"
# rustup can end with "rustup is not installed at '/cargo'" (rc 1) after the toolchain is in place; the offline
# version check below proves the install.
box net head bash -c 'rustup toolchain install; cargo fetch --locked' > "$OUT/fetch.raw" 2>&1; rc=$?
red < "$OUT/fetch.raw" > "$OUT/fetch.txt" && rm -f "$OUT/fetch.raw"
echo "fetch rc=$rc ($(wc -l < "$OUT/fetch.txt") lines)"
tail -3 "$OUT/fetch.txt" | sed 's/^/  /'
box none head bash -c 'rustc -Vv; cargo -V' 2>&1 | sed 's/^/  /'
box none head cargo fetch --locked --offline >/dev/null 2>&1; check $? "offline toolchain present and dependencies fetched (--locked --offline)"

step "3. container limits read back from inside a build container"
# shellcheck disable=SC2016 # expanded inside the container
box none head bash -c 'echo "memory.max=$(cat /sys/fs/cgroup/memory.max) memory.swap.max=$(cat /sys/fs/cgroup/memory.swap.max 2>/dev/null || echo n/a) cpu.max=$(cat /sys/fs/cgroup/cpu.max) nproc=$(nproc)"' 2>&1 | sed 's/^/  /' | tee "$OUT/limits.txt"
grep -q 'memory.max=4718592000 ' "$OUT/limits.txt"; check $? "memory.max = 4718592000 (4500m)"
grep -q 'memory.swap.max=0 ' "$OUT/limits.txt"; check $? "memory.swap.max = 0 (--memory-swap = --memory)"
grep -q 'cpu.max=300000 100000' "$OUT/limits.txt"; check $? "cpu.max = 300000 100000 (3 cpus)"

step "3b. format and lint checks at head (description: fmt exit 0, clippy -D warnings)"
box none head cargo fmt --all -- --check > "$OUT/fmt.raw" 2>&1; rc=$?
red < "$OUT/fmt.raw" > "$OUT/fmt.txt" && rm -f "$OUT/fmt.raw"
echo "cargo fmt --all -- --check: rc=$rc ($(wc -l < "$OUT/fmt.txt") output lines)"; head -20 "$OUT/fmt.txt" | sed 's/^/  /'
check "$rc" "head: cargo fmt --all -- --check passes"
t0=$(date +%s)
box none head cargo clippy --offline --locked -p postfiat-network -p postfiat-consensus-cobalt -p postfiat-node -p postfiat-storage --lib --tests -- -D warnings > "$OUT/clippy.raw" 2>&1; rc=$?
red < "$OUT/clippy.raw" > "$OUT/clippy.txt" && rm -f "$OUT/clippy.raw"
echo "cargo clippy (4 touched crates, --lib --tests): rc=$rc wall=$(( $(date +%s) - t0 ))s warnings=$(grep -c '^warning' "$OUT/clippy.txt") errors=$(grep -c '^error' "$OUT/clippy.txt")"
grep -E '^(warning|error)' "$OUT/clippy.txt" | head -10 | sed 's/^/  /'
tail -2 "$OUT/clippy.txt" | sed 's/^/  /'
check "$rc" "head: cargo clippy -p postfiat-network -p postfiat-consensus-cobalt -p postfiat-node -p postfiat-storage --lib --tests -- -D warnings exits 0"
for c in postfiat-network postfiat-consensus-cobalt postfiat-node postfiat-storage; do
  grep -qE "^ *(Checking|Compiling) $c v" "$OUT/clippy.txt"; check $? "clippy checked $c (fresh target dir)"
done

build() { # <pin> <name> <crate to see recompiled> <test executable stem> <cargo args...>
  local pin=$1 name=$2 crate=$3 stem=$4 t0 rc exe
  shift 4
  step "build $pin/$name: cargo test $* --locked --offline --no-run"
  t0=$(date +%s)
  box none "$pin" bash -c "cargo test $* --locked --offline --no-run \
    --message-format=json-render-diagnostics > /tmp/b.json 2> /tmp/b.err; rc=\$?; cat /tmp/b.err; \
    grep -o '\"executable\":\"[^\"]*/deps/$stem-[0-9a-f]*\"' /tmp/b.json | tail -1; exit \$rc" > "$OUT/build-$pin-$name.raw" 2>&1
  rc=$?
  red < "$OUT/build-$pin-$name.raw" > "$OUT/build-$pin-$name.txt" && rm -f "$OUT/build-$pin-$name.raw"
  echo "build $pin/$name: rc=$rc wall=$(( $(date +%s) - t0 ))s compiled=$(grep -cE '^ *(Compiling|Checking) ' "$OUT/build-$pin-$name.txt")"
  grep -E '^error(\[|:)|SIGKILL' "$OUT/build-$pin-$name.txt" | head -5 | sed 's/^/  /'
  check "$rc" "$pin/$name test binary built"
  grep -qE "^ *Compiling $crate " "$OUT/build-$pin-$name.txt"; check $? "$pin/$name build compiled $crate (not served stale)"
  exe=$(grep -o '"executable":"[^"]*"' "$OUT/build-$pin-$name.txt" | tail -1 | sed 's/.*:"//; s/"$//')
  if [ -n "$exe" ] && [ -f "$SCR$exe" ]; then
    cp "$SCR$exe" "$OUT/bin/$pin-$name"; check $? "$pin/$name test binary copied"
  else
    check 1 "$pin/$name test executable found ($exe)"
  fi
}
build head network-lib postfiat-network postfiat_network -p postfiat-network --lib
build head cobalt-lib postfiat-consensus-cobalt postfiat_consensus_cobalt -p postfiat-consensus-cobalt --lib
build head node-lib postfiat-node postfiat_node -p postfiat-node --lib
for t in cobalt_v2_blocks cobalt_v2_catchup cobalt_v2_six_process; do
  build head "node-${t#cobalt_v2_}" postfiat-node "$t" -p postfiat-node --test "$t"
done

step "4. test binaries list the expected tests"
lists() { # <binary> <filter>: number of tests the binary lists under <filter>
  docker run --rm --network none --user "$(id -u):$(id -g)" -v "$OUT/bin:/b:ro" "$IMG" "/b/$1" --list "$2" 2>/dev/null \
    | grep -c ': test$'
}
for b in head-network-lib:cobalt_v2:: head-cobalt-lib:v2:: head-node-lib:cobalt_v2_runtime:: head-node-blocks: \
  head-node-catchup: head-node-six_process:; do
  n=$(lists "${b%%:*}" "${b#*:}")
  echo "  ${b%%:*} lists $n tests under '${b#*:}'"
  [ "$n" -gt 0 ]; check $? "${b%%:*} is a test binary with tests under '${b#*:}'"
done

step "5. binary hashes"
(cd "$OUT/bin" && sha256sum ./*) | sed 's/^/  /'
echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
