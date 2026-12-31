#!/usr/bin/env bash
# Edge-case and mutant stage of the independent Linux review of postfiatorg/postfiatl1v2 PR #962. Runs after build.sh
# and reuses its scratch dir (toolchain, crate cache, shared target dir).
#   A. review-only edge cases (3): head + edge/trust_edge.rs appended to crates/consensus_cobalt/src/v2/sync_tests.rs
#      ("edge" workspace); the postfiat-consensus-cobalt lib tests are built once and every v2:: test is run, so the
#      baseline lists which tests pass at head+edge; each review_edge test result is printed.
#   B. eight safety-check mutants (mutate.py), each applied to the edge workspace as one exact single-occurrence
#      replacement, built, run over the whole v2:: suite (the PR's 289 tests plus the review_edge tests), then reverted
#      and the file compared byte for byte with the unmutated copy. A mutant is killed by every test that passed at the
#      baseline and fails under the mutant (name + untruncated panic message); it SURVIVES the PR suite if no PR test
#      fails, and the mutated file:line is printed.
# Usage: mutants.sh <postfiatl1v2 clone> <build.sh scratch dir> <out dir>
# Every container: --network none --memory 4500m --memory-swap 4500m, CARGO_BUILD_JOBS=1; builds --cpus 3, test runs
# --cpus 3. No live node, key, wallet or RPC is touched. Prints CHECK lines, ends with "RESULT fails=N".
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8
HOME=${HOME:-$(getent passwd "$(id -u)" | cut -d: -f6)}

HEAD=163138462d652d44fac59dfb20dd2d243d5b3563
IMG=rust:1.95.0-bookworm
MEM=4500m
EDGEF=crates/consensus_cobalt/src/v2/sync_tests.rs
FILTER=v2:: # the PR's own filter for the consensus-cobalt lib suite
NPR=289 # tests the PR's filter selects at head (PR description, build/tests logs)
PRFILES="crates/consensus_cobalt/src/v2/slots.rs crates/consensus_cobalt/src/v2/sync.rs crates/consensus_cobalt/src/v2/sync_tests.rs"
EDGE="review_edge_e1_tampered_signatures_rejected_after_already_verified_rebuild \
review_edge_e2_tampered_peer_signed_view_rejected_on_restore \
review_edge_e3_noop_prune_is_byte_identical_on_50_pruned_slots"
EDGEMOD=v2::slots_tests::sync_tests::review_edge_pr962

