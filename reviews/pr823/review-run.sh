#!/usr/bin/env bash
# Independent Linux review of postfiatorg/postfiatl1v2 PR #823 (bradsbots, "Keep transfer fee quotes working
# while a committed root control is pending", fixes #822): transfer_fee_quote's retry in
# crates/node/src/lifecycle_queries.rs, seven new tests in crates/node/src/tests/
# transfer_fee_quote_pending_root_control.rs (registered under feature new-devnet-accounts), a tracker note.
# Scope: crate postfiat-node lib tests only. No live network, no devnet or six-validator replay, nothing pushed
# upstream; live postfiatd containers are only read (docker inspect).
# Usage: review-run.sh <postfiatl1v2 clone> <scratch dir>
#   <postfiatl1v2 clone>  any clone of postfiatorg/postfiatl1v2 (missing pinned commits are fetched)
#   <scratch dir>         new or empty dir; one private clone per tree is made there ($1 is never modified)
# Env: STEPS="1 2 3 4 5 6 7 8" (default all). The fresh-clone replay uses STEPS="1 3 5" (pins + hashes,
#      red/green, scratch probes).
# Cargo runs only in throwaway rust:1.95.0-bookworm containers (--rm, memory-capped, nice 15). Only the
# dependency fetch of step 1 uses the network; every build and test runs with --network none --offline.
# Trees (each its own clone + target dir):
#   base = 3fe5f550 (PR base = merge base with main); red = base + the PR's new test file + its two-line
#          lib_tests.rs registration (no production change); later red + probe.rs
#   head = ca1c408c (PR head); later head + probe.rs
#   mut  = head + one mutants.py mutant at a time (+ probe.rs, so the retention probe is reported per mutant)
#   merge = main 9636b309 with head merged locally (git merge --no-ff --no-edit, never pushed)
# Profiles: "feat" = cargo test --features new-devnet-accounts --lib (debug profile: a release build of the
#   postfiat-node lib tests was OOM-killed at a 5 GB cap on this host); "dbg" = cargo test --lib (default
#   features; the PR's test module is not compiled there).
# Every build sets CARGO_PROFILE_DEV_DEBUG=0 (no debuginfo): with debuginfo=2 the postfiat-node lib test
# crate was OOM-killed at a 4.5 GB cap. It changes no code, feature or test, only the debug symbols.
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0. Observations that are
# recorded rather than graded (which tests fail at base, survivors) print as OBS lines.
set -uo pipefail
export TZ=UTC LC_ALL=C

BASE=3fe5f55011e4af5ad185bbe72455d6824f6982ce   # PR #823 base = merge base with main
HEAD_=ca1c408cf79106b59f341ed19a4559a50445955a  # PR #823 head
MAIN=9636b309e1fab4521185a3aabf412557e8fbe246   # postfiatl1v2 main (card pin)
IMG=rust:1.95.0-bookworm
MEM=${MEM:-4500m}; CPUS=${CPUS:-3}; BUILD_JOBS=${BUILD_JOBS:-2}
CACHE=${PR823_CACHE:-$HOME/.cache/pr823}
RUSTUP_DIR=$CACHE/rustup; CARGO_DIR=$CACHE/cargo
HERE=$(cd "$(dirname "$0")" && pwd)
F=crates/node/src/lifecycle_queries.rs
TF=crates/node/src/tests/transfer_fee_quote_pending_root_control.rs
LT=crates/node/src/lib_tests.rs
DOC=docs/status/payment-performance-tracker.md
PKG=postfiat-node
MOD=tests::transfer_fee_quote_pending_root_control
TESTS="transfer_fee_quote_works_while_a_committed_appointment_is_still_listed
the_appointing_account_quotes_the_same_before_and_after_cleanup
a_committed_root_payment_still_listed_is_not_counted_for_its_sender
a_committed_appointment_and_payment_beside_a_live_payment_quote_as_after_cleanup
a_root_sequence_gap_behind_a_committed_appointment_still_fails
a_root_control_for_another_epoch_behind_a_committed_appointment_still_fails
a_committed_prepaid_key_replacement_still_listed_does_not_block_quotes"
GUARDS="a_root_sequence_gap_behind_a_committed_appointment_still_fails
a_root_control_for_another_epoch_behind_a_committed_appointment_still_fails"
RETAIN=pr823_probe_next_root_sequence_is_retained
STEPS=${STEPS:-1 2 3 4 5 6 7 8}
PROFILES=${PROFILES:-feat dbg}            # step 2 builds and step 6 suites
CHUNK=${CHUNK:-50}; CHUNK_TIMEOUT=${CHUNK_TIMEOUT:-7200}; ALONE_TIMEOUT=${ALONE_TIMEOUT:-1800}
MUTANTS=${MUTANTS:-all}                   # dev only: e.g. "M3 M7" (the at-least-5 check then fails)
SUITE_LIMIT=${SUITE_LIMIT:-0}             # dev only: run just the first N listed tests (0 = all)

