#!/usr/bin/env bash
# Independent Linux review of postfiatorg/postfiatl1v2 PR #760 (kwandoletcher): Aave and Hyperliquid legs
# are refused unless the context valuation_scale is USD 1e8 (tools/nav-reserve-proof, reserve-proof-types).
# Usage: review-run.sh <postfiatl1v2 clone> <scratch dir>
#   <postfiatl1v2 clone>  any clone of postfiatorg/postfiatl1v2 (missing pinned commits are fetched)
#   <scratch dir>         new or empty dir; a private clone is made there and every tree state is a
#                         checkout of it (the clone given as $1 is never modified)
# Cargo runs only in throwaway rust:1.95.0-bookworm containers (--rm, 2 CPUs, 4 GB, nice 15). Only the
# dependency fetch of step 1 uses the network (crates.io + the toolchain pin); every build and test runs
# with --network none and --offline. Live postfiatd containers are only read (docker inspect).
# Trees: head = PR head; red = PR head with lib.rs restored from the merge base (= merge base plus the
# PR's two test files, the only other files the PR changes); merged = PR head trial-merged onto the
# pinned main in the scratch clone (never pushed); base = merge base.
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC

BASE=95e4ca6066e778f879a30d51b3b551742c8d67de   # merge base of the PR head with main
HEAD_=6d40281a8af1cbedbf15cab9655d1c3b2e88ecad  # PR #760 head
MAIN=5119754781f4fbdc0f1d84fe2acfde0b76fee4fb   # postfiatorg/postfiatl1v2 main on 2026-12-16
EXPECT_HEAD_PASSED=94                            # task card: "at PR head (expect 94 passed)"
IMG=rust:1.95.0-bookworm
MEM=${MEM:-4g}; CPUS=${CPUS:-2}; BUILD_JOBS=${BUILD_JOBS:-2}
CACHE=${PR760_CACHE:-$HOME/.cache/pr760}
RUSTUP_DIR=$CACHE/rustup; CARGO_DIR=$CACHE/cargo; TARGET_DIR=$CACHE/target
HERE=$(cd "$(dirname "$0")" && pwd)
W=tools/nav-reserve-proof
C=$W/crates/reserve-proof-types/src
NEW_TESTS="aave_v3::tests::guest_dispatch_accepts_aave_evidence_at_valuation_scale_1e8
aave_v3::tests::guest_dispatch_refuses_aave_evidence_at_valuation_scale_1e6
hyperliquid_receipt::tests::guest_dispatch_accepts_hyperliquid_evidence_at_valuation_scale_1e8
hyperliquid_receipt::tests::guest_dispatch_refuses_hyperliquid_evidence_at_valuation_scale_1e6"
EDGE_IDS="e01 e02 e03 e04 e05 e06 e07 e08 e09 e10 e11 e12 e13 e14 e15 e16"
EDGE_RED_FAIL="e02 e03 e04 e05 e06 e10"       # predeclared: refused only by the PR's guard
EDGE_RED_FAIL_N=$(( $(wc -w <<<"$EDGE_RED_FAIL") * 2 ))   # x2 legs

