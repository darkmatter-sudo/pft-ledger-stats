#!/usr/bin/env bash
# Independent Linux review of postfiatorg/postfiatl1v2 PR #780 (DRavlic, "Align four fee checks with
# fee-schedule-v1"): NAV reserve cheap checks before the SP1 proof, issued-payment first-balance charge,
# FastLane deposit pricing, order estimate = execution (crates/execution, crate postfiat-execution).
# Usage: review-run.sh <postfiatl1v2 clone> <scratch dir>
#   <postfiatl1v2 clone>  any clone of postfiatorg/postfiatl1v2 (missing pinned commits are fetched)
#   <scratch dir>         new or empty dir; a private clone is made there and every tree state is a
#                         checkout of it (the clone given as $1 is never modified)
# Cargo runs only in throwaway rust:1.95.0-bookworm containers (--rm, memory-capped, nice 15). Only the
# dependency fetch of step 1 uses the network; every build and test runs with --network none --offline.
# Live postfiatd containers are only read (docker inspect).
# Trees: head = PR head; red = merge base + the PR's test-file changes + red-shim.py (two test-support
#   items copied from head, printed verbatim in step 2); merged = PR head trial-merged onto MAIN in the
#   scratch clone (never pushed); base = merge base (edge tests run on red, which is base + shim).
# Feature sets: "default" and "nda" (--features new-devnet-accounts; tests/root_profile_fastlane.rs is
#   #![cfg(feature = "new-devnet-accounts")], so it has no tests in the default build).
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC

BASE=96acde6c4c2948e9d198839a17206b79ab2cf70a   # merge base = postfiatl1v2 main when the task was requested
HEAD_=1d95fbcddaf169d973242266845be6249e996bc7  # PR #780 head
MAIN=${PR780_MAIN:-b3460da876bedc49d0729fa7ac78b60c4d6ec889}  # postfiatl1v2 main for the trial merge (ls-remote 2026-12-16T13:20Z; touches no crates/ file since BASE)
IMG=rust:1.95.0-bookworm
MEM=${MEM:-5500m}; CPUS=${CPUS:-2}; BUILD_JOBS=${BUILD_JOBS:-1}
CACHE=${PR780_CACHE:-$HOME/.cache/pr780}
RUSTUP_DIR=$CACHE/rustup; CARGO_DIR=$CACHE/cargo; TARGET_DIR=$CACHE/target
HERE=$(cd "$(dirname "$0")" && pwd)
C=crates/execution/src
PKG=postfiat-execution
# the PR's 3 new tests and the 2 existing tests the PR extends (lib binary unless noted)
PR_TESTS="tests::fee_schedule_v1_issued_payment_prices_only_the_first_balance_record
tests::fee_schedule_v1_reserve_checks_terms_before_proof_and_meters_only_the_fee_due
nav_overlay::tests::fee_schedule_v1_reserve_checks_cutoff_before_proof
train_a_regression_tests::pillar8_m1_dex_anti_poisoning_prune_and_bounded_clawback
guarded_fastlane_deposit_and_first_retired_block_use_the_root_sequence"
PR_TEST_FILES="$C/core_asset_execution_tests.rs $C/fee_replay_execution_tests.rs $C/train_a_regression_tests.rs crates/execution/tests/root_profile_fastlane.rs"
EDGE_IDS="n01 n02 n03 n04 n05 n06 n07 p01 p02 p03 o01 o02 o03 o04 o05 d01 d02 d03 d04"
EDGE_RED_FAIL=${EDGE_RED_FAIL-"n01 n02 n05 n06 p02"}   # expected to fail on red (base + shim); see README

