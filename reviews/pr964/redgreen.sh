#!/usr/bin/env bash
# Red-green stage of the independent Linux review of postfiatorg/postfiatl1v2 PR #964. Runs after build.sh and reuses
# its scratch dir (toolchain, crate cache, shared target dir) and its out dir (head test binaries).
# A "basered" workspace = card base + every test item the PR adds or changes (20: 6 postfiat-network lib, 11
# postfiat-consensus-cobalt lib, 2 postfiat-node lib, 1 postfiat-node --test cobalt_v2_blocks), copied from the head
# test files by splice.py. Base production code is untouched. Items that do not compile at base are named
# COMPILE-RED (their first rustc errors kept) and dropped round by round; the rest are built and every test is run
# alone on base and on head. Result per test: ASSERT-RED (compiles at base, fails there by panic/assertion),
# COMPILE-RED, or GREEN-AT-BASE; the head result must be PASS for every test.
# A run whose only panic is the network tests' until() 5 s wall-clock deadline ("transport did not progress" at
# crates/network/src/cobalt_v2/tests.rs:92:9) is not an assertion: it is retried alone up to 3 times; if every try
# hits the deadline, base gets TIMING-AT-BASE (no fail-before claim), and head is run with timing.sh's review-only
# build where only that deadline is 60 s (5th argument = timing.sh out dir): PASS-60S if it passes there.
# Usage: redgreen.sh <postfiatl1v2 clone> <build.sh scratch dir> <build.sh out dir> <out dir> [<timing.sh out dir>]
# Every container: --network none --memory 4500m --memory-swap 4500m, CARGO_BUILD_JOBS=1; builds --cpus 3, test runs
# --cpus 2. No live node, key, wallet or RPC is touched. Prints CHECK lines, ends with "RESULT fails=N".
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8
HOME=${HOME:-$(getent passwd "$(id -u)" | cut -d: -f6)}

HEAD=1e5eec933113491f38e8627f893045993298547b # card head (merged unchanged as 5c500a6a, see pins.sh)
BASE=e066ca43528ac9e77a64a7e3576026af0212b0f9 # card base
IMG=rust:1.95.0-bookworm
MEM=4500m
NETF=crates/network/src/cobalt_v2/tests.rs
BLKF=crates/consensus_cobalt/src/v2/blocks_tests.rs
SLTF=crates/consensus_cobalt/src/v2/slots_tests.rs
HOVF=crates/consensus_cobalt/src/v2/handover_tests.rs
RTF=crates/node/src/cobalt_v2_runtime.rs
ITF=crates/node/tests/cobalt_v2_blocks.rs
# every file the PR touches: touched before each build so the shared target dir never serves another workspace's crate
PRFILES="crates/consensus_cobalt/src/v2/blocks.rs $BLKF crates/consensus_cobalt/src/v2/coin_tests.rs $HOVF
crates/consensus_cobalt/src/v2/slots.rs $SLTF crates/consensus_cobalt/src/v2/start_state.rs
crates/consensus_cobalt/src/v2/sync.rs crates/network/src/cobalt_v2.rs $NETF crates/node/src/cobalt_v2_blocks.rs $RTF
$ITF crates/node/tests/cobalt_v2_catchup.rs crates/node/tests/cobalt_v2_six_process.rs
crates/storage/src/cobalt_v2_store.rs"
# file key | path | splice mode | test path prefix | head binary | build tag | cargo args
UNITS="net|$NETF|eof|cobalt_v2::tests::|head-network-lib|network-lib|-p postfiat-network --lib
blk|$BLKF|eof|v2::blocks_tests::|head-cobalt-lib|cobalt-lib|-p postfiat-consensus-cobalt --lib
slt|$SLTF|eof|v2::slots_tests::|head-cobalt-lib|cobalt-lib|-p postfiat-consensus-cobalt --lib
hov|$HOVF|eof|v2::handover_tests::|head-cobalt-lib|cobalt-lib|-p postfiat-consensus-cobalt --lib
rt|$RTF|mod|cobalt_v2_runtime::tests::|head-node-lib|node-lib|-p postfiat-node --lib
it|$ITF|eof||head-node-blocks|node-blocks|-p postfiat-node --test cobalt_v2_blocks"
# shellcheck disable=SC2034 # ITEMS_* are read through ${!name} indirection
ITEMS_net="followup_955_1_only_members_get_k_scaled_allowance
followup_955_2_multi_subset_and_five_round_catchup_exceeds_old_512_limit
followup_955_3_downward_k_removal_rescales_honest_member_score_proportionally
review_964_point2_coin_holder_outside_view_keeps_k_scaled_allowance
review_964_r2_point2a_non_view_coin_holder_remembers_penalty_across_disconnect
review_964_r2_point2a_shared_ip_prevents_penalty_laundering_and_unbanning"
# shellcheck disable=SC2034
ITEMS_blk="followup_956_1_may_vote_abstains_on_pq_quota_coupling_violation
followup_956_2_sequential_4_to_8_to_16_applies_identically_in_one_or_two_blocks
review_964_point3_illegal_pq_step_and_pair_remembered_across_later_blocks_and_replay
review_964_r3_point1_two_pq_changes_same_result_in_one_or_two_blocks_and_next_ten_votes"
# shellcheck disable=SC2034
ITEMS_slt="followup_956_2_slots_engine_checks_pq_proof_step_against_in_force_value
followup_956_3_out_of_range_ratified_setting_sets_rules_known_false
review_964_point1_mark_block_final_activates_queued_yes_without_prune_halt
review_964_r2_point1_single_open_change_per_pq_setting_and_restart_parity
review_964_r2_point2b_removed_coin_key_loses_allowance_on_final_block_before_prune
review_964_r2_point3_slot_state_apply_sets_rules_known_false_on_illegal_pq_step_and_out_of_range"
# shellcheck disable=SC2034
ITEMS_hov="followup_957_1_apply_post_c_block_skips_trust_view_decode_when_empty"
# shellcheck disable=SC2034
ITEMS_rt="connection_point_allowances_scale_with_active_coin_keys_removal_and_restart
review_964_r2_point2b_runtime_drops_removed_coin_key_allowance_on_final_block_before_prune"
# shellcheck disable=SC2034
ITEMS_it="review_964_r3_point1_two_pq_changes_in_one_or_two_blocks_vote_next_ten_across_restart"