[ $# -eq 2 ] || { echo "usage: $0 <postfiatl1v2 clone> <scratch dir>" >&2; exit 2; }
for tool in git docker python3 sha256sum grep awk sed sort comm wc; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
REPO=$(cd "$1" && pwd) || exit 2
mkdir -p "$2" && SCR=$(cd "$2" && pwd) || exit 2
[ -z "$(ls -A "$SCR")" ] || { echo "scratch dir not empty" >&2; exit 2; }
mkdir -p "$RUSTUP_DIR" "$CARGO_DIR" "$TARGET_DIR/tmp" "$SCR/out"
SRC=$SCR/src; OUT=$SCR/out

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
cargo_c() { # <network: bridge|none> <args...> : cargo in the pinned image, workspace at /src/$W
  local net=$1; shift
  docker run --rm --network "$net" --cpus "$CPUS" --memory "$MEM" --memory-swap "$MEM" \
    --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -e RUSTUP_HOME=/rustup -e CARGO_HOME=/cargo -e CARGO_TARGET_DIR=/target -e TMPDIR=/target/tmp \
    -e CARGO_BUILD_JOBS="$BUILD_JOBS" -e CARGO_INCREMENTAL=0 -e CARGO_TERM_COLOR=never \
    -e CARGO_PROFILE_DEV_DEBUG=0 -e CARGO_PROFILE_TEST_DEBUG=0 \
    -e PATH=/usr/local/cargo/bin:/usr/bin:/bin \
    -v "$RUSTUP_DIR:/rustup" -v "$CARGO_DIR:/cargo" -v "$TARGET_DIR:/target" -v "$SRC:/src" -w "/src/$W" \
    "$IMG" nice -n 15 "$@"
}
crate_test() { # <log> [cargo test args...] : offline crate test run; prints the run's own rc
  local log=$1; shift
  cargo_c none cargo test --locked --offline --no-fail-fast -p reserve-proof-types "$@" >"$log" 2>&1
  echo $?
}
results() { # <log> : "<status> <test name>" per test line, sorted by name
  sed -n -E 's/^test (.+) \.\.\. (ok|FAILED|ignored)$/\2 \1/p' "$1" | sort -k2
}
totals() { # <log> : passed failed ignored binaries (summed over every "test result:" line)
  awk '/^test result:/ { for (i = 1; i <= NF; i++) { if ($(i) ~ /^passed;?$/) p += $(i-1);
         if ($(i) ~ /^failed;?$/) f += $(i-1); if ($(i) ~ /^ignored;?$/) g += $(i-1) } b++ }
       END { printf "%d %d %d %d\n", p, f, g, b }' "$1"
}
binaries() { # <log> : "<target> passed failed" per test binary (unittests, tests/*.rs, doc-tests)
  # cargo's stderr header ("Running X") can land before the previous binary's stdout summary, so the
  # n-th "test result:" line is paired with the n-th header, not with the latest one
  awk '/^ +Running / {h[++nh] = $2} /^ +Doc-tests / {h[++nh] = "doc-tests"}
       /^test result:/ { for (i = 1; i <= NF; i++) { if ($(i) ~ /^passed;?$/) p = $(i-1); if ($(i) ~ /^failed;?$/) f = $(i-1) }
         print h[++nr], p, f }' "$1"
}
panics() { # <log> <test name> : the panic text block cargo printed for a failed test
  awk -v t="$2" '$0 == "---- " t " stdout ----" {on = 1; next} on && (/^---- / || /^failures:$/) {exit} on && NF' "$1"
}
state() { # <head|red|base|merged> : reset the scratch clone to a tree state
  git -C "$SRC" checkout -q -f --detach "$HEAD_" && git -C "$SRC" clean -q -fdx -- "$W/crates" || return 1
  case $1 in
    head) ;;
    red) git -C "$SRC" show "$BASE:$C/lib.rs" >"$SRC/$C/lib.rs" ;;
    base) git -C "$SRC" checkout -q -f --detach "$BASE" ;;
    merged) git -C "$SRC" checkout -q -f --detach "$MAIN" &&
      git -C "$SRC" -c user.name=pr760-review -c user.email=review@invalid merge -q --no-ff --no-edit "$HEAD_" ;;
    *) return 1 ;;
  esac
}
add_edge() { # insert tests/pr760_edge.rs into both adapter test modules (see the file header)
  cp "$HERE/tests/pr760_edge.rs" "$SRC/$C/pr760_edge.rs" &&
  python3 -I - "$SRC/$C" <<'PY'
import sys
d = sys.argv[1]
for name, helper, leg in (("aave_v3.rs", "aave_guest_dispatch_case", "Aave proof"),
                          ("hyperliquid_receipt.rs", "hyperliquid_guest_dispatch_case", "Hyperliquid receipt")):
    p = f"{d}/{name}"
    lines = open(p).read().split("\n")
    assert lines[-1] == "" and lines[-2] == "}", f"{name}: file does not end with a closing brace"
    start = max(i for i, l in enumerate(lines) if l == "mod tests {")
    assert all(not l or l[0] in " }/" for l in lines[start + 1:-2]), f"{name}: mod tests is not the last item"
    assert f"fn {helper}()" in "\n".join(lines[start:]), f"{name}: PR helper {helper} missing"
    shim = ["", "    // PR #760 review-only edge tests (inserted by review-run.sh; not part of the PR)",
            "    fn pr760_case() -> (ReserveProofContextV1, SourceManifestEntryV1, SourceObservationV1) {",
            f"        {helper}()", "    }", f'    const PR760_LEG: &str = "{leg}";',
            "    mod pr760_edge {", '        include!("pr760_edge.rs");', "    }"]
    open(p, "w").write("\n".join(lines[:-2] + shim + lines[-2:]))
    print(f"edge tests inserted into {name} mod tests (line {start + 1}) via {helper}, leg \"{leg}\"")
PY
}
live_nodes() { # read-only: name, state, start time of local postfiatd containers (no exec)
  docker ps -a --filter name=postfiatd --format '{{.Names}}' | sort | while read -r c; do
    docker inspect -f '{{.Name}} {{.State.Status}} {{.State.StartedAt}} restarts={{.RestartCount}}' "$c"
  done
}
newcount() { # <res file> <ok|FAILED> : how many of the 4 new PR tests have that status
  awk -v s="$2" '$1 == s {print $2}' "$1" | grep -cxF -f <(printf '%s\n' "$NEW_TESTS")
}
show_run() { # <label> <log> : totals + the four PR tests + failing tests with their panic text
  local label=$1 log=$2 t
  read -r P F G B < <(totals "$log")
  echo "RUN $label passed=$P failed=$F ignored=$G result_lines=$B"
  binaries "$log" | sed "s/^/BIN $label /"
  results "$log" >"$log.res"
  while read -r t; do echo "NEWTEST $label $(awk -v t="$t" '$2 == t {print $1}' "$log.res") $t"; done <<<"$NEW_TESTS"
  awk '$1 == "FAILED" {print $2}' "$log.res" | while read -r t; do
    echo "FAILED $label $t"; panics "$log" "$t" | sed "s/^/  PANIC $label /"
  done
}