[ $# -eq 2 ] || { echo "usage: $0 <postfiatl1v2 clone> <scratch dir>" >&2; exit 2; }
for tool in git docker python3 sha256sum grep awk sed sort uniq wc cmp diff; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
REPO=$(cd "$1" && pwd) || exit 2
mkdir -p "$2" && SCR=$(cd "$2" && pwd) || exit 2
[ -z "$(ls -A "$SCR")" ] || { echo "scratch dir not empty" >&2; exit 2; }
mkdir -p "$RUSTUP_DIR" "$CARGO_DIR" "$SCR/out"
OUT=$SCR/out

fails=0
check() { # <0|1> <text>
  if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi
}
want() { grep -qw "$1" <<<" $STEPS "; }
step() { echo; echo "## $*  ($(date -u +%FT%TZ))"; }
tree() { echo "$SCR/$1"; }
docker_c() { # <net> <tree> <workdir under /src> <env...> -- <cmd...>
  local net=$1 t=$2 wd=$3; shift 3
  local envs=()
  while [ "$1" != -- ]; do envs+=(-e "$1"); shift; done; shift
  mkdir -p "$SCR/target-$t/tmp"
  docker run --rm --network "$net" --cpus "$CPUS" --memory "$MEM" --memory-swap "$MEM" \
    --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -e RUSTUP_HOME=/rustup -e CARGO_HOME=/cargo -e CARGO_TARGET_DIR=/target -e TMPDIR=/target/tmp \
    -e CARGO_BUILD_JOBS="$BUILD_JOBS" -e CARGO_INCREMENTAL=0 -e CARGO_TERM_COLOR=never -e CARGO_PROFILE_DEV_DEBUG=0 \
    -e PATH=/usr/local/cargo/bin:/usr/bin:/bin "${envs[@]}" \
    -v "$RUSTUP_DIR:/rustup" -v "$CARGO_DIR:/cargo" -v "$SCR/target-$t:/target" -v "$(tree "$t"):/src" \
    -v "$OUT:/out" -w "/src$wd" "$IMG" nice -n 15 "$@"
}
cargo_c() { local net=$1 t=$2; shift 2; docker_c "$net" "$t" "" -- "$@"; }
pflags() { [ "$1" = feat ] && echo "--features new-devnet-accounts"; }
build() { # <tree> <feat|dbg> <log> : builds the lib test binary; prints "rc compiled_crate(0|1) binary-path-in-container"
  local t=$1 p=$2 log=$3 rc bin
  # shellcheck disable=SC2046
  cargo_c none "$t" cargo test --locked --offline -p "$PKG" $(pflags "$p") --lib --no-run >"$log" 2>&1; rc=$?
  bin=$(sed -n -E 's/.*Executable unittests src\/lib\.rs \((.*)\)$/\1/p' "$log" | tail -1)
  echo "$rc $(grep -c "Compiling $PKG v" "$log") /${bin#*/}"
}
runbin() { # <tree> <bin> <env...> -- <test args...> : run a built test binary (cwd = crate dir, as cargo does)
  local t=$1 b=$2; shift 2
  local envs=()
  while [ "$1" != -- ]; do envs+=("$1"); shift; done; shift
  docker_c none "$t" /crates/node "${envs[@]}" -- "$b" "$@"
}
runtimed() { # <tree> <bin> <seconds> <test args...> : like runbin, with a timeout INSIDE the container
  local t=$1 b=$2 sec=$3; shift 3        # (124 = timed out, 137 = killed, 101 = test failures)
  docker_c none "$t" /crates/node -- timeout -k 30 "$sec" "$b" "$@"
}
lib_results() { # <log...> : "<status> <name>" per test line (libtest may append ", <reason>" to ignored)
  sed -n -E 's/^test (.+) \.\.\. (ok|FAILED|ignored)(, .*)?$/\2 \1/p' "$@" | sort -k2
}
totals() { # <log> : passed failed ignored result_lines
  awk '/^test result:/ { for (i = 1; i <= NF; i++) { if ($(i) ~ /^passed;?$/) p += $(i-1);
         if ($(i) ~ /^failed;?$/) f += $(i-1); if ($(i) ~ /^ignored;?$/) g += $(i-1) } b++ }
       END { printf "%d %d %d %d\n", p, f, g, b }' "$1"
}
panic_of() { # <log> <test> : panic location + message printed for a failed test
  awk -v t="$2" '$0 == "---- " t " stdout ----" {on = 1; next} on && (/^---- / || /^failures:$/) {exit} on && NF' "$1" | head -6
}
seven() { # <tree> <bin> <label> [extra test names...] : run the 7 PR tests (+ extras) exact, print one line each
  local t=$1 b=$2 label=$3; shift 3
  local names=() n
  for n in $TESTS "$@"; do names+=("$MOD::$n"); done
  runbin "$t" "$b" -- --exact "${names[@]}" --test-threads=1 >"$OUT/seven-$label.log" 2>&1
  echo "SEVEN $label rc=$? totals(passed failed ignored lines)=$(totals "$OUT/seven-$label.log")"
  for n in $TESTS "$@"; do
    s=$(lib_results "$OUT/seven-$label.log" | awk -v x="$MOD::$n" '$2 == x {print $1}')
    echo "T $label ${s:-MISSING} $n"
    [ "$s" = FAILED ] && panic_of "$OUT/seven-$label.log" "$MOD::$n" | sed "s/^/  PANIC $label $n /"
  done
}
status_of() { # <label> <test> : ok | FAILED | MISSING
  local s; s=$(lib_results "$OUT/seven-$1.log" | awk -v x="$MOD::$2" '$2 == x {print $1}'); echo "${s:-MISSING}"
}
live_nodes() { # read-only: name, state, start time of local postfiatd containers (no exec)
  docker ps -a --filter name=postfiatd --format '{{.Names}}' | sort | while read -r c; do
    docker inspect -f '{{.Name}} {{.State.Status}} {{.State.StartedAt}} restarts={{.RestartCount}}' "$c"
  done
}
has_pins() { # <dir> : every pinned commit (base, head, main) is in the clone
  local c
  for c in "$BASE" "$HEAD_" "$MAIN"; do git -C "$1" cat-file -e "$c^{commit}" 2>/dev/null || return 1; done
}
clone_tree() { # <name> <commit> ; every tree gets all three pins (make_red reads the head blob in the base tree)
  git clone -q --no-checkout "$REPO" "$(tree "$1")" &&
    { has_pins "$(tree "$1")" ||
      git -C "$(tree "$1")" fetch -q https://github.com/postfiatorg/postfiatl1v2.git "$MAIN" pull/823/head; } &&
    git -C "$(tree "$1")" checkout -q --detach "$2"
}
treediff() { # <tree> <label>
  git -C "$(tree "$1")" status --short | sed "s/^/TREE $2 status /"
  git -C "$(tree "$1")" diff --numstat | sed "s/^/TREE $2 numstat /"
}
make_red() { # base tree -> red: the PR's test file + its lib_tests.rs registration, no production change
  local B; B=$(tree base)
  git -C "$B" checkout -q -f --detach "$BASE" && git -C "$B" clean -qfd &&
    git -C "$B" show "$HEAD_:$TF" >"$B/$TF" &&
    git -C "$B" diff "$BASE" "$HEAD_" -- "$LT" | git -C "$B" apply -
}
add_probe() { # <tree> : append probe.rs to the scratch copy of the PR test file
  python3 -I - "$(tree "$1")/$TF" "$HERE/probe.rs" <<'PY'
import sys
path, probe = sys.argv[1], open(sys.argv[2], encoding="utf-8").read()
text = open(path, encoding="utf-8", newline="").read()
assert "pr823_probe" not in text and text.endswith("}\n") and probe.endswith("\n")
open(path, "w", encoding="utf-8", newline="").write(text + probe)
PY
}

BEFORE=$(live_nodes)
declare -A BIN

step "1. pins, environment, review-file hashes, dependency fetch"
echo "# live node containers (before):"; echo "${BEFORE:-<none>}"
echo "steps: $STEPS profiles: $PROFILES mutants: $MUTANTS MEM=$MEM CPUS=$CPUS BUILD_JOBS=$BUILD_JOBS"
for f in review-run.sh mutants.py probe.rs; do
  echo "sha256 review $f $(sha256sum <"$HERE/$f" | cut -d' ' -f1)"
done
clone_tree base "$BASE"; check $? "base tree at $BASE"
has_pins "$(tree base)"; check $? "base tree holds base, head and main commits"
clone_tree head "$HEAD_"; check $? "head tree at $HEAD_"
has_pins "$(tree head)"; check $? "head tree holds base, head and main commits"
H=$(tree head)
git -C "$H" cat-file -e "$MAIN^{commit}" 2>/dev/null || git -C "$H" fetch -q https://github.com/postfiatorg/postfiatl1v2.git "$MAIN"
# local refs, so later clones of the head tree (mut, merge) carry main and head
git -C "$H" update-ref refs/heads/review-main "$MAIN" && git -C "$H" update-ref refs/heads/review-head "$HEAD_"
check $? "local refs review-main -> $MAIN, review-head -> $HEAD_ in the head tree"
for c in "$BASE" "$HEAD_" "$MAIN"; do git -C "$H" cat-file -e "$c^{commit}"; check $? "commit $c present"; done
MB=$(git -C "$H" merge-base "$HEAD_" "$MAIN"); echo "merge-base(head, main) = $MB"
[ "$MB" = "$BASE" ]; check $? "merge base of head and main is the pinned base"
git -C "$H" log --format='PR commit %H %cd %s' --date=iso-strict-local "$BASE..$HEAD_"
git -C "$H" diff --numstat "$BASE" "$HEAD_" | sed 's/^/PR numstat /'
[ "$(git -C "$H" diff --name-only "$BASE" "$HEAD_" | sort | tr '\n' ' ')" = "$(printf '%s\n' "$LT" "$F" "$TF" "$DOC" | sort | tr '\n' ' ')" ]
check $? "PR changes exactly four files: $LT $F $TF $DOC"
git -C "$H" diff --name-only "$BASE" "$MAIN" -- crates/node | sed 's/^/main-since-base crates\/node /'
for f in "$F" "$TF" "$LT"; do
  echo "sha256 head $f $(git -C "$H" show "$HEAD_:$f" | sha256sum | cut -d' ' -f1)"
done
grep -c '^#\[test\]' <(git -C "$H" show "$HEAD_:$TF") | sed 's/^/PR test file #[test] count /'
[ "$(git -C "$H" show "$HEAD_:$TF" | grep -c '^#\[test\]')" = 7 ]; check $? "PR test file has exactly 7 tests"
python3 -I "$HERE/mutants.py" check <(git -C "$H" show "$HEAD_:$F"); check $? "every mutant matches head exactly once"
docker image inspect "$IMG" >/dev/null 2>&1; check $? "image $IMG present locally (never pulled by this script)"
echo "image id: $(docker image inspect -f '{{.Id}}' "$IMG" 2>/dev/null)"
cat "$H/rust-toolchain.toml"
for t in base head; do
  cargo_c bridge "$t" cargo fetch --locked >"$OUT/fetch-$t.log" 2>&1; check $? "cargo fetch --locked ($t)"
done
cargo_c none head cargo --version; cargo_c none head rustc --version

if want 2; then
step "2. builds: lib test binaries, base and head, profiles: $PROFILES (feat = debug + new-devnet-accounts, dbg = default features, debug)"
for t in base head; do for p in $PROFILES; do
  read -r rc comp bin < <(build "$t" "$p" "$OUT/build-$t-$p.log")
  BIN[$t-$p]=$bin
  echo "BUILD $t $p rc=$rc compiled_$PKG=$comp bin=$bin"
  [ "$rc" = 0 ] && [ "$comp" -ge 1 ] && [ -n "$bin" ]; check $? "$t $p lib test binary built"
done; done
fi

if want 3; then
step "3. the seven new tests: green at head, then on the red tree (base + test file + registration only)"
[ -n "${BIN[head-feat]:-}" ] || { read -r _ _ b < <(build head feat "$OUT/build-head-feat.log"); BIN[head-feat]=$b; }
seven head "${BIN[head-feat]}" head
n_ok=0; for n in $TESTS; do [ "$(status_of head "$n")" = ok ] && n_ok=$((n_ok + 1)); done
[ "$n_ok" = 7 ]; check $? "head: all seven new tests pass ($n_ok/7)"
make_red; check $? "red tree built (base + $TF + $LT registration)"
treediff base red
git -C "$(tree base)" diff -U0 -- "$LT" | grep -E '^[-+][^-+]' | sed 's/^/TREE red lib_tests /'
git -C "$(tree base)" diff --quiet "$BASE" -- "$F"; check $? "red tree: $F identical to base"
read -r rc comp b < <(build base feat "$OUT/build-red.log"); echo "BUILD red rc=$rc compiled_$PKG=$comp bin=$b"
[ "$rc" = 0 ] && [ "$comp" -ge 1 ]; check $? "red tree builds (crate recompiled)"
seven base "$b" red
n_fail=0; for n in $TESTS; do [ "$(status_of red "$n")" = FAILED ] && n_fail=$((n_fail + 1)); done
for n in $TESTS; do [ "$(status_of red "$n")" = MISSING ] && echo "MISSING red $n"; done
n_ran=$(for n in $TESTS; do status_of red "$n"; done | grep -cv MISSING)
[ "$n_ran" = 7 ]; check $? "red: all seven tests ran ($n_ran/7)"
echo "OBS red: $n_fail of 7 new tests fail at base; all seven fail at base: $([ "$n_fail" = 7 ] && echo yes || echo no)"
for n in $GUARDS; do echo "OBS red guard $n -> $(status_of red "$n")"; done
for n in $TESTS; do
  case " $(tr '\n' ' ' <<<"$GUARDS") " in *" $n "*) continue ;; esac
  [ "$(status_of red "$n")" = FAILED ]; check $? "red: non-guard test fails at base: $n"
