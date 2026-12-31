#!/usr/bin/env bash
# Edge-case and mutant stage of the independent Linux review of postfiatorg/postfiatl1v2 PR #964 (card step 4:
# boundary, K-removal-to-1 and restart checks for the K-scaled allowance and score rescaling). Runs after build.sh and
# reuses its scratch dir (toolchain, crate cache, shared target dir).
#   A. review-only edge cases (3): head + edge/k_edge.rs appended to crates/network/src/cobalt_v2/tests.rs ("edge"
#      workspace); the postfiat-network lib tests are built once and every cobalt_v2:: test is run, so the baseline
#      lists which tests pass at head+edge; each review_edge test result is printed. The until() wall-clock deadline
#      in that file is raised from 5 s to 60 s in this review-only workspace (exactly one line, diff printed; same
#      patch as timing.sh B), so a debug build on a capped CPU cannot turn the 5 s deadline into a false kill or a
#      false baseline failure; a mutant that stops the transport from progressing still fails after 60 s.
#   B. seven K-scaled allowance mutants (mutate.py), each applied to the edge workspace as one exact single-occurrence
#      replacement, built, run over the whole cobalt_v2:: suite (the PR's 57 tests plus the review_edge tests), then
#      reverted and the file compared byte for byte with the unmutated copy. A mutant is killed by every test that
#      passed at the baseline and fails under the mutant (name + untruncated panic message); it SURVIVES the PR suite
#      if no PR test fails, and the mutated file:line is printed.
#   C. controls: every review_edge test must be killed by at least one mutant (proves each edge check can fail).
# Usage: mutants.sh <postfiatl1v2 clone> <build.sh scratch dir> <out dir>
# Every container: --network none --memory 4500m --memory-swap 4500m, CARGO_BUILD_JOBS=1, --cpus 3. No live node,
# key, wallet or RPC is touched. Prints CHECK lines, ends with "RESULT fails=N".
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8
HOME=${HOME:-$(getent passwd "$(id -u)" | cut -d: -f6)}

HEAD=1e5eec933113491f38e8627f893045993298547b # card head (merged unchanged as 5c500a6a, see pins.sh)
IMG=rust:1.95.0-bookworm
MEM=4500m
EDGEF=crates/network/src/cobalt_v2/tests.rs
FILTER=cobalt_v2:: # the PR's own filter for the postfiat-network lib suite
NPR=57             # tests the filter selects at head (tests.sh: PR claim 54 at 169512b2 + 4 added - 1 renamed)
# every file the PR touches (all crates): the shared target dir must never serve another workspace's dependency crate
# (dev01: only the network files were touched, so postfiat-consensus-cobalt came from the base build -> E0560)
PRFILES="crates/consensus_cobalt/src/v2/blocks.rs crates/consensus_cobalt/src/v2/blocks_tests.rs
crates/consensus_cobalt/src/v2/coin_tests.rs crates/consensus_cobalt/src/v2/handover_tests.rs
crates/consensus_cobalt/src/v2/slots.rs crates/consensus_cobalt/src/v2/slots_tests.rs
crates/consensus_cobalt/src/v2/start_state.rs crates/consensus_cobalt/src/v2/sync.rs crates/network/src/cobalt_v2.rs
crates/network/src/cobalt_v2/tests.rs crates/node/src/cobalt_v2_blocks.rs crates/node/src/cobalt_v2_runtime.rs
crates/node/tests/cobalt_v2_blocks.rs crates/node/tests/cobalt_v2_catchup.rs crates/node/tests/cobalt_v2_six_process.rs
crates/storage/src/cobalt_v2_store.rs"
EDGE="review_edge_e1_exact_budget_boundary_survives_downward_rescale
review_edge_e2_k_removal_to_one_rescales_and_clamps
review_edge_e3_restart_setter_order_parity"
EDGEMOD=cobalt_v2::tests::review_edge_pr964
OLD='let end = Instant::now() + Duration::from_secs(5);'
NEW='let end = Instant::now() + Duration::from_secs(60); // review-only: deadline 5 s -> 60 s'