step "1. guard, pins, environment"
BEFORE=$(live_nodes); echo "# live node containers (before):"; echo "${BEFORE:-<none>}"
git clone -q --no-checkout "$REPO" "$SRC" || exit 2
for c in "$BASE" "$HEAD_" "$MAIN"; do
  git -C "$SRC" cat-file -e "$c^{commit}" 2>/dev/null ||
    git -C "$SRC" fetch -q https://github.com/postfiatorg/postfiatl1v2.git "$MAIN" pull/760/head 2>/dev/null
  git -C "$SRC" cat-file -e "$c^{commit}" 2>/dev/null; check $? "commit $c present"
done
[ "$(git -C "$SRC" merge-base "$HEAD_" "$MAIN")" = "$BASE" ]; check $? "merge-base(head, main) = $BASE"
git -C "$SRC" log --format='PR commit %H %ad %s' --date=iso-strict "$BASE..$HEAD_"
git -C "$SRC" diff --stat "$BASE" "$HEAD_"
CHANGED=$(git -C "$SRC" diff --name-only "$BASE" "$HEAD_" | sed "s|^$C/||" | sort | tr '\n' ' ')
echo "changed files (under $C): $CHANGED"
[ "$CHANGED" = "aave_v3.rs hyperliquid_receipt.rs lib.rs " ]; check $? "PR changes exactly aave_v3.rs, hyperliquid_receipt.rs, lib.rs"
MAINW=$(git -C "$SRC" diff --name-only "$BASE" "$MAIN" -- "$W" | wc -l)
echo "files under $W changed base -> main: $MAINW"
docker image inspect "$IMG" >/dev/null 2>&1; check $? "image $IMG present locally (never pulled by this script)"
echo "image id: $(docker image inspect -f '{{.Id}}' "$IMG" 2>/dev/null)"
state head; check $? "checkout head"
cat "$SRC/$W/rust-toolchain.toml"
cargo_c bridge cargo fetch --locked >"$OUT/fetch.log" 2>&1; rc=$?; tail -3 "$OUT/fetch.log"
check $rc "cargo fetch --locked (head lockfile; toolchain per rust-toolchain.toml)"
cargo_c none cargo --version; cargo_c none rustc --version; cargo_c none cargo fmt --version
for f in lib.rs aave_v3.rs hyperliquid_receipt.rs; do
  echo "sha256 head $f $(sha256sum <"$SRC/$C/$f" | cut -d' ' -f1)"