[ $# -eq 3 ] || { echo "usage: $0 <postfiatl1v2 clone> <build scratch> <out dir>" >&2; exit 2; }
for tool in git docker python3 sha256sum awk sed grep touch tar timeout cmp; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
HERE=$(cd "$(dirname "$0")" && pwd)
for f in mutate.py edge/trust_edge.rs; do
  [ -f "$HERE/$f" ] || { echo "missing bundle file: $f" >&2; exit 2; }
done
REPO=$(cd "$1" && pwd) && SCR=$(cd "$2" && pwd) || exit 2
for d in cargo rustup target; do [ -d "$SCR/$d" ] || { echo "not a build.sh scratch dir: $SCR" >&2; exit 2; }; done
mkdir -p "$3" && OUT=$(cd "$3" && pwd) || exit 2
[ -z "$(ls -A "$OUT")" ] || { echo "not empty: $OUT" >&2; exit 2; }
for ws in edge mut; do [ ! -e "$SCR/$ws" ] || { echo "workspace exists, remove it first: $SCR/$ws" >&2; exit 2; }; done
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
runbin() { # <workspace> <binary> <args...>: run a copied test binary in a capped container, with the source it was
  # built from read-only at /src (as in tests.sh)
  timeout 1800 docker run --rm --network none --memory "$MEM" --memory-swap "$MEM" --cpus 3 \
    --user "$(id -u):$(id -g)" -e RUST_BACKTRACE=0 -v "$OUT/bin:/b:ro" -v "$SCR/$1:/src:ro" -w /tmp "$IMG" \
    "/b/$2" "${@:3}"
}
build() { # <workspace> <tag>: build consensus-cobalt lib tests from <workspace>, copy the binary to bin/<tag>
  local ws=$1 tag=$2 t0 rc exe f kind=lib target=--lib
  # All workspaces share one target dir and git archive stamps files with the commit time: touch every PR file so
  # cargo rebuilds postfiat-consensus-cobalt from THIS workspace (checked in the build log below).
  for f in $PRFILES; do touch "$SCR/$ws/$f"; done
  t0=$(date +%s)
  box "$ws" bash -c "cargo test -p postfiat-consensus-cobalt $target --locked --offline --no-run \
    --message-format=json-render-diagnostics > /out/json/$tag.json 2> /tmp/b.err; rc=\$?; cat /tmp/b.err; exit \$rc" \
    > "$OUT/build-$tag.raw" 2>&1
  rc=$?
  red < "$OUT/build-$tag.raw" > "$OUT/build-$tag.txt" && rm -f "$OUT/build-$tag.raw"
  echo "  build $tag: rc=$rc wall=$(( $(date +%s) - t0 ))s compiled=$(grep -cE '^ *(Compiling|Checking) ' "$OUT/build-$tag.txt")"
  grep -A1 -E '^error(\[E[0-9]+\])?:' "$OUT/build-$tag.txt" | grep -vE '^--$' | head -12 | sed 's/^/    /'
  check "$rc" "build $tag exits 0"
  grep -qE '^ *Compiling postfiat-consensus-cobalt ' "$OUT/build-$tag.txt"
  check $? "build $tag compiled postfiat-consensus-cobalt from this workspace (not served stale)"
  exe=$(python3 -I -c 'import json,sys
for l in open(sys.argv[1]):
    try: m = json.loads(l)
    except ValueError: continue
    if m.get("reason") == "compiler-artifact" and m.get("executable") and m["target"]["kind"] == [sys.argv[2]]: print(m["executable"])' "$OUT/json/$tag.json" "$kind" | tail -1)
  [ -n "$exe" ] && cp "$SCR$exe" "$OUT/bin/$tag"; check $? "build $tag test binary copied"
}
suite() { # <workspace> <tag>: run all v2:: tests of bin/<tag>; writes run-<tag>.txt, passed-<tag>.txt, failed-<tag>.txt
  local ws=$1 tag=$2 t0 rc
  t0=$(date +%s)
  runbin "$ws" "$tag" "$FILTER" > "$OUT/run-$tag.raw" 2>&1; rc=$?
  red < "$OUT/run-$tag.raw" > "$OUT/run-$tag.txt" && rm -f "$OUT/run-$tag.raw"
  sed -nE 's/^test (.*) \.\.\. ok$/\1/p' "$OUT/run-$tag.txt" | sort > "$OUT/passed-$tag.txt"
  sed -nE 's/^test (.*) \.\.\. FAILED$/\1/p' "$OUT/run-$tag.txt" | sort > "$OUT/failed-$tag.txt"
  echo "  run $tag $FILTER: rc=$rc wall=$(( $(date +%s) - t0 ))s | $(grep '^test result:' "$OUT/run-$tag.txt" | tail -1)"
  # A failure counts only if the test also fails when run alone (some v2 tests use wall-clock time, so a loaded
  # parallel run could time out). Each failed test is re-run alone (--exact,
  # --test-threads 1); one that passes alone is printed as LOAD-ONLY and moved to the passed list; one that fails alone
  # on a wall-clock assertion is printed as TIMING-ONLY and dropped from the failed list (it can never be a killer).
  local t o
  while read -r t; do
    [ -n "$t" ] || continue
    o=$(runbin "$ws" "$tag" --exact "$t" --test-threads 1 2>&1)
    if grep -q '^test result: ok. 1 passed' <<<"$o"; then
      echo "  LOAD-ONLY $tag $t failed in the parallel run, passed alone: $(reason "$tag" "$t")"
      echo "$t" >> "$OUT/passed-$tag.txt"; sed -i "\\#^$t\$#d" "$OUT/failed-$tag.txt"
    elif reason "$tag" "$t" | grep -Eq '[0-9.]+(ns|µs|ms|s)$'; then
      # A wall-clock assertion (e.g. cob_20's < 1 s budget) fails on timing, not on the mutated logic: never a kill.
      echo "  TIMING-ONLY $tag $t fails alone too on a wall-clock assertion, excluded from kills: $(reason "$tag" "$t")"
      echo "$t" >> "$OUT/timing-$tag.txt"; sed -i "\\#^$t\$#d" "$OUT/failed-$tag.txt"
    else
      echo "  $tag $t fails alone too"
    fi
  done < <(cat "$OUT/failed-$tag.txt")
  sort -o "$OUT/passed-$tag.txt" "$OUT/passed-$tag.txt"
}
reason() { # <tag> <test>: the panic location and message libtest printed for <test> (all lines, untruncated)
  awk -v t="---- $2 stdout ----" '$0 == t {on = 1; next} on && /^(---- |failures:$)/ {exit} on && NF {print}' \
    "$OUT/run-$1.txt" | tr '\n' ' ' | sed 's/  */ /g; s/ $//'
}

echo "pr962 edge and mutant stage - $(date -u +%FT%TZ)"
echo "head $HEAD"
echo "bundle: mutants.sh=$(sha256sum "$0" | cut -c1-16) mutate.py=$(sha256sum "$HERE/mutate.py" | cut -c1-16) trust_edge.rs=$(sha256sum "$HERE/edge/trust_edge.rs" | cut -c1-16)"
echo "containers: --network none --memory $MEM --memory-swap $MEM --cpus 3, CARGO_BUILD_JOBS=1"

workspace() { # <name>: fresh git-archive workspace of the head pin
  mkdir -p "$SCR/$1" && git -C "$REPO" archive "$HEAD" | tar -x -C "$SCR/$1"
  mkdir -p "$SCR/$1/.git/refs/heads" && echo "$HEAD" > "$SCR/$1/.git/HEAD"
  touch -d "@$(git -C "$REPO" log -1 --format=%ct "$HEAD")" "$SCR/$1/.git/HEAD"
}

step "A. review-only edge cases (head + edge/trust_edge.rs; not part of the PR)"
workspace edge
cat "$HERE/edge/trust_edge.rs" >> "$SCR/edge/$EDGEF"; check $? "edge module appended to $EDGEF"
build edge edge
suite edge edge
npr=$(grep -vc "::review_edge_pr962::" "$OUT/passed-edge.txt")
touch "$OUT/timing-edge.txt"; ntm=$(grep -c . "$OUT/timing-edge.txt")
echo "  PR tests passing at head+edge: $npr; TIMING-ONLY (wall-clock, fail alone at base too): $ntm;\
 PR tests failing: $(grep -vc "::review_edge_pr962::" "$OUT/failed-edge.txt")"
# cob_20 (value_tests.rs:264, not a PR file) asserts < 1 s wall time and fails alone at base and head in a debug
# build on this box (tests.sh), so it is counted apart; every other PR test must pass.
[ $((npr + ntm)) -eq "$NPR" ] && [ "$ntm" -le 1 ]
check $? "all $NPR PR $FILTER tests pass at head with the edge module appended (TIMING-ONLY counted apart, <= 1)"
for e in $EDGE; do
  if grep -qx "$EDGEMOD::$e" "$OUT/passed-edge.txt"; then
    echo "  edge $e: PASS"
  elif grep -qx "$EDGEMOD::$e" "$OUT/failed-edge.txt"; then
    echo "  edge $e: FAIL $(reason edge "$EDGEMOD::$e")"
    echo "  EDGE-FINDING $e (recorded as a finding, not a harness failure)"
  else
    check 1 "edge $e ran"
  fi
done

step "B. eight safety-check mutants (edge workspace; apply, build, run $FILTER, revert, compare)"
cp -a "$SCR/edge" "$SCR/mut"
while IFS='|' read -r id file why; do
  [ -n "$id" ] || continue
  echo
  echo "### $id: $why"
  cp -p "$SCR/mut/$file" "$OUT/orig.rs"
  line=$(python3 -I "$HERE/mutate.py" apply "$id" "$SCR/mut/$file"); rc=$?
  check "$rc" "$id applied to $file:$line (exactly one occurrence replaced)"
  [ "$rc" -eq 0 ] || continue
  diff -u "$OUT/orig.rs" "$SCR/mut/$file" | sed -n '3,$p' | grep -E '^[-+]' | sed 's/^/  diff | /'
  build mut "$id"
  if [ -x "$OUT/bin/$id" ]; then
    suite mut "$id"
    killers=$(comm -12 "$OUT/passed-edge.txt" "$OUT/failed-$id.txt")
    prk=$(grep -v "::review_edge_pr962::" <<<"$killers" | grep -c .)
    edk=$(grep "::review_edge_pr962::" <<<"$killers" | grep -c .)
    echo "  $id: killed by $prk PR test(s) and $edk review-only edge test(s)"
    while read -r t; do
      [ -n "$t" ] && echo "    killer $t :: $(reason "$id" "$t")"
    done <<<"$killers"
    if [ "$prk" -eq 0 ]; then echo "  SURVIVES-PR-SUITE $id at $file:$line"; fi
    if [ "$prk" -eq 0 ] && [ "$edk" -eq 0 ]; then echo "  SURVIVES-ALL $id at $file:$line"; fi
    rm -f "$OUT/bin/$id"
  fi
  python3 -I "$HERE/mutate.py" revert "$id" "$SCR/mut/$file" >/dev/null; check $? "$id reverted"
  cmp -s "$OUT/orig.rs" "$SCR/mut/$file"; check $? "$id: $file byte-identical to the unmutated copy after revert"
done < <(python3 -I "$HERE/mutate.py" list)
rm -f "$OUT/orig.rs"

step "C. workspace and binaries"
diff -rq "$SCR/edge" "$SCR/mut" >/dev/null; check $? "mutant workspace identical to the edge workspace after all reverts"
(cd "$OUT/bin" && sha256sum ./*) | sed 's/^/  /'

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
