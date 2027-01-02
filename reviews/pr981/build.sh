#!/usr/bin/env bash
# Build stage of the independent Linux review of postfiatorg/postfiatl1v2 PR #981 (secondfmaster, "cobalt: remember
# per-connection stored CHECK digests for 60s on Start 0/1"): runs `cargo fmt --all -- --check` and
# `cargo clippy -p postfiat-consensus-cobalt -p postfiat-network -p postfiat-node --tests` at the base and at the head
# pin (head must have 0 warnings and no warning the base lacks), then builds, at the base, at the previous head
# d057d30c (red/green target) and at the head pin, the lib test binaries of the three touched crates
# (--locked --offline, CARGO_BUILD_JOBS=1) in a memory- and CPU-capped throwaway container, and records toolchain
# versions, the container's own cgroup memory.max / memory.swap.max / cpu.max readback, per-build exit codes and wall
# times, test counts and the SHA256 of each test binary. Builds run one after another (sequential, no parallel load).
# Usage: build.sh <postfiatl1v2 clone> <scratch dir> <out dir>
#   <postfiatl1v2 clone>  any full clone of the public repo (pins are fetched by SHA)
#   <scratch dir>         new or empty dir (git-archive workspaces, cargo/rustup homes, target dir); >= 15 GiB free
#   <out dir>             new or empty dir; receives build transcripts and bin/ (copied test binaries)
# Head/base = the task card pins (cfa61446 on base 58758e58); prev = head^1 (d057d30c).
# Network: git fetch of the public repo, plus one throwaway container of the local image rust:1.95.0-bookworm (never
# pulled here) that installs the pinned toolchain from rust-toolchain.toml into a scratch RUSTUP_HOME and runs
# `cargo fetch --locked`. Every build runs with --network none. No live node, key, wallet or RPC is touched.
# Host limitation (disclosed): 4 cores / 7.6 GiB; builds use 3 CPUs.
# All workspaces are mounted at the same path and share one target dir; git archive stamps files with the commit
# time, so all PR files are touched before each build and each build log must show the crate recompiled.
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8
HOME=${HOME:-$(getent passwd "$(id -u)" | cut -d: -f6)}

PR=981
HEAD=cfa614461cc52e88dc629153dbcf90540b8a726f # PR head reviewed (card pin)
BASE=58758e58dbb74ca681310c08c2e1e2f871c3b04c # card base
PREV=d057d30ce41fc75fc96044f87fd1cf0cf2c01948 # previous PR head = HEAD^1 (red/green target)
IMG=rust:1.95.0-bookworm
MEM=4500m
BUILD_CPUS=3
PRFILES="crates/consensus_cobalt/src/v2/slots.rs crates/consensus_cobalt/src/v2/sync.rs crates/consensus_cobalt/src/v2/sync_tests.rs crates/network/src/cobalt_v2.rs crates/node/src/cobalt_v2_runtime.rs"
CRATES="postfiat-consensus-cobalt postfiat-network postfiat-node"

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
echo "base $BASE"
echo "bundle: build.sh=$(sha256sum "$0" | cut -c1-16)"
# shellcheck disable=SC1091
echo "host: $(. /etc/os-release && echo "$PRETTY_NAME"), $(nproc) cpus, $(awk '/MemTotal/ {printf "%.1f GiB", $2/1048576}' /proc/meminfo), docker $(docker version --format '{{.Server.Version}}' 2>/dev/null), image $IMG $(docker image inspect -f '{{.Id}}' "$IMG" | cut -c1-19)"
echo "build container: --memory $MEM --memory-swap $MEM --cpus $BUILD_CPUS, CARGO_BUILD_JOBS=1, debuginfo 0, --network none"

step "1. pins and workspaces"
git -C "$REPO" fetch -q https://github.com/postfiatorg/postfiatl1v2.git "$BASE" "$HEAD" 2>/dev/null || echo "fetch failed (using local objects)"
git -C "$REPO" cat-file -e "$HEAD^{commit}" && git -C "$REPO" cat-file -e "$BASE^{commit}"
check $? "both pins present in the clone"
[ "$(git -C "$REPO" merge-base "$HEAD" "$BASE")" = "$BASE" ]; check $? "merge-base(head, base) = base"
[ "$(git -C "$REPO" rev-parse "$HEAD^1")" = "$PREV" ] && [ "$(git -C "$REPO" rev-parse "$PREV^1")" = "$BASE" ]
check $? "base -> prev d057d30c -> head (two commits, first-parent chain)"
DIFF=$(git -C "$REPO" diff --name-only "$BASE" "$HEAD" | tr '\n' ' ' | sed 's/ $//')
echo "changed files: $DIFF"
[ "$DIFF" = "$PRFILES" ]; check $? "base..head changes exactly the 5 PR files"
git -C "$REPO" diff --stat "$BASE" "$HEAD" | sed 's/^/  /'
for pin in base prev head; do
  case $pin in base) sha=$BASE ;; prev) sha=$PREV ;; head) sha=$HEAD ;; esac
  mkdir -p "$SCR/$pin" && git -C "$REPO" archive "$sha" | tar -x -C "$SCR/$pin"
  # crates/node build.rs declares rerun-if-changed=../../.git/HEAD: give the archive a stable stub
  mkdir -p "$SCR/$pin/.git/refs/heads" && echo "$sha" > "$SCR/$pin/.git/HEAD"
  touch -d "@$(git -C "$REPO" log -1 --format=%ct "$sha")" "$SCR/$pin/.git/HEAD"
  echo "$pin workspace: $(git -C "$REPO" log -1 --format='%H %cI %s' "$sha" | red)"