[ $# -eq 4 ] || [ $# -eq 5 ] || { echo "usage: $0 <postfiatl1v2 clone> <build scratch> <build out> <out dir> [<timing out>]" >&2; exit 2; }
for tool in git docker python3 sha256sum awk sed grep touch tar timeout; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
HERE=$(cd "$(dirname "$0")" && pwd)
[ -f "$HERE/splice.py" ] || { echo "missing bundle file: splice.py" >&2; exit 2; }
REPO=$(cd "$1" && pwd) && SCR=$(cd "$2" && pwd) && BOUT=$(cd "$3" && pwd) || exit 2
for d in cargo rustup target; do [ -d "$SCR/$d" ] || { echo "not a build.sh scratch dir: $SCR" >&2; exit 2; }; done
DL= # timing.sh's 60 s deadline binary (optional)
if [ $# -eq 5 ]; then
  DL=$(cd "$5/bin" && pwd)/deadline || exit 2
  if [ ! -x "$DL" ] || [ ! -f "$SCR/deadline/Cargo.toml" ]; then echo "missing $DL or $SCR/deadline" >&2; exit 2; fi
fi
for b in head-network-lib head-cobalt-lib head-node-lib head-node-blocks; do
  [ -x "$BOUT/bin/$b" ] || { echo "missing $BOUT/bin/$b" >&2; exit 2; }
done
mkdir -p "$4" && OUT=$(cd "$4" && pwd) || exit 2
[ -z "$(ls -A "$OUT")" ] || { echo "not empty: $OUT" >&2; exit 2; }
[ ! -e "$SCR/basered" ] || { echo "basered workspace already exists in $SCR" >&2; exit 2; }
mkdir -p "$OUT/bin" "$OUT/json" "$OUT/src" || exit 2

fails=0
check() { if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi; }
step() { echo; echo "## $*"; }
red() { sed -E "s#$SCR#<scratch>#g; s#$OUT#<out>#g; s#$BOUT#<build-out>#g; s#$REPO#<l1v2>#g; s#(^|[ \"'=(:])$HOME/#\1<home>/#g"; }
box() { # <workspace> <cmd...>: capped build container (--cpus 3)
  docker run --rm --network none --memory "$MEM" --memory-swap "$MEM" --cpus 3 --user "$(id -u):$(id -g)" \
    -e HOME=/tmp -e RUSTUP_HOME=/rustup -e CARGO_HOME=/cargo -e PATH=/usr/local/cargo/bin:/usr/bin:/bin \
    -e CARGO_TARGET_DIR=/target -e CARGO_BUILD_JOBS=1 -e CARGO_INCREMENTAL=0 -e CARGO_TERM_COLOR=never \
    -e CARGO_PROFILE_DEV_DEBUG=0 -e CARGO_PROFILE_TEST_DEBUG=0 -e RUST_BACKTRACE=0 \
    -v "$SCR/rustup:/rustup" -v "$SCR/cargo:/cargo" -v "$SCR/target:/target" -v "$OUT:/out" \
    -v "$SCR/$1:/src" -w /src "$IMG" nice -n 15 "${@:2}"
}
runbin() { # <binary path> <workspace> <args...>: run a test binary in a capped container (--cpus 2); the workspace
  # it was built from is mounted read-only at /src (tests may read env!("CARGO_MANIFEST_DIR") paths)
  local dir b ws
  dir=$(dirname "$1"); b=$(basename "$1"); ws=$2; shift 2
  timeout 900 docker run --rm --network none --memory "$MEM" --memory-swap "$MEM" --cpus 2 \
    --user "$(id -u):$(id -g)" -v "$dir:/b:ro" -v "$SCR/$ws:/src:ro" -w /tmp "$IMG" "/b/$b" "$@" </dev/null
}
build() { # <workspace> <tag> <cargo args...>: prints the copied binary path on success
  local ws=$1 tag=$2 t0 rc exe f c
  shift 2
  for f in $PRFILES; do touch "$SCR/$ws/$f"; done
  t0=$(date +%s)
  box "$ws" bash -c "cargo test $* --locked --offline --no-run --message-format=json-render-diagnostics \
    > /out/json/$tag.json 2> /tmp/b.err; rc=\$?; cat /tmp/b.err; exit \$rc" > "$OUT/build-$tag.raw" 2>&1
  rc=$?
  red < "$OUT/build-$tag.raw" > "$OUT/build-$tag.txt" && rm -f "$OUT/build-$tag.raw"
  echo "build $tag: rc=$rc wall=$(( $(date +%s) - t0 ))s compiled=$(grep -cE '^ *(Compiling|Checking) ' "$OUT/build-$tag.txt")" >&2
  # runs in $(...): record the freshness check in a file that the parent counts at the end
  case "$*" in *postfiat-network*) c=postfiat-network ;; *postfiat-consensus-cobalt*) c=postfiat-consensus-cobalt ;;
    *) c="postfiat-network postfiat-consensus-cobalt postfiat-node" ;; esac
  for f in $c; do
    if grep -qE "^ *Compiling $f " "$OUT/build-$tag.txt"; then
      echo "CHECK ok   build $tag compiled $f from this workspace" >&2
    else
      echo "CHECK FAIL build $tag compiled $f from this workspace" | tee -a "$OUT/stale.txt" >&2
    fi
  done
  [ "$rc" -eq 0 ] || return "$rc"
  exe=$(python3 -I -c 'import json,sys
for l in open(sys.argv[1]):
    try: m = json.loads(l)
    except ValueError: continue
    if m.get("reason") == "compiler-artifact" and m.get("executable") and m["profile"]["test"]: print(m["executable"])' "$OUT/json/$tag.json" | tail -1)
  [ -n "$exe" ] && cp "$SCR$exe" "$OUT/bin/$tag" && echo "$OUT/bin/$tag"
}
error_lines() { # <tag> <file>: line numbers of the primary location of each rendered rustc error in <file>
  # cargo's json-render-diagnostics renders diagnostics to stderr, so read the rendered text: the first
  # "--> file:line:col" after an "error" headline is that error's primary span.
  awk -v f="$2" '/^(error|warning)(\[E[0-9]+\])?:/ {e = ($1 ~ /^error/); want = 1; next}
    want && $1 == "-->" {want = 0; if (e) {n = split($2, a, ":"); if (a[1] == f) printf "%s%s", (c++ ? "," : ""), a[2]}}
    END {print ""}' "$OUT/build-$1.txt"
}
first_error_of() { # <tag> <file> <first line> <last line>: first rendered error headline whose span is in the range
  awk -v f="$2" -v lo="$3" -v hi="$4" '/^error(\[E[0-9]+\])?:/ {h = $0; want = 1; next}
    want && $1 == "-->" {want = 0; n = split($2, a, ":"); if (a[1] == f && a[2] + 0 >= lo + 0 && a[2] + 0 <= hi + 0) {print h " (" $2 ")"; exit}}' "$OUT/build-$1.txt"
}
span_of() { # <file> <name>: "first last" line of the item in <file>
  python3 -I -c 'import importlib.util, sys
spec = importlib.util.spec_from_file_location("splice", sys.argv[1]); m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
s = open(sys.argv[2]).read(); sp = m.item_span(s, sys.argv[3])
print(s.count("\n", 0, sp[0]) + 1, s.count("\n", 0, sp[1]) + 1)' "$HERE/splice.py" "$1" "$2"
}
run_one() { # <binary> <workspace> <test path>: prints "PASS", "DEADLINE <reason>" or "FAIL <reason>"
  local o rc try why=""
  for try in 1 2 3; do
    o=$(runbin "$1" "$2" --exact "$3" --test-threads 1 2>&1); rc=$?
    if [ "$rc" -eq 0 ] && grep -q '^test result: ok. 1 passed' <<<"$o"; then echo "PASS${why:+ (try $try; earlier:$why)}"; return; fi
    if grep -q '^test result: ok. 0 passed' <<<"$o"; then echo "FAIL not-found"; return; fi
    # retry only when every panic is the until() 5 s deadline
    if [ "$(grep -c 'panicked at' <<<"$o")" -ge 1 ] && ! grep 'panicked at' <<<"$o" | grep -vF "$NETF:92:9:" >/dev/null \
      && grep -qx 'transport did not progress' <<<"$o"; then
      why="$why try $try 5 s deadline;"; continue
    fi
    echo "FAIL rc=$rc $(grep -m1 -A1 'panicked at' <<<"$o" | tr '\n' ' ' | sed 's/ *$//' | red | cut -c1-300)"
    return
  done
  echo "DEADLINE rc=$rc 3/3 tries panicked only at $NETF:92:9 'transport did not progress' (until() 5 s deadline)"
}