[ $# -eq 2 ] || { echo "usage: $0 <postfiatl1v2 clone> <scratch dir>" >&2; exit 2; }
for tool in git docker python3 sha256sum grep awk sed sort wc; do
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
cargo_c() { # <network: bridge|none> <args...> : cargo in the pinned image, workspace root at /src
  local net=$1; shift
  docker run --rm --network "$net" --cpus "$CPUS" --memory "$MEM" --memory-swap "$MEM" \
    --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -e RUSTUP_HOME=/rustup -e CARGO_HOME=/cargo -e CARGO_TARGET_DIR=/target -e TMPDIR=/target/tmp \
    -e CARGO_BUILD_JOBS="$BUILD_JOBS" -e CARGO_INCREMENTAL=0 -e CARGO_TERM_COLOR=never \
    -e CARGO_PROFILE_DEV_DEBUG=0 -e CARGO_PROFILE_TEST_DEBUG=0 \
    -e PATH=/usr/local/cargo/bin:/usr/bin:/bin \
    -v "$RUSTUP_DIR:/rustup" -v "$CARGO_DIR:/cargo" -v "$TARGET_DIR:/target" -v "$SRC:/src" -w /src \
    "$IMG" nice -n 15 "$@"
}
feat() { [ "$1" = nda ] && echo "--features new-devnet-accounts"; }
crate_test() { # <log> <default|nda> [cargo test args...] : offline crate test run; prints the run's rc
  local log=$1 fs=$2; shift 2
  # shellcheck disable=SC2046
  cargo_c none cargo test --locked --offline --no-fail-fast -p "$PKG" $(feat "$fs") "$@" >"$log" 2>&1
  echo $?
}
PR_FILTERS=$(awk -F'::' '{printf "%s ", $NF}' <<<"$PR_TESTS")
pr_named() { # <log> <default|nda> [extra filters] : the 5 PR tests (lib + root_profile_fastlane binaries)
  local log=$1 fs=$2; shift 2
  # shellcheck disable=SC2086
  crate_test "$log" "$fs" --lib --test root_profile_fastlane -- $PR_FILTERS "$@"
}
results() { # <log> : "<status> <test name>" per test line, sorted by name
  sed -n -E 's/^test (.+) \.\.\. (ok|FAILED|ignored)$/\2 \1/p' "$1" | sort -k2
}
totals() { # <log> : passed failed ignored result_lines (summed over every "test result:" line)
  awk '/^test result:/ { for (i = 1; i <= NF; i++) { if ($(i) ~ /^passed;?$/) p += $(i-1);
         if ($(i) ~ /^failed;?$/) f += $(i-1); if ($(i) ~ /^ignored;?$/) g += $(i-1) } b++ }
       END { printf "%d %d %d %d\n", p, f, g, b }' "$1"
}
binaries() { # <log> : "<target> passed failed ignored" per test binary
  # cargo's stderr header ("Running X") can land before the previous binary's stdout summary, so the
  # n-th "test result:" line is paired with the n-th header, not with the latest one
  awk '/^ +Running / {h[++nh] = $2} /^ +Doc-tests / {h[++nh] = "doc-tests"}
       /^test result:/ { for (i = 1; i <= NF; i++) { if ($(i) ~ /^passed;?$/) p = $(i-1); if ($(i) ~ /^failed;?$/) f = $(i-1);
         if ($(i) ~ /^ignored;?$/) g = $(i-1) } nr++; print (h[nr] == "" ? "binary#" nr : h[nr]), p, f, g }' "$1"
}
panics() { # <log> <test name> : the panic text block cargo printed for a failed test
  awk -v t="$2" '$0 == "---- " t " stdout ----" {on = 1; next} on && (/^---- / || /^failures:$/) {exit} on && NF' "$1"
}
compile_errors() { # <log> : first rustc errors (a tree that does not build has no test result lines)
  grep -E -m 12 -A3 '^error(\[E[0-9]+\])?:' "$1"
}
state() { # <head|red|base|merged> : reset the scratch clone to a tree state
  git -C "$SRC" checkout -q -f --detach "$HEAD_" && git -C "$SRC" clean -q -fdx -- crates/execution || return 1
  case $1 in
    head) ;;
    base) git -C "$SRC" checkout -q -f --detach "$BASE" ;;
    red)
      cp "$SRC/$C/fastlane_primary.rs" "$OUT/fastlane_primary.head.rs"
      cp "$SRC/$C/nav_overlay_tests.rs" "$OUT/nav_overlay_tests.head.rs"
      git -C "$SRC" checkout -q -f --detach "$BASE" || return 1
      local f; for f in $PR_TEST_FILES; do git -C "$SRC" show "$HEAD_:$f" >"$SRC/$f" || return 1; done
      # nav_overlay_tests.rs: base file + the PR's one new test fn (its other 2 hunks only adapt the
      # Chain helper to the new apply_asset_operation signature, which base does not have)
      python3 -I - "$OUT/nav_overlay_tests.head.rs" "$SRC/$C/nav_overlay_tests.rs" <<'PY' || return 1