[ $# -eq 3 ] || { echo "usage: $0 <postfiatl1v2 clone> <build scratch> <out dir>" >&2; exit 2; }
for tool in git docker python3 sha256sum awk sed grep touch tar timeout cmp comm; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
HERE=$(cd "$(dirname "$0")" && pwd)
for f in mutate.py edge/k_edge.rs; do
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
runbin() { # <workspace> <binary> <args...>: run a copied test binary in a capped container, its source read-only at /src
  timeout 1800 docker run --rm --network none --memory "$MEM" --memory-swap "$MEM" --cpus 3 \
    --user "$(id -u):$(id -g)" -e RUST_BACKTRACE=0 -v "$OUT/bin:/b:ro" -v "$SCR/$1:/src:ro" -w /tmp "$IMG" \
    "/b/$2" "${@:3}"
}
build() { # <workspace> <tag>: build postfiat-network lib tests from <workspace>, copy the binary to bin/<tag>
  local ws=$1 tag=$2 t0 rc exe f
  # All workspaces share one target dir and git archive stamps files with the commit time: touch every PR file of
  # this crate so cargo rebuilds postfiat-network from THIS workspace (checked in the build log below).
  for f in $PRFILES; do touch "$SCR/$ws/$f"; done
  t0=$(date +%s)
  box "$ws" bash -c "cargo test -p postfiat-network --lib --locked --offline --no-run \
    --message-format=json-render-diagnostics > /out/json/$tag.json 2> /tmp/b.err; rc=\$?; cat /tmp/b.err; exit \$rc" \
    > "$OUT/build-$tag.raw" 2>&1
  rc=$?
  red < "$OUT/build-$tag.raw" > "$OUT/build-$tag.txt" && rm -f "$OUT/build-$tag.raw"
  echo "  build $tag: rc=$rc wall=$(( $(date +%s) - t0 ))s compiled=$(grep -cE '^ *(Compiling|Checking) ' "$OUT/build-$tag.txt")"
  grep -A1 -E '^error(\[E[0-9]+\])?:' "$OUT/build-$tag.txt" | grep -vE '^--$' | head -12 | sed 's/^/    /'
  check "$rc" "build $tag exits 0"
  for f in postfiat-consensus-cobalt postfiat-network; do
    grep -qE "^ *Compiling $f " "$OUT/build-$tag.txt"
    check $? "build $tag compiled $f from this workspace (not served stale)"
  done
  exe=$(python3 -I -c 'import json,sys
for l in open(sys.argv[1]):
    try: m = json.loads(l)
    except ValueError: continue
    if m.get("reason") == "compiler-artifact" and m.get("executable") and m["target"]["kind"] == ["lib"]: print(m["executable"])' "$OUT/json/$tag.json" | tail -1)
  [ -n "$exe" ] && cp "$SCR$exe" "$OUT/bin/$tag"; check $? "build $tag test binary copied"
}
reason() { # <tag> <test>: the panic location and message libtest printed for <test> (all lines, untruncated)
  awk -v t="---- $2 stdout ----" '$0 == t {on = 1; next} on && /^(---- |failures:$)/ {exit} on && NF {print}' \
    "$OUT/run-$1.txt" | tr '\n' ' ' | sed -E 's/  +/ /g; s/[[:space:]]+$//'
}
suite() { # <workspace> <tag>: run all $FILTER tests of bin/<tag>; writes run-, passed-, failed-<tag>.txt
  local ws=$1 tag=$2 t0 rc t o
  t0=$(date +%s)
  runbin "$ws" "$tag" "$FILTER" > "$OUT/run-$tag.raw" 2>&1; rc=$?
  red < "$OUT/run-$tag.raw" > "$OUT/run-$tag.txt" && rm -f "$OUT/run-$tag.raw"
  sed -nE 's/^test (.*) \.\.\. ok$/\1/p' "$OUT/run-$tag.txt" | sort > "$OUT/passed-$tag.txt"
  sed -nE 's/^test (.*) \.\.\. FAILED$/\1/p' "$OUT/run-$tag.txt" | sort > "$OUT/failed-$tag.txt"
  echo "  run $tag $FILTER: rc=$rc wall=$(( $(date +%s) - t0 ))s | $(grep '^test result:' "$OUT/run-$tag.txt" | tail -1)"
  # The transport tests use real loopback sockets and 5 s progress deadlines: a failure counts only if the test also
  # fails alone (--exact, --test-threads 1); one that passes alone is printed as LOAD-ONLY and moved to passed.
  while read -r t; do
    [ -n "$t" ] || continue
    o=$(runbin "$ws" "$tag" --exact "$t" --test-threads 1 2>&1)
    if grep -E '^test result: ok\. 1 passed' <<<"$o" >/dev/null; then
      echo "  LOAD-ONLY $tag $t failed in the parallel run, passed alone: $(reason "$tag" "$t")"
      echo "$t" >> "$OUT/passed-$tag.txt"; sed -i "\\#^$t\$#d" "$OUT/failed-$tag.txt"
    else
      echo "  $tag $t fails alone too"
    fi
  done < <(cat "$OUT/failed-$tag.txt")
  sort -o "$OUT/passed-$tag.txt" "$OUT/passed-$tag.txt"
}
workspace() { # <name>: fresh git-archive workspace of the head pin
  mkdir -p "$SCR/$1" && git -C "$REPO" archive "$HEAD" | tar -x -C "$SCR/$1"
  mkdir -p "$SCR/$1/.git/refs/heads" && echo "$HEAD" > "$SCR/$1/.git/HEAD"
  touch -d "@$(git -C "$REPO" log -1 --format=%ct "$HEAD")" "$SCR/$1/.git/HEAD"
}

echo "pr964 edge and mutant stage - $(date -u +%FT%TZ)"
echo "head $HEAD"
echo "bundle: mutants.sh=$(sha256sum "$0" | cut -c1-16) mutate.py=$(sha256sum "$HERE/mutate.py" | cut -c1-16) k_edge.rs=$(sha256sum "$HERE/edge/k_edge.rs" | cut -c1-16)"
echo "containers: --network none --memory $MEM --memory-swap $MEM --cpus 3, CARGO_BUILD_JOBS=1"

step "A. review-only edge cases (head + edge/k_edge.rs; not part of the PR)"
workspace edge
cat "$HERE/edge/k_edge.rs" >> "$SCR/edge/$EDGEF"; check $? "edge module appended to $EDGEF"
c=$(grep -cF "$OLD" "$SCR/edge/$EDGEF")
[ "$c" -eq 1 ]; check $? "until() 5 s deadline line occurs exactly once in $EDGEF ($c)"
cp "$SCR/edge/$EDGEF" "$OUT/tests.rs.pre-deadline"
python3 -I -c 'import sys
p, old, new = sys.argv[1:4]
s = open(p).read()
open(p, "w").write(s.replace(old, new, 1))' "$SCR/edge/$EDGEF" "$OLD" "$NEW"
diff -u "$OUT/tests.rs.pre-deadline" "$SCR/edge/$EDGEF" | sed -n '3,$p' | grep -E '^[-+]' | sed 's/^/  diff | /'
[ "$(diff "$OUT/tests.rs.pre-deadline" "$SCR/edge/$EDGEF" | grep -c '^[<>]')" -eq 2 ]
check $? "deadline patch changed exactly one line (5 s -> 60 s)"
rm -f "$OUT/tests.rs.pre-deadline"
build edge edge
[ -x "$OUT/bin/edge" ] || { echo "RESULT fails=$((fails + 1)) (no edge binary)"; exit 1; }
suite edge edge
npr=$(grep -v "::review_edge_pr964::" "$OUT/passed-edge.txt" | grep -c .)
nfail=$(grep -v "::review_edge_pr964::" "$OUT/failed-edge.txt" | grep -c .)
echo "  PR tests passing at head+edge: $npr; PR tests failing: $nfail"
[ "$npr" -eq "$NPR" ] && [ "$nfail" -eq 0 ]; check $? "all $NPR PR $FILTER tests pass at head with the edge module appended"
for e in $EDGE; do
  if grep -qx "$EDGEMOD::$e" "$OUT/passed-edge.txt"; then
    check 0 "edge $e passes at head"
  elif grep -qx "$EDGEMOD::$e" "$OUT/failed-edge.txt"; then
    echo "  edge $e: FAIL $(reason edge "$EDGEMOD::$e")"
    echo "  EDGE-FINDING $e (read the panic line before calling it a finding)"
    check 1 "edge $e passes at head"
  else
    check 1 "edge $e ran"
  fi
done

step "B. seven K-scaled allowance mutants (edge workspace; apply, build, run $FILTER, revert, compare)"
cp -a "$SCR/edge" "$SCR/mut"
: > "$OUT/edge-killers.txt"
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
    prk=$(grep -v "::review_edge_pr964::" <<<"$killers" | grep -c .)
    edk=$(grep "::review_edge_pr964::" <<<"$killers" | grep -c .)
    echo "  $id: killed by $prk PR test(s) and $edk review-only edge test(s)"
    while read -r t; do
      [ -n "$t" ] && echo "    killer $t :: $(reason "$id" "$t")"
    done <<<"$killers"
    grep "::review_edge_pr964::" <<<"$killers" | sed "s/^/$id /" >> "$OUT/edge-killers.txt"
    if [ "$prk" -eq 0 ]; then echo "  SURVIVES-PR-SUITE $id at $file:$line"; fi
    if [ "$prk" -eq 0 ] && [ "$edk" -eq 0 ]; then echo "  SURVIVES-ALL $id at $file:$line"; fi
    rm -f "$OUT/bin/$id"
  fi
  python3 -I "$HERE/mutate.py" revert "$id" "$SCR/mut/$file" >/dev/null; check $? "$id reverted"
  cmp -s "$OUT/orig.rs" "$SCR/mut/$file"; check $? "$id: $file byte-identical to the unmutated copy after revert"
done < <(python3 -I "$HERE/mutate.py" list)
rm -f "$OUT/orig.rs"

step "C. controls: each edge test fails under at least one mutant"
for e in $EDGE; do
  ks=$(grep -F "::$e" "$OUT/edge-killers.txt" | cut -d' ' -f1 | tr '\n' ' ')
  [ -n "$ks" ]; check $? "edge $e fails under mutant(s): ${ks:-none}"
done

step "D. workspace and binaries"
diff -rq "$SCR/edge" "$SCR/mut" >/dev/null; check $? "mutant workspace identical to the edge workspace after all reverts"
(cd "$OUT/bin" && sha256sum ./*) | sed 's/^/  /'

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