done
git -C "$(tree base)" checkout -q -f --detach "$BASE"; git -C "$(tree base)" clean -qfd
fi

if want 4; then
step "4. lifecycle_queries.rs mutants (mutants.py), each on head + probe.rs; the seven tests + the retention probe"
M=$(tree mut)
[ -d "$M" ] || { git clone -q --no-checkout "$H" "$M" && git -C "$M" checkout -q --detach "$HEAD_"; }
python3 -I "$HERE/mutants.py" list | sed 's/^/MUTANT_DEF /'
nk=0; killed=0; ns=0; surv_ok=0
while IFS=$'\t' read -r -u 3 id expect _; do
  git -C "$M" checkout -q -f --detach "$HEAD_"
  python3 -I "$HERE/mutants.py" apply "$id" "$M/$F"; check $? "$id applied exactly once"
  add_probe mut; check $? "$id: probe appended (scratch)"
  git -C "$M" diff -U0 -- "$F" | grep -E '^(@@|[-+][^-+])' | sed "s/^/MUTANT $id /"
  read -r rc comp b < <(build mut feat "$OUT/build-$id.log")
  [ "$rc" = 0 ] && [ "$comp" -ge 1 ]; check $? "$id builds (crate recompiled, rc=$rc)"
  seven mut "$b" "$id" "$RETAIN" | sed "s/^/MUTANT_TEST /"
  kills=$(for n in $TESTS; do [ "$(status_of "$id" "$n")" = FAILED ] && echo "$n"; done)
  nkills=$(grep -c . <<<"$kills")
  for n in $kills; do echo "  KILLED_BY $id $n"; done
  echo "  PROBE $id $RETAIN -> $(status_of "$id" "$RETAIN")"
  v=SURVIVED; [ "$nkills" -gt 0 ] && v=KILLED
  echo "MUTANT_RESULT $id expect=$expect pr_tests_failed=$nkills -> $v"
  if [ "$expect" = survive ]; then ns=$((ns + 1)); [ "$v" = SURVIVED ] && surv_ok=$((surv_ok + 1))
  else nk=$((nk + 1)); [ "$v" = KILLED ] && killed=$((killed + 1)); fi