import sys
head, base = open(sys.argv[1]).read(), open(sys.argv[2]).read()
start = head.index("#[test]\nfn fee_schedule_v1_reserve_checks_cutoff_before_proof() {\n")
end = head.index("#[test]\nfn n17_lag_eviction_restore_corruption() {\n")
anchor = "#[test]\nfn n17_lag_eviction_restore_corruption() {\n"
assert base.count(anchor) == 1
open(sys.argv[2], "w").write(base.replace(anchor, head[start:end] + anchor))
print(f"red nav_overlay_tests.rs: base + PR test fn ({head[start:end].count(chr(10))} lines) before n17_lag_eviction_restore_corruption")
PY
      awk '/^\/\/\/ Quote both deposit forms/ {on = 1} on {print} on && /^}$/ {exit}' \
        "$OUT/fastlane_primary.head.rs" >"$OUT/deposit_floor_v1.head.rs"
      python3 -I "$HERE/red-shim.py" "$SRC/$C" "$OUT/deposit_floor_v1.head.rs" ;;
    merged) git -C "$SRC" checkout -q -f --detach "$MAIN" &&
      git -C "$SRC" -c user.name=pr780-review -c user.email=review@invalid merge -q --no-ff --no-edit "$HEAD_" ;;
    *) return 1 ;;
  esac
}
add_edge() { # insert the two review-only edge files (see their headers); prints the inserted lines
  cp "$HERE/tests/pr780_edge.rs" "$SRC/$C/pr780_edge.rs" &&
  cp "$HERE/tests/pr780_edge_deposit.rs" "$SRC/$C/pr780_edge_deposit.rs" &&
  printf '\nmod pr780_edge {\n    use super::*;\n    include!("pr780_edge.rs");\n}\n' >>"$SRC/$C/tests.rs" &&
  printf '\nmod pr780_edge_deposit {\n    use super::*;\n    include!("pr780_edge_deposit.rs");\n}\n' >>"$SRC/$C/train_a_regression_tests.rs" &&
  git -C "$SRC" diff -U0 -- "$C/tests.rs" "$C/train_a_regression_tests.rs" | grep -E '^(\+\+\+|\+[^+])' | sed 's/^/EDGE_SHIM /'
}
live_nodes() { # read-only: name, state, start time of local postfiatd containers (no exec)
  docker ps -a --filter name=postfiatd --format '{{.Names}}' | sort | while read -r c; do
    docker inspect -f '{{.Name}} {{.State.Status}} {{.State.StartedAt}} restarts={{.RestartCount}}' "$c"
  done
}
prstatus() { # <res file> <test suffix> : status of the PR test whose full name ends with the suffix
  awk -v t="$2" '{n = $2; if (n == t || substr(n, length(n) - length(t) - 1) == "::" t) {print $1; exit}}' "$1"
}
show_run() { # <label> <log> : totals per binary + the 5 PR tests + failing tests with panic text
  local label=$1 log=$2 t s
  read -r P F G B < <(totals "$log")
  echo "RUN $label passed=$P failed=$F ignored=$G result_lines=$B"
  [ "$B" = 0 ] && { echo "RUN $label built no test binary:"; compile_errors "$log" | sed "s/^/  BUILD $label /"; }
  binaries "$log" | sed "s/^/BIN $label /"
  results "$log" >"$log.res"
  while read -r t; do
    s=$(prstatus "$log.res" "${t##*::}"); echo "PRTEST $label ${s:-NOT_RUN} $t"
  done <<<"$PR_TESTS"
  awk '$1 == "FAILED" {print $2}' "$log.res" | while read -r t; do
    echo "FAILED $label $t"; panics "$log" "$t" | head -8 | sed "s/^/  PANIC $label /"
  done
}
cases() { # <log> : the PR780_CASE lines the edge tests printed
  grep -o 'PR780_CASE .*' "$1" | sort -u
}

