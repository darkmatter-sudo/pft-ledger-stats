#!/usr/bin/env bash
# Independent Linux review of postfiatorg/postfiatl1v2 PR #829 (bradsbots, "Price the payload the FastSwap
# fee test checks, and pin the 512-byte step", fixes #828): one file, crates/execution/src/fastswap.rs,
# test code only (mod tests). Scope: crate postfiat-execution only; postfiat-node is never built, no
# live network is used and nothing is pushed upstream.
# Usage: review-run.sh <postfiatl1v2 clone> <scratch dir>
#   <postfiatl1v2 clone>  any clone of postfiatorg/postfiatl1v2 (missing pinned commits are fetched)
#   <scratch dir>         new or empty dir; one private clone per tree is made there (the clone given as
#                         $1 is never modified)
# Env: STEPS="1 2 3 4 5 6 7" (default all). The fresh-clone replay uses STEPS="1 3 5" (pins + hashes,
#      red/green, probe). FLAKE_N (10000), GREEN_N (200), PROBE_N (2000) are the card's minimums; the
#      runner refuses smaller values unless REHEARSAL=1, and a rehearsal never prints a PASS.
# Cargo runs only in throwaway rust:1.95.0-bookworm containers (--rm, memory-capped, nice 15). Only the
# dependency fetch of step 1 uses the network; every build and test runs with --network none --offline.
# Live postfiatd containers are only read (docker inspect).
# Trees (each its own clone + target dir, so no build fingerprint is shared between trees):
#   base  = 276b64cb (merge base = the PR's base); later red-a = base + the PR's new test and its two
#           helpers, with price_settlement_half in the one-shot form the base test used (mutants.py red-base)
#   head  = a02fad83 (PR head)
#   mut   = head, then red-c = head with ONLY price_settlement_half reverted to one-shot (mutants.py
#           red-revert), then head + probe.rs (scratch probe), then head + one mutant at a time
# Profiles: "rel" = cargo test --release --features new-devnet-accounts --lib (the release-node CI flags of
#   scripts/test-appointed-account-kinds); "dbg" = cargo test --lib (default features, debug profile).
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC

BASE=276b64cbdb77b1e8acfc6445669561dc461f0d20   # PR #829 base = merge base with main
HEAD_=a02fad831245a302007d7bce3e73068ce2550f9b  # PR #829 head
MAIN=9636b309e1fab4521185a3aabf412557e8fbe246   # postfiatl1v2 main (git ls-remote 2026-12-20T06:10Z)
IMG=rust:1.95.0-bookworm
MEM=${MEM:-4500m}; CPUS=${CPUS:-2}; BUILD_JOBS=${BUILD_JOBS:-2}
CACHE=${PR829_CACHE:-$HOME/.cache/pr829}
RUSTUP_DIR=$CACHE/rustup; CARGO_DIR=$CACHE/cargo
HERE=$(cd "$(dirname "$0")" && pwd)
F=crates/execution/src/fastswap.rs
PKG=postfiat-execution
OLD_TEST=fastswap::tests::fee_schedule_v1_fastswap_height_and_party_split
NEW_TEST=fastswap::tests::fee_schedule_v1_fastswap_settlement_fee_at_a_512_byte_step
PROBE_TEST=fastswap::tests::pr829_review_probe_hedged_settlements
STEPS=${STEPS:-1 2 3 4 5 6 7}
FLAKE_N=${FLAKE_N:-10000}; GREEN_N=${GREEN_N:-200}; PROBE_N=${PROBE_N:-2000}
REHEARSAL=${REHEARSAL:-0}

