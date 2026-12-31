#!/usr/bin/env bash
# Vector, mutant and edge-case stage of the independent Linux review of postfiatorg/postfiatl1v2 PR #955. Runs after
# build.sh and reuses its scratch dir (toolchain, crate cache, shared target dir).
#   V. Rust vectors: head + edge/pr955_vectors.rs as crates/network/tests/pr955_vectors.rs prints the PR's own
#      PeerChargeConfig::for_coin_keys() output for 54 (config, K) pairs; vectors.py --compare checks them line by
#      line against the independent Python arithmetic.
#   A. review-only edge cases (6): head + edge/charges_edge.rs appended to crates/network/src/cobalt_v2/tests.rs
#      ("edge" workspace); the postfiat-network lib tests are built once and every cobalt_v2 test is run, so the
#      baseline lists which tests pass at head+edge; each review_edge test result is printed.
#   B. eight safety-check mutants, each applied to the edge workspace as one exact single-occurrence replacement,
#      built, run over the whole cobalt_v2 suite (the PR's 51 tests plus the review_edge tests), then reverted and the file
#      compared byte for byte with the unmutated copy. A mutant is killed by every test that passed at the baseline and
#      fails under the mutant (name + untruncated panic message); it SURVIVES the PR suite if no PR test fails, and the
#      mutated file:line is printed.
# Usage: mutants.sh <postfiatl1v2 clone> <build.sh scratch dir> <out dir>
# Every container: --network none --memory 4500m --memory-swap 4500m, CARGO_BUILD_JOBS=1; builds --cpus 3, test runs
# --cpus 3. No live node, key, wallet or RPC is touched. Prints CHECK lines, ends with "RESULT fails=N".
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8
HOME=${HOME:-$(getent passwd "$(id -u)" | cut -d: -f6)}

HEAD=74d2ef0ad8854d3b5b589220584cdf6eba72ba2e
IMG=rust:1.95.0-bookworm
MEM=4500m
EDGEF=crates/network/src/cobalt_v2/tests.rs
VECF=crates/network/tests/pr955_vectors.rs
FILTER=cobalt_v2 # the PR's own filter for the network lib suite
NPR=51 # tests the PR's filter selects at head (PR description, build/tests logs)
PRFILES="crates/network/src/cobalt_v2.rs crates/network/src/cobalt_v2/tests.rs crates/node/src/cobalt_v2_runtime.rs"
EDGE="review_edge_e1_weight_equal_to_base_threshold_stays_non_fatal_after_scaling \
review_edge_e2_single_key_removal_keeps_a_peer_inside_the_honest_burst \
review_edge_e3_answer_byte_allowance_scales_with_k \
review_edge_e4_extreme_k_decay_and_charge_do_not_overflow \
review_edge_e5_k_round_trip_restores_the_base_config_exactly \
review_edge_e6_update_config_decays_at_the_old_rate_up_to_the_switch"