done 3< <(python3 -I "$HERE/mutants.py" list | awk -F'\t' -v m=" $MUTANTS " 'm == " all " || index(m, " " $1 " ")')
git -C "$M" checkout -q -f --detach "$HEAD_"
echo "MUTANTS predicted-kill total=$nk killed=$killed; predicted-survive total=$ns survived=$surv_ok"
[ $((nk + ns)) -ge 5 ]; check $? "at least 5 named mutants ($((nk + ns)))"
[ "$killed" = "$nk" ]; check $? "every predicted-kill mutant killed by a PR test ($killed/$nk)"
[ "$surv_ok" = "$ns" ]; check $? "every disclosed survivor survived as predicted ($surv_ok/$ns)"
fi

if want 5; then
step "5. scratch probes: root_sequence()+1 retention at head; base vs head quotes with no committed entry listed"
git -C "$H" checkout -q -f --detach "$HEAD_"; add_probe head; check $? "probe appended to head scratch copy"
read -r rc comp bh < <(build head feat "$OUT/build-head-probe.log"); echo "BUILD head+probe rc=$rc bin=$bh"
[ "$rc" = 0 ] && [ "$comp" -ge 1 ]; check $? "head+probe builds"
runbin head "$bh" -- --exact "$MOD::$RETAIN" --nocapture --test-threads=1 >"$OUT/retain.log" 2>&1; rrc=$?
grep -E 'PROBE_RETAIN|^test result:|panicked at' "$OUT/retain.log"
[ "$rrc" = 0 ] && grep -q '^test result: ok\. 1 passed' "$OUT/retain.log"
check $? "head: a live root payment at root_sequence()+1 is kept in the retry (counted, and ran in the quote ledger)"
rm -rf "$OUT/fixtures"; mkdir -p "$OUT/fixtures"
runbin head "$bh" PR823_FIXTURE_OUT=/out/fixtures/set -- --exact "$MOD::pr823_probe_fixture_dump" --nocapture \
  --test-threads=1 >"$OUT/dump.log" 2>&1; check $? "fixtures written by the head binary"