[ $# -eq 2 ] || { echo "usage: $0 <postfiatl1v2 clone> <scratch dir>" >&2; exit 2; }
for tool in git docker python3 sha256sum grep awk sed sort uniq wc; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
if [ "$REHEARSAL" != 1 ] && { [ "$FLAKE_N" -lt 10000 ] || [ "$GREEN_N" -lt 200 ] || [ "$PROBE_N" -lt 2000 ]; }; then
  echo "FLAKE_N/GREEN_N/PROBE_N below the card's minimums need REHEARSAL=1" >&2; exit 2
fi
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
cargo_c() { # <net: bridge|none> <tree> <args...> : cargo in the pinned image; tree at /src, own target dir
  local net=$1 t=$2; shift 2
  mkdir -p "$SCR/target-$t/tmp"
  docker run --rm --network "$net" --cpus "$CPUS" --memory "$MEM" --memory-swap "$MEM" \
    --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -e RUSTUP_HOME=/rustup -e CARGO_HOME=/cargo -e CARGO_TARGET_DIR=/target -e TMPDIR=/target/tmp \
    -e CARGO_BUILD_JOBS="$BUILD_JOBS" -e CARGO_INCREMENTAL=0 -e CARGO_TERM_COLOR=never \
    -e PATH=/usr/local/cargo/bin:/usr/bin:/bin \
    -v "$RUSTUP_DIR:/rustup" -v "$CARGO_DIR:/cargo" -v "$SCR/target-$t:/target" -v "$(tree "$t"):/src" -w /src \
    "$IMG" nice -n 15 "$@"
}
pflags() { [ "$1" = rel ] && echo "--release --features new-devnet-accounts"; }
build() { # <tree> <rel|dbg> <log> : builds the lib test binary; prints "rc compiled_crate(0|1) binary-path-in-container"
  local t=$1 p=$2 log=$3 rc bin
  # shellcheck disable=SC2046
  cargo_c none "$t" cargo test --locked --offline -p "$PKG" $(pflags "$p") --lib --no-run >"$log" 2>&1; rc=$?
  bin=$(sed -n -E 's/.*Executable unittests src\/lib\.rs \((.*)\)$/\1/p' "$log" | tail -1)
  echo "$rc $(grep -c "Compiling $PKG v" "$log") /${bin#*/}"
}
runbin() { # <tree> <bin> <args...> : run a built test binary directly (cwd = crate dir, as cargo does)
  local t=$1 b=$2; shift 2
  docker run --rm --network none --cpus "$CPUS" --memory "$MEM" --memory-swap "$MEM" \
    --user "$(id -u):$(id -g)" -e HOME=/tmp -e TMPDIR=/target/tmp -e PR829_PROBE_N="$PROBE_N" \
    -v "$SCR/target-$t:/target" -v "$(tree "$t"):/src" -w /src/crates/execution \
    "$IMG" nice -n 15 "$b" "$@"
}
loop_bin() { # <tree> <bin> <n> <test> <rows file> : n fresh processes of one test; one "i rc" row per run
  local t=$1 b=$2 n=$3 name=$4 rows=$5
  docker run --rm --network none --cpus "$CPUS" --memory "$MEM" --memory-swap "$MEM" \
    --user "$(id -u):$(id -g)" -e HOME=/tmp -e TMPDIR=/target/tmp \
    -v "$SCR/target-$t:/target" -v "$(tree "$t"):/src" -v "$OUT:/out" -w /src/crates/execution \
    "$IMG" nice -n 15 bash -c '
      b=$1; n=$2; name=$3; rows=$4; : >"/out/$rows"; : >"/out/$rows.panics"
      for i in $(seq 1 "$n"); do
        o=$("$b" --exact "$name" --test-threads=1 2>&1); rc=$?
        p=0; grep -q "^test result: ok\. 1 passed" <<<"$o" && p=1
        echo "$i $rc $p" >>"/out/$rows"
        [ "$rc" = 0 ] || grep -o "panicked at .*" <<<"$o" | sed "s/^/run $i /" >>"/out/$rows.panics"
        [ "$rc" = 0 ] || grep -A1 "panicked at" <<<"$o" | grep -v "panicked at" | sed "s/^/run $i /" >>"/out/$rows.panics"
      done' _ "$b" "$n" "$name" "$rows"
}
loop_summary() { # <label> <rows file> : counts runs, rc 0 with "1 passed", rc 101, other
  awk -v l="$1" '{n++; if ($2 == 0 && $3 == 1) ok++; else if ($2 == 101) f++; else o++}
    END {printf "LOOP %s runs=%d passed=%d failed=%d other=%d\n", l, n, ok, f, o}' "$OUT/$2"
}
lib_results() { # <log> : "<status> <name>" per test line
  sed -n -E 's/^test (.+) \.\.\. (ok|FAILED|ignored)$/\2 \1/p' "$1" | sort -k2
}
totals() { # <log> : passed failed ignored result_lines
  awk '/^test result:/ { for (i = 1; i <= NF; i++) { if ($(i) ~ /^passed;?$/) p += $(i-1);
         if ($(i) ~ /^failed;?$/) f += $(i-1); if ($(i) ~ /^ignored;?$/) g += $(i-1) } b++ }
       END { printf "%d %d %d %d\n", p, f, g, b }' "$1"
}
panic_of() { # <log> <test> : panic location + message printed for a failed test
  awk -v t="$2" '$0 == "---- " t " stdout ----" {on = 1; next} on && (/^---- / || /^failures:$/) {exit} on && NF' "$1" | head -4
}
live_nodes() { # read-only: name, state, start time of local postfiatd containers (no exec)
  docker ps -a --filter name=postfiatd --format '{{.Names}}' | sort | while read -r c; do
    docker inspect -f '{{.Name}} {{.State.Status}} {{.State.StartedAt}} restarts={{.RestartCount}}' "$c"
  done
}
clone_tree() { # <name> <commit>
  git clone -q --no-checkout "$REPO" "$(tree "$1")" &&
    { git -C "$(tree "$1")" cat-file -e "$2^{commit}" 2>/dev/null ||
      git -C "$(tree "$1")" fetch -q https://github.com/postfiatorg/postfiatl1v2.git "$MAIN" pull/829/head; } &&
    git -C "$(tree "$1")" checkout -q --detach "$2"
}
treediff() { # <tree> <label> : numstat + full diff of the tree against its checkout
  git -C "$(tree "$1")" status --short | sed "s/^/TREE $2 status /"
  git -C "$(tree "$1")" diff --numstat | sed "s/^/TREE $2 numstat /"
  git -C "$(tree "$1")" diff -U1 | sed "s/^/TREE $2 diff /"
  echo "TREE $2 blob $(git -C "$(tree "$1")" hash-object "$F") (checkout $(git -C "$(tree "$1")" rev-parse "HEAD:$F"))"
}

red_assert() { # <label> <tree dir> : source line of every distinct panic location, read from the red tree
  sed -n -E 's/.*panicked at [^:]+:([0-9]+):.*/\1/p' "$OUT/$1.rows.panics" | sort -u | while read -r loc; do
    echo "RED_ASSERT $1 L$loc: $(sed -n "${loc}p" "$2/$F" | sed 's/^ *//')"
  done
}

BEFORE=$(live_nodes)
declare -A BIN

step "1. pins, environment, review-file hashes, dependency fetch"
echo "# live node containers (before):"; echo "${BEFORE:-<none>}"
echo "steps: $STEPS  FLAKE_N=$FLAKE_N GREEN_N=$GREEN_N PROBE_N=$PROBE_N REHEARSAL=$REHEARSAL MEM=$MEM CPUS=$CPUS BUILD_JOBS=$BUILD_JOBS"
for f in review-run.sh mutants.py probe.rs; do
  echo "sha256 review $f $(sha256sum <"$HERE/$f" | cut -d' ' -f1)"
done
clone_tree base "$BASE"; check $? "base tree at $BASE"
clone_tree head "$HEAD_"; check $? "head tree at $HEAD_"
H=$(tree head)
git -C "$H" cat-file -e "$MAIN^{commit}" 2>/dev/null || git -C "$H" fetch -q https://github.com/postfiatorg/postfiatl1v2.git "$MAIN"
for c in "$BASE" "$HEAD_" "$MAIN"; do git -C "$H" cat-file -e "$c^{commit}"; check $? "commit $c present"; done
MB=$(git -C "$H" merge-base "$HEAD_" "$MAIN"); echo "merge-base(head, main) = $MB"
[ "$MB" = "$BASE" ]; check $? "merge base of head and main is the pinned base"
git -C "$H" log --format='PR commit %H %cd %s' --date=iso-strict-local "$BASE..$HEAD_"
git -C "$H" diff --numstat "$BASE" "$HEAD_" | sed 's/^/PR numstat /'
NF=$(git -C "$H" diff --name-only "$BASE" "$HEAD_" | wc -l)
[ "$NF" = 1 ] && [ "$(git -C "$H" diff --name-only "$BASE" "$HEAD_")" = "$F" ]; check $? "PR changes exactly one file: $F"
git -C "$H" diff --name-only "$BASE" "$MAIN" -- crates/execution | sed 's/^/main-since-base crates\/execution /'
echo "sha256 base $F $(git -C "$H" show "$BASE:$F" | sha256sum | cut -d' ' -f1)"
echo "sha256 head $F $(git -C "$H" show "$HEAD_:$F" | sha256sum | cut -d' ' -f1)"
python3 -I "$HERE/mutants.py" check "$H/$F"; check $? "every mutant and the red revert match head exactly once"
docker image inspect "$IMG" >/dev/null 2>&1; check $? "image $IMG present locally (never pulled by this script)"
echo "image id: $(docker image inspect -f '{{.Id}}' "$IMG" 2>/dev/null)"
cat "$H/rust-toolchain.toml"
for t in base head; do
  cargo_c bridge "$t" cargo fetch --locked >"$OUT/fetch-$t.log" 2>&1; check $? "cargo fetch --locked ($t)"
done
cargo_c none head cargo --version; cargo_c none head rustc --version

if want 2; then
step "2. builds: lib test binaries, base and head, rel (release + new-devnet-accounts) and dbg (default, debug)"
for t in base head; do for p in rel dbg; do
  read -r rc comp bin < <(build "$t" "$p" "$OUT/build-$t-$p.log")
  BIN[$t-$p]=$bin
  echo "BUILD $t $p rc=$rc compiled_$PKG=$comp bin=$bin"
  echo "BUILD $t $p sha256 $(sha256sum <"$SCR/target-$t/${bin#/target/}" | cut -d' ' -f1)"
  [ "$rc" = 0 ] && [ "$comp" -ge 1 ] && [ -n "$bin" ]; check $? "$t $p lib test binary built"
done; done
fi

if want 3; then
step "3. existing fee test: $FLAKE_N fresh release-binary runs per tree"
for t in base head; do
  [ -n "${BIN[$t-rel]:-}" ] || { read -r _ _ b < <(build "$t" rel "$OUT/build-$t-rel.log"); BIN[$t-rel]=$b; }
  s=$(date +%s)
  loop_bin "$t" "${BIN[$t-rel]}" "$FLAKE_N" "$OLD_TEST" "flake-$t.rows"
  loop_summary "flake-$t" "flake-$t.rows" | tee "$OUT/flake-$t.sum"
  echo "flake-$t took $(( $(date +%s) - s )) s"
  echo "panic lines (count, text):"; sed 's/^run [0-9]* //' "$OUT/flake-$t.rows.panics" | sort | uniq -c | sed "s/^/PANIC flake-$t /"
  sed -n '1,6p' "$OUT/flake-$t.rows.panics" | sed "s/^/PANIC_RUN flake-$t /"
done
read -r _ _ _ _ bf _ < <(sed -E 's/[a-z_-]+=//g' "$OUT/flake-base.sum")
read -r _ _ hn hp hf ho < <(sed -E 's/[a-z_-]+=//g' "$OUT/flake-head.sum")
read -r _ _ bn _ _ bo < <(sed -E 's/[a-z_-]+=//g' "$OUT/flake-base.sum")
[ "$bn" = "$FLAKE_N" ] && [ "$bo" = 0 ] && [ "$bf" -gt 0 ]; check $? "base: $bf of $bn runs fail (>0), no other outcome"
[ "$hn" = "$FLAKE_N" ] && [ "$hp" = "$FLAKE_N" ] && [ "$hf" = 0 ] && [ "$ho" = 0 ]; check $? "head: 0 of $hn runs fail"
NP=$(sed 's/^run [0-9]* //' "$OUT/flake-base.rows.panics" | grep -c 'panicked at')
NL=$(sed 's/^run [0-9]* //' "$OUT/flake-base.rows.panics" | grep 'panicked at' | sort -u | wc -l)
[ "$NP" = "$bf" ] && [ "$NL" = 1 ]; check $? "every base failure panics at the same location ($NP panics, $NL distinct)"
fi

if want 4; then
step "4. red/green of the new 512-byte-step test ($GREEN_N fresh runs each)"
B=$(tree base); M=$(tree mut)
[ -d "$M" ] || { git clone -q --no-checkout "$H" "$M" && git -C "$M" checkout -q --detach "$HEAD_"; }
# green: head as published
[ -n "${BIN[head-rel]:-}" ] || { read -r _ _ b < <(build head rel "$OUT/build-head-rel.log"); BIN[head-rel]=$b; }
loop_bin head "${BIN[head-rel]}" "$GREEN_N" "$NEW_TEST" "green-head.rows"; loop_summary green-head green-head.rows | tee "$OUT/green-head.sum"
treediff head green-head
# red-a: base + the new test with the base test's one-shot pricing
git -C "$B" checkout -q -f --detach "$BASE"
python3 -I "$HERE/mutants.py" red-base "$B/$F" <(git -C "$H" show "$HEAD_:$F"); check $? "red-a tree built (base + new test, one-shot helper)"
treediff base red-a
read -r rc comp b < <(build base rel "$OUT/build-red-a.log"); echo "BUILD red-a rc=$rc compiled_$PKG=$comp bin=$b"
[ "$rc" = 0 ] && [ "$comp" -ge 1 ]; check $? "red-a builds (crate recompiled)"
loop_bin base "$b" "$GREEN_N" "$NEW_TEST" "red-a.rows"; loop_summary red-a red-a.rows | tee "$OUT/red-a.sum"
sed 's/^run [0-9]* //' "$OUT/red-a.rows.panics" | sort | uniq -c | sed 's/^/PANIC red-a /'
red_assert red-a "$B"
git -C "$B" checkout -q -f --detach "$BASE"
# red-c: head with only price_settlement_half reverted to one-shot
python3 -I "$HERE/mutants.py" red-revert "$M/$F"; check $? "red-c tree built (head, helper reverted)"
treediff mut red-c
read -r rc comp b < <(build mut rel "$OUT/build-red-c.log"); echo "BUILD red-c rc=$rc compiled_$PKG=$comp bin=$b"
[ "$rc" = 0 ] && [ "$comp" -ge 1 ]; check $? "red-c builds (crate recompiled)"
loop_bin mut "$b" "$GREEN_N" "$NEW_TEST" "red-c.rows"; loop_summary red-c red-c.rows | tee "$OUT/red-c.sum"
sed 's/^run [0-9]* //' "$OUT/red-c.rows.panics" | sort | uniq -c | sed 's/^/PANIC red-c /'
red_assert red-c "$M"
git -C "$M" checkout -q -f --detach "$HEAD_"
for x in red-a red-c; do
  read -r _ _ n p f o < <(sed -E 's/[a-z_-]+=//g' "$OUT/$x.sum")
  [ "$n" = "$GREEN_N" ] && [ "$f" = "$GREEN_N" ] && [ "$p" = 0 ] && [ "$o" = 0 ]; check $? "$x: new test fails $f of $n runs"
done
read -r _ _ n p f o < <(sed -E 's/[a-z_-]+=//g' "$OUT/green-head.sum")
[ "$n" = "$GREEN_N" ] && [ "$p" = "$GREEN_N" ]; check $? "head: new test passes $p of $n runs"
fi

if want 5; then
step "5. scratch probe: $PROBE_N hedged-signature settlements priced by the PR helper (head + probe.rs)"
M=$(tree mut)
[ -d "$M" ] || { git clone -q --no-checkout "$H" "$M" && git -C "$M" checkout -q --detach "$HEAD_"; }
git -C "$M" checkout -q -f --detach "$HEAD_"
python3 -I - "$M/$F" "$HERE/probe.rs" <<'PY2'; check $? "probe inserted at the end of mod tests (scratch tree only)"
import sys
path, probe = sys.argv[1], open(sys.argv[2], encoding="utf-8").read()
text = open(path, encoding="utf-8", newline="").read()
assert text.endswith("\n}\n") and probe.endswith("\n")
open(path, "w", encoding="utf-8", newline="").write(text[:-2] + probe + "}\n")
PY2
git -C "$M" diff --numstat | sed 's/^/TREE probe numstat /'
read -r rc comp b < <(build mut rel "$OUT/build-probe.log"); echo "BUILD probe rc=$rc compiled_$PKG=$comp bin=$b"
[ "$rc" = 0 ] && [ "$comp" -ge 1 ]; check $? "probe tree builds (crate recompiled)"
s=$(date +%s)
runbin mut "$b" --exact "$PROBE_TEST" --nocapture --test-threads=1 >"$OUT/probe.log" 2>&1
PRC=$?; echo "probe rc=$PRC took $(( $(date +%s) - s )) s"
grep -o 'PROBE_ROW .*' "$OUT/probe.log" | sed 's/^PROBE_ROW //' >"$OUT/probe-rows.txt"
NR=$(wc -l <"$OUT/probe-rows.txt"); echo "probe rows: $NR"
grep -o 'PROBE_SUMMARY .*' "$OUT/probe.log"
grep -E '^test result:|panicked at' "$OUT/probe.log"
echo "probe payload length histogram (bytes with fees 500, 64-byte buckets):"
sed -E 's/^i=[0-9]+ before=([0-9]+) .*/\1/' "$OUT/probe-rows.txt" | awk '{print int($1/64)*64}' | sort -n | uniq -c | sed 's/^/HIST /'
echo "probe rows whose step count changed when the fees were set:"
awk '{for (i = 1; i <= NF; i++) {split($i, kv, "="); v[kv[1]] = kv[2]} if (v["q_before"] != v["q_after"]) print}' "$OUT/probe-rows.txt" | sed 's/^/STEP_ROW /'
echo "probe rows where the base test's one-shot price was rejected by check_fastswap_fee:"
grep 'base_check_ok=false' "$OUT/probe-rows.txt" | sed 's/^/BASE_REJECT_ROW /'
SUMLINE=$(grep -o 'PROBE_SUMMARY .*' "$OUT/probe.log")
pv() { sed -E -n "s/.* $1=([0-9]+).*/\1/p" <<<"$SUMLINE"; }
[ "$PRC" = 0 ] && grep -q '^test result: ok\. 1 passed' "$OUT/probe.log"; check $? "probe test passed (every in-probe assertion held)"
[ "$NR" = "$PROBE_N" ] && [ "$(pv n)" = "$PROBE_N" ]; check $? "probe priced $NR settlements (want $PROBE_N)"
[ "$(pv asserts_passed)" = "$((7 * PROBE_N))" ]; check $? "probe assertions passed: $(pv asserts_passed) (7 per settlement)"
[ "$(( $(pv iters1) + $(pv iters2) + $(pv iters3) + $(pv iters4) ))" = "$PROBE_N" ] && [ "$(pv iters1)" = 0 ]
check $? "fixpoint settled within 4 measurements for every settlement (iters2=$(pv iters2) iters3=$(pv iters3) iters4=$(pv iters4))"
git -C "$M" checkout -q -f --detach "$HEAD_"
fi

if want 6; then
step "6. test-code mutants of the PR's tests (mutants.py), each on head, both PR tests per mutant"
M=$(tree mut)
[ -d "$M" ] || { git clone -q --no-checkout "$H" "$M" && git -C "$M" checkout -q --detach "$HEAD_"; }
python3 -I "$HERE/mutants.py" list | sed 's/^/MUTANT_DEF /'
nm=0; killed=0
nkill=0; nequiv=0; equiv_ok=0
while IFS=$'\t' read -r -u 3 id expect _; do
  nm=$((nm + 1))
  git -C "$M" checkout -q -f --detach "$HEAD_"
  # rewrite (not copy) so the file gets a fresh mtime and cargo rebuilds the crate
  python3 -I "$HERE/mutants.py" apply "$id" "$M/$F"; check $? "$id applied exactly once"
  git -C "$M" diff -U0 | grep -E '^(@@|[-+][^-+])' | sed "s/^/MUTANT $id /"
  git -C "$M" diff --numstat | sed "s/^/MUTANT $id numstat /"
  read -r rc comp b < <(build mut rel "$OUT/build-$id.log")
  [ "$rc" = 0 ] && [ "$comp" -ge 1 ]; check $? "$id builds (crate recompiled, rc=$rc)"
  runbin mut "$b" --exact "$OLD_TEST" "$NEW_TEST" --test-threads=1 >"$OUT/mut-$id.log" 2>&1; mrc=$?
  lib_results "$OUT/mut-$id.log" | sed "s/^/MUTANT_TEST $id /"
  read -r P Fd _ _ < <(totals "$OUT/mut-$id.log")
  for tn in $(lib_results "$OUT/mut-$id.log" | awk '$1 == "FAILED" {print $2}'); do
    panic_of "$OUT/mut-$id.log" "$tn" | sed "s/^/  KILL $id $tn /"
    loc=$(panic_of "$OUT/mut-$id.log" "$tn" | sed -n -E 's/.*panicked at [^:]+:([0-9]+):.*/\1/p' | head -1)
    [ -n "$loc" ] && echo "  KILL_ASSERT $id $tn L$loc: $(sed -n "${loc}p" "$M/$F" | sed 's/^ *//')"
  done
  v=SURVIVED; [ "$Fd" -gt 0 ] && v=KILLED
  if [ "$expect" = equivalent ]; then
    nequiv=$((nequiv + 1)); [ "$v" = SURVIVED ] && equiv_ok=$((equiv_ok + 1))
  else
    nkill=$((nkill + 1)); [ "$v" = KILLED ] && killed=$((killed + 1))
  fi
  if [ "$expect" = equivalent ]; then
    echo "EQUIV_RESULT $id rc=$mrc passed=$P failed=$Fd -> $v (equivalence check, predicted SURVIVED)"
  else
    echo "MUTANT_RESULT $id rc=$mrc passed=$P failed=$Fd -> $v"
  fi
done 3< <(python3 -I "$HERE/mutants.py" list)
git -C "$M" checkout -q -f --detach "$HEAD_"
echo "MUTANTS total=$nkill killed=$killed survived=$((nkill - killed))"
echo "EQUIVALENCE_CHECKS total=$nequiv survived_as_predicted=$equiv_ok (candidates shown not to change any assertion; not part of the mutant set)"
[ "$nkill" -ge 5 ]; check $? "at least 5 named mutants ($nkill)"
[ "$killed" = "$nkill" ]; check $? "every mutant killed ($killed/$nkill)"
[ "$equiv_ok" = "$nequiv" ]; check $? "every equivalence check survived as predicted ($equiv_ok/$nequiv)"
fi

if want 7; then
step "7. full $PKG --lib suites, base vs head, rel and dbg; head cargo fmt --check and clippy -D warnings"
for p in rel dbg; do
  for t in base head; do
    git -C "$(tree "$t")" checkout -q -f --detach "$([ "$t" = base ] && echo "$BASE" || echo "$HEAD_")"
    # shellcheck disable=SC2046
    cargo_c none "$t" cargo test --locked --offline --no-fail-fast -p "$PKG" $(pflags "$p") --lib >"$OUT/full-$t-$p.log" 2>&1
    rc=$?; read -r P Fd G Bn < <(totals "$OUT/full-$t-$p.log")
    echo "FULL $t $p rc=$rc passed=$P failed=$Fd ignored=$G result_lines=$Bn"
    lib_results "$OUT/full-$t-$p.log" | awk '$1 == "FAILED" {print $2}' >"$OUT/failset-$t-$p"
    sed "s/^/FAILSET $t $p /" "$OUT/failset-$t-$p"
    while read -r tn; do panic_of "$OUT/full-$t-$p.log" "$tn" | sed "s/^/  PANIC $t $p $tn /"; done <"$OUT/failset-$t-$p"
    [ "$Bn" = 1 ] && [ "$P" -gt 0 ]; check $? "$t $p: lib suite ran ($P passed, 1 result line)"
  done
  hp=$(totals "$OUT/full-head-$p.log" | cut -d' ' -f1); bp=$(totals "$OUT/full-base-$p.log" | cut -d' ' -f1)
  echo "FULL $p head passed - base passed = $((hp - bp)) (the PR adds 1 test)"
  [ $((hp - bp)) = 1 ] || [ -s "$OUT/failset-head-$p" ] || [ -s "$OUT/failset-base-$p" ]
  check $? "$p: head runs exactly one more passing test than base (or a failure explains the difference)"
  cmp -s "$OUT/failset-base-$p" "$OUT/failset-head-$p"; check $? "$p: base and head failure sets identical ($(wc -l <"$OUT/failset-base-$p") failing)"
done
cargo_c none head cargo fmt --all -- --check >"$OUT/fmt.log" 2>&1; rc=$?
NW=$(grep -c "^Warning: can't set .*unstable features are only available in nightly channel" "$OUT/fmt.log")
NDIFF=$(grep -c '^Diff in' "$OUT/fmt.log")
NO=$(grep -vc "^Warning: can't set .*unstable features are only available in nightly channel" "$OUT/fmt.log")
echo "cargo fmt --all -- --check rc=$rc nightly-option warnings=$NW 'Diff in' lines=$NDIFF other lines=$NO"
grep -v "^Warning: can't set .*unstable features" "$OUT/fmt.log" | sed -n '1,30p'
[ "$rc" = 0 ] && [ "$NDIFF" = 0 ] && [ "$NO" = 0 ]; check $? "head rustfmt clean"
cargo_c none head cargo clippy --locked --offline -p "$PKG" --all-targets -- -D warnings >"$OUT/clippy.log" 2>&1; rc=$?
tail -4 "$OUT/clippy.log"
NWARN=$(grep -cE '^(warning|error)(\[|:)' "$OUT/clippy.log")
echo "cargo clippy -p $PKG --all-targets -- -D warnings rc=$rc warning/error lines=$NWARN"
grep -E -A4 '^(warning|error)(\[|:)' "$OUT/clippy.log" | sed -n '1,30p'
[ "$rc" = 0 ] && [ "$NWARN" = 0 ]; check $? "head clippy clean with -D warnings"
fi

step "8. live nodes untouched"
AFTER=$(live_nodes); echo "# live node containers (after):"; echo "${AFTER:-<none>}"
[ "$BEFORE" = "$AFTER" ]; check $? "live node containers unchanged (name, state, start time, restarts)"

echo
echo "RESULT fails=$fails$([ "$REHEARSAL" = 1 ] && echo ' REHEARSAL (not a PASS)')"
[ "$fails" -eq 0 ] && [ "$REHEARSAL" != 1 ]