done
echo "sha256 review tests/pr760_edge.rs $(sha256sum <"$HERE/tests/pr760_edge.rs" | cut -d' ' -f1)"
echo "sha256 review mutants.py $(sha256sum <"$HERE/mutants.py" | cut -d' ' -f1)"

step "2. red/green crate runs (cargo test --locked -p reserve-proof-types)"
for t in red head merged; do
  state "$t"; check $? "tree $t ready (HEAD $(git -C "$SRC" rev-parse HEAD))"
  [ "$t" = red ] && echo "red lib.rs sha256 $(sha256sum <"$SRC/$C/lib.rs" | cut -d' ' -f1) (= base $(git -C "$SRC" show "$BASE:$C/lib.rs" | sha256sum | cut -d' ' -f1))"
  rc=$(crate_test "$OUT/$t.log"); echo "cargo test rc=$rc"
  show_run "$t" "$OUT/$t.log"
done
read -r P F _ _ < <(totals "$OUT/red.log")
NP=$(newcount "$OUT/red.log.res" ok); NF=$(newcount "$OUT/red.log.res" FAILED)
echo "RED new tests: passed=$NP failed=$NF; whole crate passed=$P failed=$F"
[ "$NP" = 2 ] && [ "$NF" = 2 ]; check $? "red: the PR's 4 new tests give 2 passed, 2 failed (card)"
REDF=$(awk '$1 == "FAILED" {print $2}' "$OUT/red.log.res" | sort | tr '\n' ' ')
REFUSES=$(grep refuses <<<"$NEW_TESTS" | sort | tr '\n' ' ')
[ "$F" = 2 ] && [ "$REDF" = "$REFUSES" ]
check $? "red: the only failures in the crate are the two refuses_* tests"
PAN=$(grep refuses <<<"$NEW_TESTS" | while read -r t; do panics "$OUT/red.log" "$t"; done)
[ "$(grep -c 'Result::unwrap_err().* on an .Ok. value' <<<"$PAN")" = 2 ]
check $? "red: both refuses_* tests panic with unwrap_err() on an Ok value (the guard is absent; panic text above)"
for t in head merged; do
  read -r P F G B < <(totals "$OUT/$t.log")
  NP=$(newcount "$OUT/$t.log.res" ok)
  [ "$F" = 0 ] && [ "$P" -gt 0 ] && [ "$NP" = 4 ]; check $? "$t: whole crate passed=$P failed=0, the 4 new tests ok"
done
LIBP=$(binaries "$OUT/head.log" | awk '$1 == "unittests" {print $2}')
echo "HEAD lib unittests passed=$LIBP card_expectation=$EXPECT_HEAD_PASSED"
[ "$LIBP" = "$EXPECT_HEAD_PASSED" ]; check $? "head src/lib.rs unittests passed = $EXPECT_HEAD_PASSED (card)"
diff <(awk '{print $2}' "$OUT/head.log.res") <(awk '{print $2}' "$OUT/merged.log.res") | sed 's/^/MERGED_DIFF /'
cmp -s <(awk '{print $2}' "$OUT/head.log.res") <(awk '{print $2}' "$OUT/merged.log.res")
check $? "merged runs the same test names as head"
read -r P _ _ _ < <(totals "$OUT/red.log"); read -r PH _ _ _ < <(totals "$OUT/head.log")
[ $((P + 2)) = "$PH" ]; check $? "red passed + 2 = head passed across all binaries ($P + 2 = $PH)"