grep -E 'PROBE_DUMP|^test result:' "$OUT/dump.log"
(cd "$OUT/fixtures/set" && find . -type f | sort | xargs sha256sum) >"$OUT/fixtures.sha256"
sed 's/^/FIXTURE /' "$OUT/fixtures.sha256"
runbin head "$bh" PR823_FIXTURE_IN=/out/fixtures/set -- --exact "$MOD::pr823_probe_quote_fixtures" --nocapture \
  --test-threads=1 >"$OUT/quote-head.log" 2>&1; check $? "head quoted all fixtures"
make_red; add_probe base; check $? "red tree + probe built"
read -r rc comp bb < <(build base feat "$OUT/build-red-probe.log"); echo "BUILD red+probe rc=$rc bin=$bb"
[ "$rc" = 0 ] && [ "$comp" -ge 1 ]; check $? "red+probe builds"
runbin base "$bb" PR823_FIXTURE_IN=/out/fixtures/set -- --exact "$MOD::pr823_probe_quote_fixtures" --nocapture \
  --test-threads=1 >"$OUT/quote-base.log" 2>&1; check $? "base quoted all fixtures"
(cd "$OUT/fixtures/set" && find . -type f | sort | xargs sha256sum) | cmp -s - "$OUT/fixtures.sha256"
check $? "fixture files unchanged by both quote runs"
grep -o 'PROBE_QUOTE .*' "$OUT/quote-head.log" >"$OUT/q-head"; grep -o 'PROBE_QUOTE .*' "$OUT/quote-base.log" >"$OUT/q-base"
echo "quote lines head=$(wc -l <"$OUT/q-head") base=$(wc -l <"$OUT/q-base")"
for t in head base; do
  while read -r l; do
    echo "QUOTE_SHA256 $t $(cut -d' ' -f2,3 <<<"$l") $(cut -d' ' -f4- <<<"$l" | sha256sum | cut -d' ' -f1)"
  done <"$OUT/q-$t"