echo "pr964 red-green stage - $(date -u +%FT%TZ)"
echo "head $HEAD"
echo "base $BASE"
echo "bundle: redgreen.sh=$(sha256sum "$0" | cut -c1-16) splice.py=$(sha256sum "$HERE/splice.py" | cut -c1-16)"
echo "head binaries: $(cd "$BOUT/bin" && sha256sum head-network-lib head-cobalt-lib head-node-lib head-node-blocks | awk '{printf "%s=%s ", $2, substr($1,1,16)}')"
echo "builds: --network none --memory $MEM --memory-swap $MEM --cpus 3 CARGO_BUILD_JOBS=1; test runs --cpus 2"
docker run --rm --network none --memory "$MEM" --memory-swap "$MEM" --cpus 2 "$IMG" \
  cat /sys/fs/cgroup/memory.max /sys/fs/cgroup/memory.swap.max /sys/fs/cgroup/cpu.max | tr '\n' ' ' | sed 's/^/test container cgroup readback: memory.max memory.swap.max cpu.max = /'; echo

step "1. workspaces and the test items the PR adds or changes"
for ws in basered head; do
  pin=$BASE; [ "$ws" = head ] && pin=$HEAD
  [ "$ws" = head ] && [ -d "$SCR/head" ] && continue # build.sh's head workspace (same pin)
  mkdir -p "$SCR/$ws" && git -C "$REPO" archive "$pin" | tar -x -C "$SCR/$ws"
  mkdir -p "$SCR/$ws/.git/refs/heads" && echo "$pin" > "$SCR/$ws/.git/HEAD"
  touch -d "@$(git -C "$REPO" log -1 --format=%ct "$pin")" "$SCR/$ws/.git/HEAD"