step "3. cargo fmt --all -- --check at head; --no-default-features at head and base"
state head
cargo_c none cargo fmt --all -- --check >"$OUT/fmt.log" 2>&1; rc=$?
# the repo's rustfmt.toml sets nightly-only options; stable rustfmt prints one "Warning: can't set" line per option
NWARN=$(grep -c "^Warning: can't set .*unstable features are only available in nightly channel" "$OUT/fmt.log")
OTHER=$(grep -vc "^Warning: can't set .*unstable features are only available in nightly channel" "$OUT/fmt.log")
echo "cargo fmt --all -- --check rc=$rc, output lines=$(wc -l <"$OUT/fmt.log"): nightly-option warnings=$NWARN, other lines=$OTHER"
grep -v "^Warning: can't set .*unstable features" "$OUT/fmt.log" | sed -n '1,30p'
[ "$rc" = 0 ] && [ "$OTHER" = 0 ]; check $? "head is rustfmt clean (rc 0, no diff lines; only the nightly-option warnings)"
for t in head base; do
  state "$t"; rc=$(crate_test "$OUT/ndf-$t.log" --no-default-features); echo "cargo test --no-default-features ($t) rc=$rc"
  show_run "ndf-$t" "$OUT/ndf-$t.log" | grep -v '^NEWTEST'
  read -r P F _ _ < <(totals "$OUT/ndf-$t.log")
  [ "$rc" = 0 ] && [ "$F" = 0 ] && [ "$P" -gt 0 ]; check $? "no-default-features $t: passed=$P failed=0"
done
cmp -s <(awk '{print $2}' "$OUT/ndf-head.log.res") <(awk '{print $2}' "$OUT/ndf-base.log.res")
check $? "no-default-features: head and base run the same test names (guard and new tests are feature-gated)"
NEWNDF=$(awk '{print $2}' "$OUT/ndf-head.log.res" | grep -cF -x -f <(printf '%s\n' "$NEW_TESTS"))
[ "$NEWNDF" = 0 ]; check $? "no-default-features: none of the 4 new tests is compiled in ($NEWNDF)"

step "4. review-only edge tests (tests/pr760_edge.rs, 16 cases x 2 legs) at head and red"
for t in head red; do
  state "$t" && add_edge; check $? "$t: edge tests inserted"
  if [ "$t" = head ]; then
    cargo_c none rustfmt --edition 2021 --check "/src/$C/pr760_edge.rs" >"$OUT/edge-fmt.log" 2>&1; rc=$?
    OTHER=$(grep -vc "^Warning: can't set .*unstable features are only available in nightly channel" "$OUT/edge-fmt.log")
    grep -v "^Warning: can't set .*unstable features" "$OUT/edge-fmt.log" | sed -n '1,20p'
    [ "$rc" = 0 ] && [ "$OTHER" = 0 ]; check $? "tests/pr760_edge.rs is rustfmt clean under the repo's rustfmt.toml (rc=$rc)"
  fi
  rc=$(crate_test "$OUT/edge-$t.log" pr760_edge); echo "cargo test pr760_edge ($t) rc=$rc"
  results "$OUT/edge-$t.log" >"$OUT/edge-$t.res"
  read -r P F _ _ < <(totals "$OUT/edge-$t.log"); echo "EDGE_RUN $t passed=$P failed=$F"
done
printf 'EDGE_TABLE %-4s %-20s %-7s %-7s %s\n' id leg head red expected_red
for leg in aave_v3 hyperliquid_receipt; do
  for id in $EDGE_IDS; do
    name=$(awk -v p="$leg::tests::pr760_edge::${id}_" 'index($2, p) == 1 {print $2}' "$OUT/edge-head.res")
    h=$(awk -v n="$name" '$2 == n {print $1}' "$OUT/edge-head.res"); r=$(awk -v n="$name" '$2 == n {print $1}' "$OUT/edge-red.res")
    exp=ok; grep -qw "$id" <<<"$EDGE_RED_FAIL" && exp=FAILED
    printf 'EDGE_TABLE %-4s %-20s %-7s %-7s %-7s %s\n' "$id" "$leg" "${h:-MISSING}" "${r:-MISSING}" "$exp" "$name"
    [ "$h" = ok ] && [ "$r" = "$exp" ]; check $? "edge $id $leg: head ok, red $exp"
  done
