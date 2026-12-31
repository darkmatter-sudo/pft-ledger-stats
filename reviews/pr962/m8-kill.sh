#!/usr/bin/env bash
# Survivor stage of the independent Linux review of postfiatorg/postfiatl1v2 PR #962. Runs after mutants.sh, whose
# mutant M8 (prune_finalized_outcome Unchanged fast path without `!has_prunable_checks`) survived the PR suite and the
# review-only edge tests E1-E3. Builds two workspaces of the head pin with edge/trust_edge.rs + edge/e4_m8.rs
# appended to crates/consensus_cobalt/src/v2/sync_tests.rs: "e4" (unmutated) and "e4m8" (M8 applied with mutate.py),
# runs the review-only edge tests (E1-E4) in each, and requires E4 to pass at head and to fail under M8 on its own
# assertion (not in setup). Reuses build.sh's scratch dir (toolchain, crate cache, shared target dir).
# Usage: m8-kill.sh <postfiatl1v2 clone> <build.sh scratch dir> <out dir>
# Every container: --network none --memory 4500m --memory-swap 4500m --cpus 3, CARGO_BUILD_JOBS=1. No live node, key,
# wallet or RPC is touched. Prints CHECK lines, ends with "RESULT fails=N".
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8
HOME=${HOME:-$(getent passwd "$(id -u)" | cut -d: -f6)}

HEAD=163138462d652d44fac59dfb20dd2d243d5b3563
IMG=rust:1.95.0-bookworm
MEM=4500m
EDGEF=crates/consensus_cobalt/src/v2/sync_tests.rs
PRFILES="crates/consensus_cobalt/src/v2/slots.rs crates/consensus_cobalt/src/v2/sync.rs crates/consensus_cobalt/src/v2/sync_tests.rs"
E4=v2::slots_tests::sync_tests::review_edge_pr962_e4::review_edge_e4_restored_expired_check_is_compacted_not_unchanged
# The assertion E4 must fail on under M8 (its Compacted-vs-Unchanged check), not a setup assertion.
WANT='must be compacted, not skipped as Unchanged'