done
[ "$(cat "$SCR/head/.git/HEAD")" = "$HEAD" ]; check $? "head workspace is the card head"
total=0
while IFS='|' read -r key path _; do
  git -C "$REPO" show "$BASE:$path" > "$OUT/src/base-$key.rs" && git -C "$REPO" show "$HEAD:$path" > "$OUT/src/head-$key.rs"
  items=ITEMS_$key
  # every fn that head adds to the file must be in the item list, and nothing else is added (cross-check of the lists)
  new=$(diff <(grep -oE '^\s*(pub )?(async )?fn [a-z0-9_]+' "$OUT/src/base-$key.rs" | sed 's/.*fn //' | sort -u) \
    <(grep -oE '^\s*(pub )?(async )?fn [a-z0-9_]+' "$OUT/src/head-$key.rs" | sed 's/.*fn //' | sort -u) | sed -n 's/^> //p')
  if [ "$key" = rt ]; then new=$(grep '^review_964' <<<"$new"); fi # the other two new runtime fns are production
  listed=$(grep -v '^connection_point_allowances' <<<"${!items}" | sort)
  [ "$new" = "$listed" ]; check $? "$key: list = every fn head adds to $path ($(wc -l <<<"$new") new)"
  total=$((total + $(wc -l <<<"${!items}")))