done
sed -n '1p' "$OUT/q-head" | cut -c1-400 | sed 's/^/QUOTE_SAMPLE head /'
[ "$(wc -l <"$OUT/q-head")" = 4 ] && cmp -s "$OUT/q-head" "$OUT/q-base"
check $? "base and head quote reports byte-identical for 2 fixtures x 2 senders with no committed entry listed"
diff "$OUT/q-base" "$OUT/q-head" | head -10 | sed 's/^/QUOTE_DIFF /'
git -C "$H" checkout -q -f --detach "$HEAD_"
git -C "$(tree base)" checkout -q -f --detach "$BASE"; git -C "$(tree base)" clean -qfd
fi

if want 6; then
step "6. full $PKG --lib suites, base vs head, profiles: $PROFILES (fresh-process chunks of $CHUNK tests, 2 threads)"
# One test process for the whole postfiat-node lib suite was OOM-killed on this class of host after ~3 h (a
# build-up across ~1100 tests, not one test), so every chunk is a fresh process with an in-container timeout;
# a test without a result line after the chunks (killed or timed-out chunk) is re-run alone once; one that still
# has no result is listed (NORESULT) and must be the same in base and head.
echo "chunk=$CHUNK chunk_timeout=${CHUNK_TIMEOUT}s alone_timeout=${ALONE_TIMEOUT}s suite_limit=$SUITE_LIMIT"
for p in $PROFILES; do
  for t in base head; do
    git -C "$(tree "$t")" checkout -q -f --detach "$([ "$t" = base ] && echo "$BASE" || echo "$HEAD_")"
    git -C "$(tree "$t")" clean -qfd
    s=$(date +%s); L=$OUT/full-$t-$p; mkdir -p "$L"
    read -r rc comp b < <(build "$t" "$p" "$L/build.log"); echo "BUILD $t $p rc=$rc compiled_$PKG=$comp bin=$b"
    [ "$rc" = 0 ] && [ -n "$b" ]; check $? "$t $p lib test binary ready (step 6 build is a no-op when step 2 built it)"
    runbin "$t" "$b" -- --list --format terse >"$L/list.raw" 2>"$L/list.err"
    sed -n 's/: test$//p' "$L/list.raw" | sort >"$L/list"
    [ "$SUITE_LIMIT" -gt 0 ] && { head -n "$SUITE_LIMIT" "$L/list" >"$L/list.lim"; mv "$L/list.lim" "$L/list"; }
    NL=$(wc -l <"$L/list"); echo "LIST $t $p tests=$NL"
    [ "$NL" -gt 0 ]; check $? "$t $p: test list not empty ($NL)"
    split -l "$CHUNK" -d -a 3 "$L/list" "$L/chunk-"
    for c in "$L"/chunk-[0-9][0-9][0-9]; do
      k=${c##*-}; mapfile -t names <"$c"; c0=$(date +%s)
      runtimed "$t" "$b" "$CHUNK_TIMEOUT" --exact --test-threads=2 "${names[@]}" >"$c.log" 2>&1 </dev/null; crc=$?
      echo "CHUNK $t $p $k tests=${#names[@]} rc=$crc results=$(lib_results "$c.log" | wc -l) took=$(( $(date +%s) - c0 ))s"
    done
    lib_results "$L"/chunk-[0-9][0-9][0-9].log >"$L/results"
    awk '{print $2}' "$L/results" | sort -u | comm -23 "$L/list" - >"$L/noresult"
    while read -r tn; do
      runtimed "$t" "$b" "$ALONE_TIMEOUT" --exact --test-threads=1 "$tn" >"$L/alone.log.tmp" 2>&1 </dev/null; arc=$?
      ast=$(lib_results "$L/alone.log.tmp" | awk '{print $1}'); echo "ALONE $t $p $tn -> ${ast:-no-result} rc=$arc"
      cat "$L/alone.log.tmp" >>"$L/alone.log"
    done <"$L/noresult"
    rm -f "$L/alone.log.tmp"
    [ -s "$L/noresult" ] && lib_results "$L/alone.log" >>"$L/results"
    sort -k2 -u "$L/results" -o "$L/results"
    awk '{print $2}' "$L/results" | comm -23 "$L/list" - >"$L/missing"
    P=$(grep -c '^ok ' "$L/results"); Fd=$(grep -c '^FAILED ' "$L/results"); G=$(grep -c '^ignored ' "$L/results")
    echo "FULL $t $p listed=$NL passed=$P failed=$Fd ignored=$G rerun_alone=$(wc -l <"$L/noresult") no_result=$(wc -l <"$L/missing") took=$(( $(date +%s) - s ))s"
    sed "s/^/NORESULT $t $p /" "$L/missing"
    awk '$1 == "FAILED" {print $2}' "$L/results" >"$OUT/failset-$t-$p"
    sed "s/^/FAILSET $t $p /" "$OUT/failset-$t-$p"
    while read -r tn; do
      cat "$L"/chunk-[0-9][0-9][0-9].log "$L"/alone.log 2>/dev/null | awk -v t="$tn" '$0 == "---- " t " stdout ----" {on = 1; next}
        on && (/^---- / || /^failures:$/) {exit} on && NF' | head -2 | sed "s/^/  PANIC $t $p $tn /"
    done <"$OUT/failset-$t-$p"
    cp "$L/missing" "$OUT/noresult-$t-$p"
    [ "$P" -gt 0 ]; check $? "$t $p: suite ran ($P passed, $(wc -l <"$L/missing") still without a result after the alone re-run)"
  done
  # A test that ends without a result even alone (e.g. one that outgrows the memory cap or the alone timeout) is
  # graded like a failure: it must end that way in BOTH trees, so the PR adds no hang and removes no result.
  cmp -s "$OUT/noresult-base-$p" "$OUT/noresult-head-$p"
  check $? "$p: base and head no-result sets identical ($(wc -l <"$OUT/noresult-base-$p") without a result)"
  hn=$(grep -c " $MOD::" "$OUT/full-head-$p/results"); bn=$(grep -c " $MOD::" "$OUT/full-base-$p/results")
  want_n=0; [ "$p" = feat ] && want_n=7; [ "$SUITE_LIMIT" -gt 0 ] && want_n=$hn
  echo "FULL $p PR-module tests with a result: head=$hn base=$bn (expected head=$want_n: module is cfg(feature = \"new-devnet-accounts\"))"
  [ "$hn" = "$want_n" ] && [ "$bn" = 0 ]; check $? "$p: PR module present only where expected"
  comm -13 "$OUT/full-base-$p/list" "$OUT/full-head-$p/list" | sed "s/^/LIST_ONLY head $p /"
  comm -23 "$OUT/full-base-$p/list" "$OUT/full-head-$p/list" | sed "s/^/LIST_ONLY base $p /"
  cmp -s "$OUT/failset-base-$p" "$OUT/failset-head-$p"
  check $? "$p: base and head failure sets identical ($(wc -l <"$OUT/failset-base-$p") failing)"
done
fi

if want 7; then
step "7. trial merge of head onto main $MAIN (local only), the seven tests there"
G=$(tree merge)
git clone -q --no-checkout "$H" "$G" && git -C "$G" checkout -q --detach "$MAIN" &&
  [ "$(git -C "$G" rev-parse HEAD)" = "$MAIN" ]; mrc=$?; check $mrc "merge tree at main"
if [ "$mrc" = 0 ]; then
  git -C "$G" -c user.name=review -c user.email=review@invalid merge -q --no-ff --no-edit "$HEAD_" >"$OUT/merge.log" 2>&1
else false; fi
check $? "head merges onto main without conflicts"
echo "merge commit tree: $(git -C "$G" rev-parse 'HEAD^{tree}') parents: $(git -C "$G" log -1 --format=%P)"
[ "$(git -C "$G" log -1 --format=%P)" = "$MAIN $HEAD_" ]; check $? "merge commit parents = main, head"
for f in "$F" "$TF" "$LT"; do
  [ "$(git -C "$G" rev-parse "HEAD:$f")" = "$(git -C "$G" rev-parse "$HEAD_:$f")" ] && echo "MERGE $f = head blob" || echo "MERGE $f differs from head blob"
done
read -r rc comp b < <(build merge feat "$OUT/build-merge.log"); echo "BUILD merge rc=$rc bin=$b"
[ "$rc" = 0 ] && [ "$comp" -ge 1 ]; check $? "merge tree builds"
seven merge "$b" merge
n_ok=0; for n in $TESTS; do [ "$(status_of merge "$n")" = ok ] && n_ok=$((n_ok + 1)); done
[ "$n_ok" = 7 ]; check $? "merge: all seven new tests pass ($n_ok/7)"
fi

if want 8; then
step "8. cargo fmt --check (head) and clippy -D warnings (head and base, warnings by file:line)"
cargo_c none head cargo fmt --all -- --check >"$OUT/fmt.log" 2>&1; rc=$?
NDIFF=$(grep -c '^Diff in' "$OUT/fmt.log")
echo "cargo fmt --all -- --check rc=$rc 'Diff in' lines=$NDIFF"
grep '^Diff in' "$OUT/fmt.log" | sed 's/^/FMT /' | head -20
grep -q "^Diff in /src/\(crates/node/src/lifecycle_queries.rs\|$TF\|$LT\)" "$OUT/fmt.log"; [ $? = 1 ]
check $? "no rustfmt diff in the PR's Rust files"
# -j 1 + --keep-going: with 2 jobs the postfiat-node lib test check was SIGKILLed at the 4.5 GB cap in both
# trees (run 03), and without --keep-going a lint error in one target stops the remaining targets unchecked.
for t in head base; do
  # shellcheck disable=SC2046
  cargo_c none "$t" cargo clippy --locked --offline -j 1 -p "$PKG" $(pflags feat) --all-targets --keep-going -- -D warnings >"$OUT/clippy-$t.log" 2>&1
  rc=$?
  NW=$(grep -cE '^(warning|error)(\[|:)' "$OUT/clippy-$t.log")
  NAT=$(grep -cE '^ *--> ' "$OUT/clippy-$t.log")
  echo "CLIPPY $t rc=$rc warning/error lines=$NW file:line lines=$NAT"
  awk '/^(warning|error)(\[|:)/ {msg = $0} /^ *--> / {print $2 " " msg}' "$OUT/clippy-$t.log" | sort -u | sed "s/^/CLIPPY_AT $t /" | head -40
  grep -E '^error: could not compile|signal: ' "$OUT/clippy-$t.log" | sed "s/^/CLIPPY_STOP $t /" | cut -c1-200 | head -10
  # completed = no compiler killed by a signal, and a nonzero exit is explained by at least one file:line finding
  ! grep -q 'signal: ' "$OUT/clippy-$t.log" && { [ "$rc" = 0 ] || [ "$NAT" -gt 0 ]; }
  check $? "clippy $t ran to completion (no compiler killed, nonzero exit only with file:line findings)"
done
for t in head base; do
  awk '/^(warning|error)(\[|:)/ {msg = $0} /^ *--> / {print $2 " " msg}' "$OUT/clippy-$t.log" | sort -u >"$OUT/clippy-$t-at"
done
cmp -s "$OUT/clippy-head-at" "$OUT/clippy-base-at"
check $? "clippy findings identical at base and head ($(wc -l <"$OUT/clippy-head-at") file:line findings, pre-existing)"
awk '/^ *--> / {print $2}' "$OUT/clippy-head.log" | sed 's/:[0-9:]*$//' | sort -u >"$OUT/clippy-head-files"
grep -qxE "$F|$TF|$LT" "$OUT/clippy-head-files"; [ $? = 1 ]
check $? "no clippy finding in the PR's Rust files at head"
fi

step "9. live nodes untouched"
AFTER=$(live_nodes); echo "# live node containers (after):"; echo "${AFTER:-<none>}"
[ "$BEFORE" = "$AFTER" ]; check $? "live node containers unchanged (name, state, start time, restarts)"

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