[ $# -eq 3 ] || { echo "usage: $0 <postfiatl1v2 clone> <build scratch> <out dir>" >&2; exit 2; }
for tool in git docker python3 sha256sum awk sed grep touch tar timeout cmp; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
HERE=$(cd "$(dirname "$0")" && pwd)
for f in mutate.py vectors.py edge/charges_edge.rs edge/pr955_vectors.rs; do
  [ -f "$HERE/$f" ] || { echo "missing bundle file: $f" >&2; exit 2; }
done
REPO=$(cd "$1" && pwd) && SCR=$(cd "$2" && pwd) || exit 2
for d in cargo rustup target; do [ -d "$SCR/$d" ] || { echo "not a build.sh scratch dir: $SCR" >&2; exit 2; }; done
mkdir -p "$3" && OUT=$(cd "$3" && pwd) || exit 2
[ -z "$(ls -A "$OUT")" ] || { echo "not empty: $OUT" >&2; exit 2; }
for ws in vec edge mut; do [ ! -e "$SCR/$ws" ] || { echo "workspace exists, remove it first: $SCR/$ws" >&2; exit 2; }; done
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
build() { # <workspace> <tag> [integration test]: build network lib tests (or one integration test) from <workspace>,
  # copy the binary to bin/<tag>
  local ws=$1 tag=$2 t0 rc exe f kind=lib target=--lib
  [ $# -eq 3 ] && kind="test" && target="--test $3"
  # All workspaces share one target dir and git archive stamps files with the commit time: touch every PR file so
  # cargo rebuilds postfiat-network from THIS workspace (checked in the build log below).
  for f in $PRFILES; do touch "$SCR/$ws/$f"; done
  t0=$(date +%s)
  box "$ws" bash -c "cargo test -p postfiat-network $target --locked --offline --no-run \
    --message-format=json-render-diagnostics > /out/json/$tag.json 2> /tmp/b.err; rc=\$?; cat /tmp/b.err; exit \$rc" \
    > "$OUT/build-$tag.raw" 2>&1
  rc=$?
  red < "$OUT/build-$tag.raw" > "$OUT/build-$tag.txt" && rm -f "$OUT/build-$tag.raw"
  echo "  build $tag: rc=$rc wall=$(( $(date +%s) - t0 ))s compiled=$(grep -cE '^ *(Compiling|Checking) ' "$OUT/build-$tag.txt")"
  grep -A1 -E '^error(\[E[0-9]+\])?:' "$OUT/build-$tag.txt" | grep -vE '^--$' | head -12 | sed 's/^/    /'
  check "$rc" "build $tag exits 0"
  grep -qE '^ *Compiling postfiat-network ' "$OUT/build-$tag.txt"
  check $? "build $tag compiled postfiat-network from this workspace (not served stale)"
  exe=$(python3 -I -c 'import json,sys
for l in open(sys.argv[1]):
    try: m = json.loads(l)
    except ValueError: continue
    if m.get("reason") == "compiler-artifact" and m.get("executable") and m["target"]["kind"] == [sys.argv[2]]: print(m["executable"])' "$OUT/json/$tag.json" "$kind" | tail -1)
  [ -n "$exe" ] && cp "$SCR$exe" "$OUT/bin/$tag"; check $? "build $tag test binary copied"
}
suite() { # <workspace> <tag>: run all cobalt_v2 tests of bin/<tag>; writes run-<tag>.txt, passed-<tag>.txt, failed-<tag>.txt
  local ws=$1 tag=$2 t0 rc
  t0=$(date +%s)
  runbin "$ws" "$tag" "$FILTER" > "$OUT/run-$tag.raw" 2>&1; rc=$?
  red < "$OUT/run-$tag.raw" > "$OUT/run-$tag.txt" && rm -f "$OUT/run-$tag.raw"
  sed -nE 's/^test (.*) \.\.\. ok$/\1/p' "$OUT/run-$tag.txt" | sort > "$OUT/passed-$tag.txt"
  sed -nE 's/^test (.*) \.\.\. FAILED$/\1/p' "$OUT/run-$tag.txt" | sort > "$OUT/failed-$tag.txt"
  echo "  run $tag $FILTER: rc=$rc wall=$(( $(date +%s) - t0 ))s | $(grep '^test result:' "$OUT/run-$tag.txt" | tail -1)"
  # A failure counts only if the test also fails when run alone (the transport tests use real loopback sockets
  # and wall-clock time, so a loaded parallel run could time out). Each failed test is re-run alone (--exact,
  # --test-threads 1); one that passes alone is printed as LOAD-ONLY and moved to the passed list.
  local t o
  while read -r t; do
    [ -n "$t" ] || continue
    o=$(runbin "$ws" "$tag" --exact "$t" --test-threads 1 2>&1)
    if grep -q '^test result: ok. 1 passed' <<<"$o"; then
      echo "  LOAD-ONLY $tag $t failed in the parallel run, passed alone: $(reason "$tag" "$t")"
      echo "$t" >> "$OUT/passed-$tag.txt"; sed -i "\\#^$t\$#d" "$OUT/failed-$tag.txt"
    else
      echo "  $tag $t fails alone too"
    fi
  done < <(cat "$OUT/failed-$tag.txt")
  sort -o "$OUT/passed-$tag.txt" "$OUT/passed-$tag.txt"
}
reason() { # <tag> <test>: the panic location and message libtest printed for <test> (all lines, untruncated)
  awk -v t="---- $2 stdout ----" '$0 == t {on = 1; next} on && /^(---- |failures:$)/ {exit} on && NF {print}' \
    "$OUT/run-$1.txt" | tr '\n' ' ' | sed 's/  */ /g'
}

echo "pr955 vector, mutant and edge stage - $(date -u +%FT%TZ)"
echo "head $HEAD"
echo "bundle: mutants.sh=$(sha256sum "$0" | cut -c1-16) mutate.py=$(sha256sum "$HERE/mutate.py" | cut -c1-16) vectors.py=$(sha256sum "$HERE/vectors.py" | cut -c1-16) charges_edge.rs=$(sha256sum "$HERE/edge/charges_edge.rs" | cut -c1-16) pr955_vectors.rs=$(sha256sum "$HERE/edge/pr955_vectors.rs" | cut -c1-16)"
echo "containers: --network none --memory $MEM --memory-swap $MEM --cpus 3, CARGO_BUILD_JOBS=1"

workspace() { # <name>: fresh git-archive workspace of the head pin
  mkdir -p "$SCR/$1" && git -C "$REPO" archive "$HEAD" | tar -x -C "$SCR/$1"
  mkdir -p "$SCR/$1/.git/refs/heads" && echo "$HEAD" > "$SCR/$1/.git/HEAD"
  touch -d "@$(git -C "$REPO" log -1 --format=%ct "$HEAD")" "$SCR/$1/.git/HEAD"
}

step "V. PR's for_coin_keys() vs independent Python vectors (head + edge/pr955_vectors.rs; not part of the PR)"
workspace vec
mkdir -p "$SCR/vec/crates/network/tests" && cp "$HERE/edge/pr955_vectors.rs" "$SCR/vec/$VECF"
check $? "vector harness copied to $VECF"
build vec vectors-rust pr955_vectors
runbin vec vectors-rust --nocapture --test-threads 1 > "$OUT/vectors-rust.raw" 2>&1; rc=$?
red < "$OUT/vectors-rust.raw" > "$OUT/vectors-rust.txt" && rm -f "$OUT/vectors-rust.raw"
check "$rc" "Rust vector harness exits 0 ($(grep -c '^VEC ' "$OUT/vectors-rust.txt") VEC lines)"
grep -E '^VEC (default|zero) k=(0|1|300|18446744073709551615) ' "$OUT/vectors-rust.txt" | sed 's/^/  rust | /'
python3 -I "$HERE/vectors.py" --compare "$OUT/vectors-rust.txt" > "$OUT/vectors-compare.txt" 2>&1; rc=$?
grep -E '^(CHECK|RESULT|  python|  rust)' "$OUT/vectors-compare.txt" | grep -vE '^CHECK ok   K=' | sed 's/^/  py | /'
check "$rc" "vectors.py --compare: every PR claim holds and Python == Rust for every vector"

step "A. review-only edge cases (head + edge/charges_edge.rs; not part of the PR)"
workspace edge
cat "$HERE/edge/charges_edge.rs" >> "$SCR/edge/$EDGEF"; check $? "edge module appended to $EDGEF"
build edge edge
suite edge edge
npr=$(grep -vc '::review_edge::' "$OUT/passed-edge.txt")
echo "  PR tests passing at head+edge: $npr; PR tests failing: $(grep -vc '::review_edge::' "$OUT/failed-edge.txt")"
[ "$npr" -eq "$NPR" ]; check $? "all $NPR PR $FILTER tests pass at head with the edge module appended"
for e in $EDGE; do
  if grep -qx "cobalt_v2::tests::review_edge::$e" "$OUT/passed-edge.txt"; then
    echo "  edge $e: PASS"
  elif grep -qx "cobalt_v2::tests::review_edge::$e" "$OUT/failed-edge.txt"; then
    echo "  edge $e: FAIL $(reason edge "cobalt_v2::tests::review_edge::$e")"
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
    prk=$(grep -v '::review_edge::' <<<"$killers" | grep -c .)
    edk=$(grep '::review_edge::' <<<"$killers" | grep -c .)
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