done
for t in head red; do
  awk '$1 == "FAILED" {print $2}' "$OUT/edge-$t.res" | while read -r n; do
    panics "$OUT/edge-$t.log" "$n" | head -4 | sed "s/^/  PANIC edge-$t $n /"
  done
done
[ "$(wc -l <"$OUT/edge-head.res")" = 32 ]; check $? "edge: 32 test instances at head"
[ "$(grep -c '^FAILED' "$OUT/edge-red.res")" = "$EDGE_RED_FAIL_N" ]; check $? "edge: exactly $EDGE_RED_FAIL_N red failures (predeclared)"

step "5. guard mutants (mutants.py) on head + edge tests; full crate test per mutant"
state head && add_edge >/dev/null; cp "$SRC/$C/lib.rs" "$OUT/lib.head.rs"
python3 -I "$HERE/mutants.py" list "$OUT/lib.head.rs" | sed 's/^/MUTANT_DEF /'
rc=$(crate_test "$OUT/mut-baseline.log"); read -r P F _ _ < <(totals "$OUT/mut-baseline.log")
echo "MUTANT baseline (head + edge, unmutated) rc=$rc passed=$P failed=$F"
[ "$rc" = 0 ] && [ "$F" = 0 ]; check $? "unmutated baseline passes ($P)"
results "$OUT/mut-baseline.log" | awk '{print $2}' >"$OUT/all.names"
nm=0; killed=0; edge_only=0
for id in $(python3 -I "$HERE/mutants.py" list "$OUT/lib.head.rs" | cut -f1); do
  nm=$((nm + 1))
  cp "$OUT/lib.head.rs" "$SRC/$C/lib.rs"
  python3 -I "$HERE/mutants.py" apply "$id" "$SRC/$C/lib.rs"; check $? "$id applied exactly once"
  diff -U0 "$OUT/lib.head.rs" "$SRC/$C/lib.rs" | grep -E '^(@@|[-+][^-+])' | sed "s/^/MUTANT $id /"
  rc=$(crate_test "$OUT/mut-$id.log")
  read -r P F _ B < <(totals "$OUT/mut-$id.log")
  if ! grep -q '^test result:' "$OUT/mut-$id.log"; then
    echo "MUTANT $id rc=$rc did not build/run"; grep -m5 -E '^error' "$OUT/mut-$id.log"; check 1 "$id builds and runs"; continue
  fi
  results "$OUT/mut-$id.log" | awk '$1 == "FAILED" {print $2}' >"$OUT/kills-$id"
  k=$(wc -l <"$OUT/kills-$id")
  kn=$(grep -cF -x -f <(printf '%s\n' "$NEW_TESTS") "$OUT/kills-$id")
  ke=$(grep -c '::pr760_edge::' "$OUT/kills-$id")
  ko=$((k - kn - ke))
  verdict=SURVIVED; [ "$k" -gt 0 ] && verdict=KILLED && killed=$((killed + 1))
  only=""; [ "$k" -gt 0 ] && [ "$kn" = 0 ] && [ "$ko" = 0 ] && only=" EDGE_ONLY" && edge_only=$((edge_only + 1))
  echo "MUTANT_RESULT $id rc=$rc passed=$P failed=$F -> $verdict by pr_new=$kn edge=$ke other=$ko$only"
  sed "s/^/  KILL $id /" "$OUT/kills-$id"
done
cp "$OUT/lib.head.rs" "$SRC/$C/lib.rs"
echo "MUTANTS total=$nm killed=$killed survived=$((nm - killed)) killed_only_by_edge_tests=$edge_only"
[ "$nm" -ge 6 ]; check $? "at least 6 mutants ($nm)"
[ "$killed" = "$nm" ]; check $? "every mutant killed ($killed/$nm)"

step "6. live nodes untouched"
AFTER=$(live_nodes); echo "# live node containers (after):"; echo "${AFTER:-<none>}"
[ "$BEFORE" = "$AFTER" ]; check $? "live node containers unchanged (name, state, start time, restarts)"

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