step "1. guard, pins, environment"
BEFORE=$(live_nodes); echo "# live node containers (before):"; echo "${BEFORE:-<none>}"
git clone -q --no-checkout "$REPO" "$SRC" || exit 2
for c in "$BASE" "$HEAD_" "$MAIN"; do
  git -C "$SRC" cat-file -e "$c^{commit}" 2>/dev/null ||
    git -C "$SRC" fetch -q https://github.com/postfiatorg/postfiatl1v2.git "$MAIN" pull/780/head 2>/dev/null
  git -C "$SRC" cat-file -e "$c^{commit}" 2>/dev/null; check $? "commit $c present"
done
[ "$(git -C "$SRC" merge-base "$HEAD_" "$MAIN")" = "$BASE" ] || [ "$(git -C "$SRC" merge-base "$HEAD_" "$BASE")" = "$BASE" ]
check $? "PR head descends from merge base $BASE"
echo "main for the trial merge: $MAIN (merge-base with head: $(git -C "$SRC" merge-base "$HEAD_" "$MAIN"))"
git -C "$SRC" log --format='PR commit %H %ad %s' --date=iso-strict "$BASE..$HEAD_"
git -C "$SRC" diff --stat "$BASE" "$HEAD_"
docker image inspect "$IMG" >/dev/null 2>&1; check $? "image $IMG present locally (never pulled by this script)"
echo "image id: $(docker image inspect -f '{{.Id}}' "$IMG" 2>/dev/null)"
state head; check $? "checkout head"
cat "$SRC/rust-toolchain.toml"
cargo_c bridge cargo fetch --locked >"$OUT/fetch.log" 2>&1; rc=$?; tail -3 "$OUT/fetch.log"
check $rc "cargo fetch --locked (head lockfile; toolchain per rust-toolchain.toml)"
cargo_c none cargo --version; cargo_c none rustc --version; cargo_c none cargo fmt --version
for f in entrypoints.rs nft_escrow_asset_execution.rs nav_sp1_verifier.rs fastlane_primary.rs fastswap_bridge.rs fees_offer_planning.rs; do
  echo "sha256 head $C/$f $(sha256sum <"$SRC/$C/$f" | cut -d' ' -f1)"
done
for f in tests/pr780_edge.rs tests/pr780_edge_deposit.rs mutants.py red-shim.py; do
  echo "sha256 review $f $(sha256sum <"$HERE/$f" | cut -d' ' -f1)"
done

step "2. red/green: the PR's 5 tests on red, head, merged (default and new-devnet-accounts)"
for t in red head merged; do
  state "$t"; check $? "tree $t ready (HEAD $(git -C "$SRC" rev-parse HEAD))"
  [ "$t" = red ] && git -C "$SRC" status --short | sed 's/^/RED_TREE /'
  for fs in default nda; do
    rc=$(pr_named "$OUT/pr-$t-$fs.log" "$fs"); echo "cargo test ($t, $fs) rc=$rc"
    show_run "pr-$t-$fs" "$OUT/pr-$t-$fs.log"
  done