done <<<"$UNITS"
[ "$total" -eq 20 ]; check $? "20 test items in total"
echo "changed (not added) test at base: connection_point_allowances_scale_with_active_coin_keys_removal_and_restart"
echo "introducing commit per item (git log -S 'fn NAME(' base..head, oldest first):"
for key in net blk slt hov rt it; do
  items=ITEMS_$key
  for n in ${!items}; do
    c=$(git -C "$REPO" log --reverse --format='%h %s' -S"fn $n(" "$BASE..$HEAD" | head -1)
    echo "  $n <- ${c:-(exists at base; body changed in base..head)}"
  done
done

step "2. base + spliced PR tests, dropping items that do not compile at base"
for key in net blk slt hov rt it; do eval "keep_$key=\$ITEMS_$key"; done
declare -A bin
ok=0
for round in 1 2 3 4 5; do
  while IFS='|' read -r key path mode _; do
    k=keep_$key
    if [ -z "$(tr -d '[:space:]' <<<"${!k}")" ]; then
      # every item of this file is compile-red at base: the file goes back to its base version
      if cp "$OUT/src/base-$key.rs" "$SCR/basered/$path"; then
        echo "NONE left (all items compile-red): base file restored" > "$OUT/splice-$key-r$round.txt"
      else
        check 1 "restore base $key round $round"
      fi
      continue
    fi
    # shellcheck disable=SC2086 # item lists are whitespace-separated names
    python3 -I "$HERE/splice.py" "$OUT/src/base-$key.rs" "$OUT/src/head-$key.rs" "$SCR/basered/$path" "$mode" ${!k} \
      > "$OUT/splice-$key-r$round.txt" || check 1 "splice $key round $round"
  done <<<"$UNITS"
  [ "$round" -eq 1 ] && sed 's/^/  /' "$OUT"/splice-*-r1.txt
  ok=1
  for c in "network-lib|$NETF|net|-p postfiat-network --lib" \
    "cobalt-lib|$BLKF $SLTF $HOVF|blk slt hov|-p postfiat-consensus-cobalt --lib" \
    "node-lib|$RTF|rt|-p postfiat-node --lib" "node-blocks|$ITF|it|-p postfiat-node --test cobalt_v2_blocks"; do
    IFS='|' read -r tag files keys args <<<"$c"
    [ -n "${bin[$tag]:-}" ] && continue
    # shellcheck disable=SC2086 # cargo args are whitespace-separated
    if b=$(build basered "basered-$tag-r$round" $args); then bin[$tag]=$b; continue; fi
    ok=0
    other=$(grep -cE '^error(\[E[0-9]+\])?:' "$OUT/build-basered-$tag-r$round.txt")
    hits=""; unmapped=""
    # shellcheck disable=SC2086 # keys are whitespace-separated
    set -- $keys
    for f in $files; do
      key=$1; shift; k=keep_$key
      lines=$(error_lines "basered-$tag-r$round" "$f")
      [ -n "$lines" ] || continue
      # shellcheck disable=SC2086
      h=$(python3 -I "$HERE/splice.py" which "$SCR/basered/$f" "$lines" ${!k})
      unmapped="$unmapped$(grep '^UNMAPPED:' <<<"$h" | sed "s#^#$f:#" | tr '\n' ' ')"
      # shellcheck disable=SC2013 # one test name per line, no spaces
      for n in $(grep -v '^UNMAPPED:' <<<"$h"); do
        read -r lo hi <<<"$(span_of "$SCR/basered/$f" "$n")"
        echo "  COMPILE-RED at base: $n (round $round): $(first_error_of "basered-$tag-r$round" "$f" "$lo" "$hi")"
        echo "$n" >> "$OUT/compile-red.txt"
        hits="$hits $n"
        eval "keep_$key=\$(grep -vx \"\$n\" <<<\"\${!k}\")"
      done
    done
    echo "round $round $tag: $other rendered error headlines; ${hits:+mapped to items:$hits}"
    [ -n "$hits" ] && [ -z "$unmapped" ]
    check $? "round $round $tag: every compile error lies inside a spliced test item${unmapped:+ (unmapped: $unmapped)}"
    if [ -z "$hits" ] || [ -n "$unmapped" ]; then
      grep -A1 -E '^error(\[E[0-9]+\])?:' "$OUT/build-basered-$tag-r$round.txt" | grep -vE '^--$' | head -12 | sed 's/^/    /'
      break 2
    fi
  done
  [ "$ok" -eq 1 ] && break