[ $# -eq 3 ] || { echo "usage: $0 <postfiatl1v2 clone> <build scratch> <out dir>" >&2; exit 2; }
for tool in git docker python3 sha256sum sed grep touch tar timeout; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
HERE=$(cd "$(dirname "$0")" && pwd)
for f in mutate.py edge/trust_edge.rs edge/e4_m8.rs; do
  [ -f "$HERE/$f" ] || { echo "missing bundle file: $f" >&2; exit 2; }
done
REPO=$(cd "$1" && pwd) && SCR=$(cd "$2" && pwd) || exit 2
for d in cargo rustup target; do [ -d "$SCR/$d" ] || { echo "not a build.sh scratch dir: $SCR" >&2; exit 2; }; done
mkdir -p "$3" && OUT=$(cd "$3" && pwd) || exit 2
[ -z "$(ls -A "$OUT")" ] || { echo "not empty: $OUT" >&2; exit 2; }
for ws in e4 e4m8; do [ ! -e "$SCR/$ws" ] || { echo "workspace exists, remove it first: $SCR/$ws" >&2; exit 2; }; done
mkdir -p "$OUT/bin" "$OUT/json" || exit 2

fails=0
check() { if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi; }
step() { echo; echo "## $*"; }
red() { sed -E "s#$SCR#<scratch>#g; s#$OUT#<out>#g; s#$REPO#<l1v2>#g; s#(^|[ \"'=(:])$HOME/#\1<home>/#g"; }
box() { # <workspace> <cmd...>
  docker run --rm --network none --memory "$MEM" --memory-swap "$MEM" --cpus 3 --user "$(id -u):$(id -g)" \
    -e HOME=/tmp -e RUSTUP_HOME=/rustup -e CARGO_HOME=/cargo -e PATH=/usr/local/cargo/bin:/usr/bin:/bin \
    -e CARGO_TARGET_DIR=/target -e CARGO_BUILD_JOBS=1 -e CARGO_INCREMENTAL=0 -e CARGO_TERM_COLOR=never \
    -e CARGO_PROFILE_DEV_DEBUG=0 -e CARGO_PROFILE_TEST_DEBUG=0 -e RUST_BACKTRACE=0 \
    -v "$SCR/rustup:/rustup" -v "$SCR/cargo:/cargo" -v "$SCR/target:/target" -v "$OUT:/out" \
    -v "$SCR/$1:/src" -w /src "$IMG" nice -n 15 "${@:2}"
}
runbin() { # <workspace> <binary> <args...>
  timeout 1800 docker run --rm --network none --memory "$MEM" --memory-swap "$MEM" --cpus 3 \
    --user "$(id -u):$(id -g)" -e RUST_BACKTRACE=0 -v "$OUT/bin:/b:ro" -v "$SCR/$1:/src:ro" -w /tmp "$IMG" \
    "/b/$2" "${@:3}"
}
workspace() { # <name>: fresh git-archive workspace of the head pin with both edge files appended
  mkdir -p "$SCR/$1" && git -C "$REPO" archive "$HEAD" | tar -x -C "$SCR/$1" || return 1
  mkdir -p "$SCR/$1/.git/refs/heads" && echo "$HEAD" > "$SCR/$1/.git/HEAD"
  touch -d "@$(git -C "$REPO" log -1 --format=%ct "$HEAD")" "$SCR/$1/.git/HEAD"
  cat "$HERE/edge/trust_edge.rs" "$HERE/edge/e4_m8.rs" >> "$SCR/$1/$EDGEF"
}
build() { # <workspace>: build consensus-cobalt lib tests, copy the binary to bin/<workspace>
  local ws=$1 t0 rc exe f
  for f in $PRFILES; do touch "$SCR/$ws/$f"; done
  t0=$(date +%s)
  box "$ws" bash -c "cargo test -p postfiat-consensus-cobalt --lib --locked --offline --no-run \
    --message-format=json-render-diagnostics > /out/json/$ws.json 2> /tmp/b.err; rc=\$?; cat /tmp/b.err; exit \$rc" \
    > "$OUT/build-$ws.raw" 2>&1
  rc=$?
  red < "$OUT/build-$ws.raw" > "$OUT/build-$ws.txt" && rm -f "$OUT/build-$ws.raw"
  echo "  build $ws: rc=$rc wall=$(( $(date +%s) - t0 ))s compiled=$(grep -cE '^ *(Compiling|Checking) ' "$OUT/build-$ws.txt")"
  grep -A3 -E '^(error|warning)(\[E[0-9]+\])?:' "$OUT/build-$ws.txt" | grep -vE '^--$' | head -24 | sed 's/^/    /'
  check "$rc" "build $ws exits 0"
  grep -qE '^ *Compiling postfiat-consensus-cobalt ' "$OUT/build-$ws.txt"
  check $? "build $ws compiled postfiat-consensus-cobalt from this workspace (not served stale)"
  exe=$(python3 -I -c 'import json,sys
for l in open(sys.argv[1]):
    try: m = json.loads(l)
    except ValueError: continue
    if m.get("reason") == "compiler-artifact" and m.get("executable") and m["target"]["kind"] == ["lib"]: print(m["executable"])' "$OUT/json/$ws.json" | tail -1)
  [ -n "$exe" ] && cp "$SCR$exe" "$OUT/bin/$ws"; check $? "build $ws test binary copied"
}
edge_run() { # <workspace>: run every review_edge test (E1-E4) of bin/<workspace>, untruncated failure output
  local ws=$1 rc
  runbin "$ws" "$ws" review_edge --test-threads 1 > "$OUT/run-$ws.raw" 2>&1; rc=$?
  red < "$OUT/run-$ws.raw" > "$OUT/run-$ws.txt" && rm -f "$OUT/run-$ws.raw"
  echo "  run $ws review_edge: rc=$rc | $(grep '^test result:' "$OUT/run-$ws.txt" | tail -1)"
  grep -E '^test .* \.\.\. (ok|FAILED)$' "$OUT/run-$ws.txt" | sed 's/^/    /'
}
reason() { # <workspace> <test>
  awk -v t="---- $2 stdout ----" '$0 == t {on = 1; next} on && /^(---- |failures:$)/ {exit} on && NF {print}' \
    "$OUT/run-$1.txt" | tr '\n' ' ' | sed 's/  */ /g; s/ *$//'
}

echo "pr962 M8 survivor stage - $(date -u +%FT%TZ)"
echo "head $HEAD"
echo "bundle: m8-kill.sh=$(sha256sum "$0" | cut -c1-16) mutate.py=$(sha256sum "$HERE/mutate.py" | cut -c1-16)\
 trust_edge.rs=$(sha256sum "$HERE/edge/trust_edge.rs" | cut -c1-16) e4_m8.rs=$(sha256sum "$HERE/edge/e4_m8.rs" | cut -c1-16)"
echo "containers: --network none --memory $MEM --memory-swap $MEM --cpus 3, CARGO_BUILD_JOBS=1"

step "A. head + edge tests E1-E4 (unmutated)"
workspace e4; check $? "workspace e4: head + trust_edge.rs + e4_m8.rs appended to $EDGEF"
build e4
edge_run e4
n=$(grep -cE '^test .*::review_edge_e[1-4]_.* \.\.\. ok$' "$OUT/run-e4.txt")
[ "$n" -eq 4 ]; check $? "E1-E4 all pass at head (passed $n of 4)"

step "B. head + M8 + edge tests E1-E4"
cp -a "$SCR/e4" "$SCR/e4m8"
file=$(python3 -I "$HERE/mutate.py" list | awk -F'|' '$1 == "M8" {print $2}')
cp -p "$SCR/e4m8/$file" "$OUT/orig.rs"
line=$(python3 -I "$HERE/mutate.py" apply M8 "$SCR/e4m8/$file"); rc=$?
check "$rc" "M8 applied to $file:$line (exactly one occurrence replaced)"
diff -u "$OUT/orig.rs" "$SCR/e4m8/$file" | sed -n '3,$p' | grep -E '^[-+]' | sed 's/^/  diff | /'
build e4m8
edge_run e4m8
grep -qx "test $E4 ... FAILED" "$OUT/run-e4m8.txt"; check $? "E4 fails under M8"
why=$(reason e4m8 "$E4"); echo "  E4 under M8 :: $why"
grep -qF "$WANT" <<<"$why"; check $? "E4 fails under M8 on its Compacted assertion ('$WANT'), not in setup"
for e in e1 e2 e3; do
  grep -qE "^test .*::review_edge_${e}_.* \.\.\. ok$" "$OUT/run-e4m8.txt"
  check $? "review_edge_$e still passes under M8 (M8 is specific to the CHECK guard)"
done
python3 -I "$HERE/mutate.py" revert M8 "$SCR/e4m8/$file" >/dev/null; check $? "M8 reverted"
cmp -s "$OUT/orig.rs" "$SCR/e4m8/$file"; check $? "M8: $file byte-identical to the unmutated copy after revert"
rm -f "$OUT/orig.rs"

step "C. binaries"
(cd "$OUT/bin" && sha256sum ./*) | sed 's/^/  /'

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