done
nok() { # <res file> : how many of the 5 PR tests are ok
  local x n=0; while read -r x; do [ "$(prstatus "$1" "${x##*::}")" = ok ] && n=$((n + 1)); done <<<"$PR_TESTS"; echo "$n"
}
for fs in default nda; do
  want=5; [ "$fs" = default ] && want=4   # root_profile_fastlane is compiled only with new-devnet-accounts
  for t in head merged; do
    read -r P F _ B < <(totals "$OUT/pr-$t-$fs.log")
    NOK=$(nok "$OUT/pr-$t-$fs.log.res")
    echo "$t $fs: PR tests ok=$NOK (want $want), selected tests passed=$P failed=$F"
    [ "$F" = 0 ] && [ "$NOK" = "$want" ]; check $? "$t $fs: the $want compiled PR tests pass, nothing selected fails"
  done
  read -r P F _ B < <(totals "$OUT/pr-red-$fs.log")
  [ "$B" -gt 0 ] && [ "$F" -gt 0 ]; check $? "red $fs: builds and at least one PR test fails (failed=$F)"
done

step "3. head: full $PKG lib unittests and root_profile_fastlane binaries; cargo fmt --all -- --check"
state head
for fs in default nda; do
  rc=$(crate_test "$OUT/full-head-$fs.log" "$fs" --lib --test root_profile_fastlane); echo "cargo test --lib --test root_profile_fastlane ($fs) rc=$rc"
  show_run "full-head-$fs" "$OUT/full-head-$fs.log" | grep -v '^PRTEST'
  read -r P F G B < <(totals "$OUT/full-head-$fs.log")
  [ "$rc" = 0 ] && [ "$F" = 0 ] && [ "$B" = 2 ]; check $? "head $fs: lib + root_profile_fastlane passed=$P failed=0 ignored=$G (2 binaries)"
done
cargo_c none cargo fmt --all -- --check >"$OUT/fmt.log" 2>&1; rc=$?
NWARN=$(grep -c "^Warning: can't set .*unstable features are only available in nightly channel" "$OUT/fmt.log")
OTHER=$(grep -vc "^Warning: can't set .*unstable features are only available in nightly channel" "$OUT/fmt.log")
echo "cargo fmt --all -- --check rc=$rc, output lines=$(wc -l <"$OUT/fmt.log"): nightly-option warnings=$NWARN, other lines=$OTHER"
grep -v "^Warning: can't set .*unstable features" "$OUT/fmt.log" | sed -n '1,40p'
[ "$rc" = 0 ] && [ "$OTHER" = 0 ]; check $? "head is rustfmt clean (rc 0, no diff lines)"

step "4. review-only edge tests (19 cases) at head and red, both feature sets"
for t in head red; do
  for fs in default nda; do
    state "$t" >/dev/null && add_edge; check $? "$t $fs: edge tests inserted"
    rc=$(crate_test "$OUT/edge-$t-$fs.log" "$fs" --lib pr780_edge -- --show-output --test-threads=1)
    echo "cargo test pr780_edge ($t, $fs) rc=$rc"
    results "$OUT/edge-$t-$fs.log" >"$OUT/edge-$t-$fs.res"
    read -r P F _ B < <(totals "$OUT/edge-$t-$fs.log"); echo "EDGE_RUN $t $fs passed=$P failed=$F result_lines=$B"
    [ "$B" = 0 ] && compile_errors "$OUT/edge-$t-$fs.log" | sed "s/^/  BUILD edge-$t-$fs /"
    cases "$OUT/edge-$t-$fs.log" | sed "s/^/CASE $t $fs /"
  done
done
printf 'EDGE_TABLE %-4s %-8s %-7s %-7s %-7s %s\n' id features head red expected_red name
for fs in default nda; do
  for id in $EDGE_IDS; do
    name=$(awk -v p="::${id}_" 'index($2, p) {print $2; exit}' "$OUT/edge-head-$fs.res")
    h=$(awk -v n="$name" '$2 == n {print $1}' "$OUT/edge-head-$fs.res")
    r=$(awk -v n="$name" '$2 == n {print $1}' "$OUT/edge-red-$fs.res")
    exp=ok; grep -qw "$id" <<<"$EDGE_RED_FAIL" && exp=FAILED
    printf 'EDGE_TABLE %-4s %-8s %-7s %-7s %-7s %s\n' "$id" "$fs" "${h:-MISSING}" "${r:-MISSING}" "$exp" "$name"
    [ "$h" = ok ] && [ "$r" = "$exp" ]; check $? "edge $id $fs: head ok, red $exp"
  done
done
for t in head red; do for fs in default nda; do
  awk '$1 == "FAILED" {print $2}' "$OUT/edge-$t-$fs.res" | while read -r n; do
    panics "$OUT/edge-$t-$fs.log" "$n" | grep -v '^PR780_CASE' | head -4 | sed "s/^/  PANIC edge-$t-$fs $n /"
  done
done; done

step "5. mutants (mutants.py) on head + edge tests; PR tests + edge tests per mutant (nda and default)"
state head >/dev/null && add_edge >/dev/null; cp -a "$SRC/$C" "$OUT/src.head"
python3 -I "$HERE/mutants.py" list "$OUT/src.head" | sed 's/^/MUTANT_DEF /'
mut_run() { # <log> <fs> : the 5 PR tests + the edge tests in one cargo call
  pr_named "$1" "$2" pr780_edge
}
for fs in default nda; do
  rc=$(mut_run "$OUT/mut-baseline-$fs.log" "$fs"); read -r P F _ _ < <(totals "$OUT/mut-baseline-$fs.log")
  echo "MUTANT baseline $fs (head + edge, unmutated) rc=$rc passed=$P failed=$F"
  [ "$rc" = 0 ] && [ "$F" = 0 ] && [ "$P" -gt 0 ]; check $? "unmutated baseline $fs passes ($P)"
done
nm=0; killed=0; edge_only=0
for id in $(python3 -I "$HERE/mutants.py" list "$OUT/src.head" | cut -f1); do
  nm=$((nm + 1)); : >"$OUT/kills-$id"
  rm -rf "${SRC:?}/$C" && cp -a "$OUT/src.head" "$SRC/$C"
  f=$(python3 -I "$HERE/mutants.py" apply "$id" "$SRC/$C"); check $? "$id applied exactly once ($f)"
  diff -U0 "$OUT/src.head/$f" "$SRC/$C/$f" | grep -E '^(@@|[-+][^-+])' | sed "s/^/MUTANT $id /"
  built=1
  for fs in nda default; do
    rc=$(mut_run "$OUT/mut-$id-$fs.log" "$fs"); read -r P F _ B < <(totals "$OUT/mut-$id-$fs.log")
    if [ "$B" = 0 ]; then
      echo "MUTANT $id $fs rc=$rc did not build/run"; compile_errors "$OUT/mut-$id-$fs.log" | sed "s/^/  BUILD $id /"; built=0; continue
    fi
    echo "MUTANT_RUN $id $fs rc=$rc passed=$P failed=$F"
    results "$OUT/mut-$id-$fs.log" | awk -v fs="$fs" '$1 == "FAILED" {print fs, $2}' >>"$OUT/kills-$id"
  done
  [ "$built" = 1 ]; check $? "$id builds and runs in both feature sets"
  k=$(wc -l <"$OUT/kills-$id")
  ke=$(grep -c '::pr780_edge' "$OUT/kills-$id")
  kp=$(awk '{print $2}' "$OUT/kills-$id" | while read -r n; do
         for x in $PR_FILTERS; do [ "${n##*::}" = "$x" ] && echo "$n"; done; done | wc -l)
  ko=$((k - ke - kp))
  verdict=SURVIVED; [ "$k" -gt 0 ] && verdict=KILLED && killed=$((killed + 1))
  only=""; [ "$k" -gt 0 ] && [ "$kp" = 0 ] && [ "$ko" = 0 ] && only=" EDGE_ONLY" && edge_only=$((edge_only + 1))
  echo "MUTANT_RESULT $id -> $verdict by pr_tests=$kp edge=$ke other=$ko$only"
  sed "s/^/  KILL $id /" "$OUT/kills-$id"
done
rm -rf "${SRC:?}/$C" && cp -a "$OUT/src.head" "$SRC/$C"
echo "MUTANTS total=$nm killed=$killed survived=$((nm - killed)) killed_only_by_edge_tests=$edge_only"
[ "$nm" -ge 6 ]; check $? "at least 6 mutants ($nm)"
[ "$killed" = "$nm" ]; check $? "every mutant killed ($killed/$nm)"

step "6. live nodes untouched"
AFTER=$(live_nodes); echo "# live node containers (after):"; echo "${AFTER:-<none>}"
[ "$BEFORE" = "$AFTER" ]; check $? "live node containers unchanged (name, state, start time, restarts)"

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