done
[ "$ok" -eq 1 ]; check $? "basered workspace builds after dropping compile-red items"
touch "$OUT/compile-red.txt"

step "3. each PR test alone at base and at head"
if [ "$ok" -eq 1 ]; then
  printf '%-14s %-10s %-10s %s\n' result base head test | tee "$OUT/redgreen.tsv"
  while IFS='|' read -r key _ _ prefix hbin tag _; do
    items=ITEMS_$key
    for n in ${!items}; do
      hr=$(run_one "$BOUT/bin/$hbin" head "$prefix$n")
      if [ "${hr%% *}" = DEADLINE ] && [ -n "$DL" ] && [ "$hbin" = head-network-lib ]; then
        echo "    head: ${hr#DEADLINE }"
        d60=$(run_one "$DL" deadline "$prefix$n")
        echo "    head, 60 s deadline build: $d60"
        [ "${d60%% *}" = PASS ] && hr="PASS-60S"
      fi
      if grep -qx "$n" "$OUT/compile-red.txt"; then br=COMPILE-RED
      else br=$(run_one "${bin[$tag]}" basered "$prefix$n"); fi
      case "$br" in
        PASS*) v=GREEN-AT-BASE ;; COMPILE-RED) v=COMPILE-RED ;; "FAIL not-found") v=HARNESS ;;
        DEADLINE*) v=TIMING-AT-BASE ;; *) v=ASSERT-RED ;;
      esac
      printf '%-14s %-10s %-10s %s\n' "$v" "${br%% *}" "${hr%% *}" "$prefix$n" | tee -a "$OUT/redgreen.tsv"
      case "$br" in FAIL* | DEADLINE* | "PASS "*) echo "    base: $br" ;; esac
      case "$hr" in FAIL* | DEADLINE* | "PASS "*) echo "    head: $hr" ;; esac
      case "$hr" in
        PASS-60S) check 0 "head green: $n (with the 60 s deadline build; 5 s deadline only, TIMING-ONLY)" ;;
        PASS*) check 0 "head green: $n" ;; *) check 1 "head green: $n" ;;
      esac
      [ "$v" != HARNESS ]; check $? "base run found $n"
    done
  done <<<"$UNITS"
  echo "summary: $(awk 'NR > 1 {print $1}' "$OUT/redgreen.tsv" | sort | uniq -c | awk '{printf "%s %s; ", $2, $1}')"
fi

touch "$OUT/stale.txt"; n=$(wc -l < "$OUT/stale.txt")
[ "$n" -eq 0 ]; check $? "every build recompiled the PR crates from its own workspace ($n stale)"
(cd "$OUT/bin" && sha256sum ./* 2>/dev/null) | sed 's/^/  /'
echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