done
cmp -s "$SCR/base/Cargo.lock" "$SCR/head/Cargo.lock" && cmp -s "$SCR/prev/Cargo.lock" "$SCR/head/Cargo.lock"
check $? "Cargo.lock identical at base, prev and head"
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

step "3b. format and lint checks at base and head (zero new clippy warnings)"
for pin in base head; do
  box none $pin cargo fmt --all -- --check > "$OUT/fmt-$pin.raw" 2>&1; rc=$?
  red < "$OUT/fmt-$pin.raw" > "$OUT/fmt-$pin.txt" && rm -f "$OUT/fmt-$pin.raw"
  echo "$pin: cargo fmt --all -- --check: rc=$rc ($(wc -l < "$OUT/fmt-$pin.txt") output lines)"; head -20 "$OUT/fmt-$pin.txt" | sed 's/^/  /'
  check "$rc" "$pin: cargo fmt --all -- --check passes"
done
pargs=(); for c in $CRATES; do pargs+=(-p "$c"); done
for pin in base head; do
  for f in $PRFILES; do [ -f "$SCR/$pin/$f" ] && touch "$SCR/$pin/$f"; done
  t0=$(date +%s)
  box none $pin cargo clippy --offline --locked "${pargs[@]}" --tests > "$OUT/clippy-$pin.raw" 2>&1; rc=$?
  red < "$OUT/clippy-$pin.raw" > "$OUT/clippy-$pin.txt" && rm -f "$OUT/clippy-$pin.raw"
  # one "warning: <msg>" + " --> file:line" pair per diagnostic; the "generated N warnings" summary lines are excluded
  grep -A1 -E '^warning: ' "$OUT/clippy-$pin.txt" | grep -vE '^warning: .* generated [0-9]+ warnings?' \
    | grep -E '^warning: |^ +--> ' | paste - - 2>/dev/null | sed -E 's/:[0-9]+:[0-9]+$//' | sort -u > "$OUT/clippy-$pin.diag"
  echo "$pin: cargo clippy ${pargs[*]} --tests: rc=$rc wall=$(( $(date +%s) - t0 ))s diagnostics=$(grep -c . "$OUT/clippy-$pin.diag") errors=$(grep -c '^error' "$OUT/clippy-$pin.txt")"
  sed 's/^/  /' "$OUT/clippy-$pin.diag" | head -20
  tail -2 "$OUT/clippy-$pin.txt" | sed 's/^/  /'
  check "$rc" "$pin: cargo clippy --tests exits 0"
  for c in $CRATES; do
    grep -qE "^ *(Checking|Compiling) $c v" "$OUT/clippy-$pin.txt"; check $? "$pin clippy checked $c (touched PR files force a re-check)"
  done
done
[ ! -s "$OUT/clippy-head.diag" ]; check $? "head: 0 clippy warnings in the three crates"
NEW=$(comm -13 "$OUT/clippy-base.diag" "$OUT/clippy-head.diag")
[ -z "$NEW" ]; check $? "head: no clippy warning that the base lacks (new: ${NEW:-none})"

build() { # <pin> <name> <crate to see recompiled> <test executable stem> <cargo args...>
  local pin=$1 name=$2 crate=$3 stem=$4 t0 rc exe f
  shift 4
  step "build $pin/$name: cargo test $* --locked --offline --no-run"
  for f in $PRFILES; do [ -f "$SCR/$pin/$f" ] && touch "$SCR/$pin/$f"; done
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
for pin in head prev base; do
  build $pin cobalt-lib postfiat-consensus-cobalt postfiat_consensus_cobalt -p postfiat-consensus-cobalt --lib
  build $pin network-lib postfiat-network postfiat_network -p postfiat-network --lib
  build $pin node-lib postfiat-node postfiat_node -p postfiat-node --lib
done

step "4. test binaries list the expected tests"
lists() { # <binary> <filter>: number of tests (incl. ignored) the binary lists under <filter>
  docker run --rm --network none --user "$(id -u):$(id -g)" -v "$OUT/bin:/b:ro" "$IMG" "/b/$1" --list "$2" 2>/dev/null \
    | grep -c ': test$'
}
for b in base prev head; do
  for t in cobalt-lib network-lib node-lib; do echo "  $b-$t lists $(lists "$b-$t" '') tests in total"; done
done
# expected counts: grep of the new test names at each pin (PR body: 1 consensus test, 6 runtime tests at d057d30c;
# cfa61446 adds 5 runtime tests)
cnt() { n=$(lists "$1" "$2"); echo "  $1 lists $n tests under '$2'"; [ "$n" -eq "$3" ]; check $? "$1: $3 tests under '$2'"; }
cnt head-cobalt-lib answer_get_messages_omits_remembered_checks 1
cnt prev-cobalt-lib answer_get_messages_omits_remembered_checks 1
cnt base-cobalt-lib answer_get_messages_omits_remembered_checks 0
cnt head-node-lib cobalt_v2_runtime::tests::check_memory_ 11
cnt prev-node-lib cobalt_v2_runtime::tests::check_memory_ 6
cnt base-node-lib cobalt_v2_runtime::tests::check_memory_ 0

step "5. binary hashes"
(cd "$OUT/bin" && sha256sum ./*) | sed 's/^/  /'
for t in cobalt-lib network-lib node-lib; do
  cmp -s "$OUT/bin/base-$t" "$OUT/bin/head-$t"; [ $? -eq 1 ]; check $? "base and head $t binaries differ"
done
cmp -s "$OUT/bin/prev-cobalt-lib" "$OUT/bin/head-cobalt-lib"; [ $? -eq 1 ]; check $? "prev and head cobalt-lib binaries differ (slots.rs changed)"
cmp -s "$OUT/bin/prev-node-lib" "$OUT/bin/head-node-lib"; [ $? -eq 1 ]; check $? "prev and head node-lib binaries differ"

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
