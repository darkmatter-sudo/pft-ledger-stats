#!/usr/bin/env bash
# Test stage of the independent Linux review of postfiatorg/postfiatl1v2 PR #948. Runs after build.sh and reuses its
# scratch dir (toolchain, crate cache, shared target dir, head workspace) and its out dir (head test binaries).
#   A. head suites: cobalt_v2 transport tests (postfiat-network lib, PR claims 49) and cobalt_v2_runtime tests
#      (postfiat-node lib, PR claims 48), counted and run in full.
#   B. base-red/head-green: a "basered" workspace = base source + the PR's test items (9 network, 14 runtime incl. 2
#      helpers) spliced in by splice.py. Items that do not compile at base are named COMPILE-RED (first rustc errors
#      kept) and dropped, the rest are built and each test is run alone on base and on head.
#   C. review-only edge cases: head + edge/network_edge.rs + edge/runtime_edge.rs + edge/base_redial.rs, each test
#      run alone.
#   D. review-only base-compatible redial test: base + edge/base_redial.rs (uses only base APIs), run on base; its
#      head result comes from C.
# Usage: tests.sh <postfiatl1v2 clone> <build.sh scratch dir> <build.sh out dir> <out dir>
# Every container: --network none --memory 4500m --memory-swap 4500m, CARGO_BUILD_JOBS=1; builds --cpus 3, test runs
# --cpus 2. No live node, key, wallet or RPC is touched. Prints CHECK lines, ends with "RESULT fails=N".
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8
HOME=${HOME:-$(getent passwd "$(id -u)" | cut -d: -f6)}

HEAD=23a9c76efaefd4336d278494edcaf428932c8f29
BASE=a961448956be9e422aa243d193bc9ca163aeee83
IMG=rust:1.95.0-bookworm
MEM=4500m
NETF=crates/network/src/cobalt_v2/tests.rs
RTF=crates/node/src/cobalt_v2_runtime.rs
PRFILES="crates/network/src/cobalt_v2.rs crates/network/src/cobalt_v2/handshake.rs $NETF $RTF crates/node/tests/cobalt_v2_six_process.rs"
NET_ITEMS="live_vote_history_remembers_a_full_rotation_and_evicts_the_oldest duplicate_charge_preserves_the_ordinary_coin_point_and_non_coin_penalty later_higher_id_dial_does_not_close_the_confirmed_lower_id_connection pinned_dial_is_unique_by_identity_even_at_a_different_address first_live_check_batch_after_catch_up_is_ordinary_but_repeats_are_penalized anonymous_reverse_dial_cannot_evict_a_confirmed_higher_id_listener closed_socket_is_retired_before_a_ready_dial_is_admitted removal_by_id_cancels_a_dial_and_an_inbound_waiting_for_confirmation pending_address_distinguishes_expected_learned_and_confirmed_ids"
RT_HELPERS="poll_pair assert_stays_removed"
RT_ITEMS="signing_a_live_check_again_still_costs_the_duplicate_price removal_by_old_inbound_socket_survives_redial removal_by_id_stops_anonymous_dial_to_configured_listener removal_rejects_a_listener_occupied_by_an_unidentified_or_different_dial removal_by_pending_address_cancels_other_paths_for_a_nonmember removal_on_pruning_the_last_active_view_stops_retries configured_peer_survives_inbound_loss_until_removed_by_either_address configured_addresses_are_unique_and_never_target_self a_different_identity_at_the_listener_delays_the_next_attempt retries_double_until_a_connection_stands_for_a_timeout one_handshake_slot_rotates_across_due_peers periodic_sync_redials_a_lost_member_and_resumes_the_interrupted_request"
EDGE_NET="review_edge_n1_resigned_vote_is_a_repeat_but_a_changed_last_payload_byte_is_new review_edge_n2_history_is_per_connection"
REDIAL=review_base_redial_lost_dialed_member_comes_back_without_a_new_connect
EDGE_RT="review_edge_r1_reset_boundary_is_exactly_one_timeout review_edge_r2_second_loss_without_a_connection_does_not_push_the_retry_back review_edge_r3_mismatch_delay_stays_capped_until_a_connection_stands"

[ $# -eq 4 ] || { echo "usage: $0 <postfiatl1v2 clone> <build scratch> <build out> <out dir>" >&2; exit 2; }
for tool in git docker python3 sha256sum awk sed grep touch tar timeout; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
HERE=$(cd "$(dirname "$0")" && pwd)
for f in splice.py edge/network_edge.rs edge/runtime_edge.rs edge/base_redial.rs; do
  [ -f "$HERE/$f" ] || { echo "missing bundle file: $f" >&2; exit 2; }
done
REPO=$(cd "$1" && pwd) && SCR=$(cd "$2" && pwd) && BOUT=$(cd "$3" && pwd) || exit 2
for d in cargo rustup target head; do [ -d "$SCR/$d" ] || { echo "not a build.sh scratch dir: $SCR" >&2; exit 2; }; done
for b in head-network-lib head-node-lib; do [ -x "$BOUT/bin/$b" ] || { echo "missing $BOUT/bin/$b" >&2; exit 2; }; done
mkdir -p "$4" && OUT=$(cd "$4" && pwd) || exit 2
[ -z "$(ls -A "$OUT")" ] || { echo "not empty: $OUT" >&2; exit 2; }
mkdir -p "$OUT/bin" "$OUT/json" || exit 2

fails=0
check() { if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi; }
step() { echo; echo "## $*"; }
red() { sed -E "s#$SCR#<scratch>#g; s#$OUT#<out>#g; s#$BOUT#<build-out>#g; s#$REPO#<l1v2>#g; s#(^|[ \"'=(:])$HOME/#\1<home>/#g"; }
box() { # <cpus> <workspace> <cmd...>
  docker run --rm --network none --memory "$MEM" --memory-swap "$MEM" --cpus "$1" --user "$(id -u):$(id -g)" \
    -e HOME=/tmp -e RUSTUP_HOME=/rustup -e CARGO_HOME=/cargo -e PATH=/usr/local/cargo/bin:/usr/bin:/bin \
    -e CARGO_TARGET_DIR=/target -e CARGO_BUILD_JOBS=1 -e CARGO_INCREMENTAL=0 -e CARGO_TERM_COLOR=never \
    -e CARGO_PROFILE_DEV_DEBUG=0 -e CARGO_PROFILE_TEST_DEBUG=0 -e RUST_BACKTRACE=0 \
    -v "$SCR/rustup:/rustup" -v "$SCR/cargo:/cargo" -v "$SCR/target:/target" -v "$OUT:/out" \
    -v "$SCR/$2:/src" -w /src "$IMG" nice -n 15 "${@:3}"
}
runbin() { # <binary path> <args...>: run a test binary in a capped container (--cpus 2)
  local dir base
  dir=$(dirname "$1"); base=$(basename "$1"); shift
  timeout 900 docker run --rm --network none --memory "$MEM" --memory-swap "$MEM" --cpus 2 \
    --user "$(id -u):$(id -g)" -v "$dir:/b:ro" -w /tmp "$IMG" "/b/$base" "$@"
}
build() { # <workspace> <tag> <cargo args...>: prints the copied binary path on success
  local ws=$1 tag=$2 t0 rc exe f
  shift 2
  # All workspaces share one target dir and git archive stamps files with the commit time: touch every PR file so
  # cargo rebuilds postfiat-network and postfiat-node from THIS workspace (checked in the build log below).
  for f in $PRFILES; do touch "$SCR/$ws/$f"; done
  t0=$(date +%s)
  box 3 "$ws" bash -c "cargo test $* --locked --offline --no-run --message-format=json-render-diagnostics \
    > /out/json/$tag.json 2> /tmp/b.err; rc=\$?; cat /tmp/b.err; exit \$rc" > "$OUT/build-$tag.raw" 2>&1
  rc=$?
  red < "$OUT/build-$tag.raw" > "$OUT/build-$tag.txt" && rm -f "$OUT/build-$tag.raw"
  echo "build $tag: rc=$rc wall=$(( $(date +%s) - t0 ))s compiled=$(grep -cE '^ *(Compiling|Checking) ' "$OUT/build-$tag.txt")" >&2
  # runs in $(...): record the freshness check in a file that the parent counts at the end
  for f in postfiat-network $( [ "$2" = postfiat-node ] && echo postfiat-node ); do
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
    if m.get("reason") == "compiler-artifact" and m.get("executable") and m["target"]["kind"] == ["lib"]: print(m["executable"])' "$OUT/json/$tag.json" | tail -1)
  [ -n "$exe" ] && cp "$SCR$exe" "$OUT/bin/$tag" && echo "$OUT/bin/$tag"
}
error_lines() { # <tag> <file>: line numbers of the primary location of each rendered rustc error in <file>
  # cargo's json-render-diagnostics renders diagnostics to stderr (no compiler-message in the JSON stream), so read
  # the rendered text: the first "--> file:line:col" after an "error" headline is that error's primary span.
  awk -v f="$2" '/^(error|warning)(\[E[0-9]+\])?:/ {e = ($1 ~ /^error/); want = 1; next}
    want && $1 == "-->" {want = 0; if (e) {n = split($2, a, ":"); if (a[1] == f) printf "%s%s", (c++ ? "," : ""), a[2]}}
    END {print ""}' "$OUT/build-$1.txt"
}
first_errors() { # <tag>: first 6 rendered error headlines with their location lines
  grep -A1 -E '^error(\[E[0-9]+\])?:' "$OUT/build-$1.txt" | grep -vE '^--$' | head -12 | sed 's/^/    /'
}
append_mod() { # <runtime file> <rust items file>: insert the items before the closing brace of the tests module
  python3 -I -c 'import sys
p, e = sys.argv[1], open(sys.argv[2]).read()
s = open(p).read().rstrip()
assert s.endswith("}")
open(p, "w").write(s[:-1].rstrip("\n") + "\n" + e + "}\n")' "$1" "$2"
}
run_one() { # <binary> <test path>: prints "PASS" or "FAIL <reason>"
  local o rc
  o=$(runbin "$1" --exact "$2" --test-threads 1 2>&1); rc=$?
  if [ "$rc" -eq 0 ] && grep -q '^test result: ok. 1 passed' <<<"$o"; then echo PASS; return; fi
  if grep -q '^test result: ok. 0 passed' <<<"$o"; then echo "FAIL not-found"; return; fi
  echo "FAIL rc=$rc $(grep -m1 -A1 'panicked at' <<<"$o" | tr '\n' ' ' | red | cut -c1-300)"
}

echo "pr948 test stage - $(date -u +%FT%TZ)"
echo "head $HEAD"
echo "base $BASE"
echo "bundle: tests.sh=$(sha256sum "$0" | cut -c1-16) splice.py=$(sha256sum "$HERE/splice.py" | cut -c1-16) network_edge.rs=$(sha256sum "$HERE/edge/network_edge.rs" | cut -c1-16) runtime_edge.rs=$(sha256sum "$HERE/edge/runtime_edge.rs" | cut -c1-16) base_redial.rs=$(sha256sum "$HERE/edge/base_redial.rs" | cut -c1-16)"
echo "head binaries: $(cd "$BOUT/bin" && sha256sum head-network-lib head-node-lib | awk '{printf "%s=%s ", $2, substr($1,1,16)}')"
echo "test containers: --network none --memory $MEM --memory-swap $MEM --cpus 2; builds --cpus 3 CARGO_BUILD_JOBS=1"
runbin "$BOUT/bin/head-network-lib" --help >/dev/null 2>&1
docker run --rm --network none --memory "$MEM" --memory-swap "$MEM" --cpus 2 "$IMG" \
  cat /sys/fs/cgroup/memory.max /sys/fs/cgroup/memory.swap.max /sys/fs/cgroup/cpu.max | tr '\n' ' ' | sed 's/^/test container cgroup readback: memory.max memory.swap.max cpu.max = /'; echo

step "A. head suites (claimed 49 transport + 48 runtime)"
for s in "network-lib cobalt_v2::tests:: 49" "node-lib cobalt_v2_runtime::tests:: 48"; do
  # shellcheck disable=SC2086 # intended word splitting
  set -- $s
  n=$(runbin "$BOUT/bin/head-$1" --list "$2" 2>/dev/null | grep -c ': test$')
  echo "head $1 $2 listed: $n"
  [ "$n" -eq "$3" ]; check $? "head $2 has $3 tests (PR claim)"
  t0=$(date +%s)
  runbin "$BOUT/bin/head-$1" "$2" --test-threads 2 > "$OUT/suite-head-$1.raw" 2>&1; rc=$?
  red < "$OUT/suite-head-$1.raw" > "$OUT/suite-head-$1.txt" && rm -f "$OUT/suite-head-$1.raw"
  echo "head $1 suite: rc=$rc wall=$(( $(date +%s) - t0 ))s"
  grep -E '^test result:' "$OUT/suite-head-$1.txt" | sed 's/^/  /'
  grep -E '^test .* FAILED$' "$OUT/suite-head-$1.txt" | sed 's/^/  /'
  grep -qE "^test result: ok\. $3 passed; 0 failed" "$OUT/suite-head-$1.txt"; check $? "head $2 suite: $3 passed, 0 failed"
done

step "B. base-red/head-green"
mkdir -p "$SCR/basered" && git -C "$REPO" archive "$BASE" | tar -x -C "$SCR/basered"
mkdir -p "$SCR/basered/.git/refs/heads" && echo "$BASE" > "$SCR/basered/.git/HEAD"
touch -d "@$(git -C "$REPO" log -1 --format=%ct "$BASE")" "$SCR/basered/.git/HEAD"
git -C "$REPO" show "$BASE:$NETF" > "$OUT/base-net.rs" && git -C "$REPO" show "$HEAD:$NETF" > "$OUT/head-net.rs"
git -C "$REPO" show "$BASE:$RTF" > "$OUT/base-rt.rs" && git -C "$REPO" show "$HEAD:$RTF" > "$OUT/head-rt.rs"
echo "introducing commit per item (git log -S 'fn NAME' base..head, oldest first):"
for n in $NET_ITEMS $RT_HELPERS $RT_ITEMS; do
  c=$(git -C "$REPO" log --reverse --format='%h %s' -S"fn $n(" "$BASE..$HEAD" | head -1)
  echo "  $n <- ${c:-(test exists at base; its body changed in base..head)}"
done
net_keep=$NET_ITEMS; rt_keep="$RT_HELPERS $RT_ITEMS"; compile_red=""; bin_network_lib=""; bin_node_lib=""
for round in 1 2 3 4; do
  # shellcheck disable=SC2086 # item lists are space-separated names
  python3 -I "$HERE/splice.py" "$OUT/base-net.rs" "$OUT/head-net.rs" "$SCR/basered/$NETF" eof $net_keep > /dev/null || check 1 "splice network round $round"
  # shellcheck disable=SC2086 # item lists are space-separated names
  python3 -I "$HERE/splice.py" "$OUT/base-rt.rs" "$OUT/head-rt.rs" "$SCR/basered/$RTF" mod $rt_keep > /dev/null || check 1 "splice runtime round $round"
  ok=1
  for c in "network-lib postfiat-network $NETF" "node-lib postfiat-node $RTF"; do
    # shellcheck disable=SC2086 # intended word splitting
    set -- $c
    tag=basered-$1-r$round
    if bin=$(build basered "$tag" -p "$2" --lib); then
      if [ "$1" = network-lib ]; then bin_network_lib=$bin; else bin_node_lib=$bin; fi
      continue
    fi
    ok=0
    lines=$(error_lines "$tag" "$3")
    other=$(grep -cE '^error(\[E[0-9]+\])?:' "$OUT/build-$tag.txt")
    echo "round $round $1: compile errors (rendered headlines: $other; primary lines in $3: ${lines:-none})"
    first_errors "$tag"
    items=$net_keep; [ "$1" = node-lib ] && items=$rt_keep
    # shellcheck disable=SC2086
    hit=$(python3 -I "$HERE/splice.py" which "$SCR/basered/$3" "$lines" $items)
    unmapped=$(grep '^UNMAPPED:' <<<"$hit" | tr '\n' ' ')
    hit=$(grep -v '^UNMAPPED:' <<<"$hit")
    [ -n "$lines" ] && [ -n "$hit" ] && [ -z "$unmapped" ]
    check $? "round $round $1: every compile error lies inside a spliced test item${unmapped:+ ($unmapped)}"
    if [ -z "$hit" ] || [ -n "$unmapped" ]; then break 2; fi
    for h in $hit; do
      echo "  COMPILE-RED at base: $h (round $round)"
      compile_red="$compile_red $h"
      net_keep=$(tr ' ' '\n' <<<"$net_keep" | grep -vx "$h" | tr '\n' ' ')
      rt_keep=$(tr ' ' '\n' <<<"$rt_keep" | grep -vx "$h" | tr '\n' ' ')
    done
    break
  done
  [ "$ok" -eq 1 ] && break
done
[ "$ok" -eq 1 ]; check $? "basered workspace builds after dropping compile-red items"
if [ "$ok" -eq 1 ]; then
  printf '%-14s %-10s %-10s %s\n' result base head test
  for n in $NET_ITEMS $RT_ITEMS; do
    case " $RT_ITEMS " in *" $n "*) mod=cobalt_v2_runtime::tests; b=$bin_node_lib; h=$BOUT/bin/head-node-lib ;;
      *) mod=cobalt_v2::tests; b=$bin_network_lib; h=$BOUT/bin/head-network-lib ;; esac
    hr=$(run_one "$h" "$mod::$n")
    if case " $compile_red " in *" $n "*) true ;; *) false ;; esac; then
      br="COMPILE-RED"
    else
      br=$(run_one "$b" "$mod::$n")
    fi
    case "$br" in PASS) v=GREEN-AT-BASE ;; COMPILE-RED) v=COMPILE-RED ;; *) v=ASSERT-RED ;; esac
    printf '%-14s %-10s %-10s %s\n' "$v" "${br%% *}" "${hr%% *}" "$mod::$n"
    case "$br" in FAIL*) echo "    base: ${br#FAIL }" ;; esac
    [ "$hr" = PASS ]; check $? "head green: $n"
  done
fi

step "C. review-only edge cases (head + edge/*.rs; not part of the PR)"
mkdir -p "$SCR/headedge" && git -C "$REPO" archive "$HEAD" | tar -x -C "$SCR/headedge"
mkdir -p "$SCR/headedge/.git/refs/heads" && echo "$HEAD" > "$SCR/headedge/.git/HEAD"
touch -d "@$(git -C "$REPO" log -1 --format=%ct "$HEAD")" "$SCR/headedge/.git/HEAD"
cat "$HERE/edge/network_edge.rs" >> "$SCR/headedge/$NETF"
append_mod "$SCR/headedge/$RTF" "$HERE/edge/runtime_edge.rs" && append_mod "$SCR/headedge/$RTF" "$HERE/edge/base_redial.rs"
check $? "edge tests appended to head copies"
head_redial="not run"
if en=$(build headedge headedge-network-lib -p postfiat-network --lib) && er=$(build headedge headedge-node-lib -p postfiat-node --lib); then
  check 0 "head+edge builds"
  for n in $EDGE_NET $EDGE_RT; do
    case " $EDGE_RT " in *" $n "*) r=$(run_one "$er" "cobalt_v2_runtime::tests::$n") ;; *) r=$(run_one "$en" "cobalt_v2::tests::$n") ;; esac
    echo "  edge $n: $r"
    [ "$r" = PASS ] && check 0 "edge $n ran (PASS)" || echo "  EDGE-FINDING $n (recorded as a finding, not a harness failure)"
  done
  head_redial=$(run_one "$er" "cobalt_v2_runtime::tests::$REDIAL")
  echo "  head $REDIAL: $head_redial"
  [ "$head_redial" = PASS ]; check $? "head green: $REDIAL"
else
  check 1 "head+edge builds"; first_errors headedge-network-lib; first_errors headedge-node-lib
fi

step "D. review-only base-compatible redial test (base + edge/base_redial.rs; not part of the PR)"
mkdir -p "$SCR/baseredial" && git -C "$REPO" archive "$BASE" | tar -x -C "$SCR/baseredial"
mkdir -p "$SCR/baseredial/.git/refs/heads" && echo "$BASE" > "$SCR/baseredial/.git/HEAD"
touch -d "@$(git -C "$REPO" log -1 --format=%ct "$BASE")" "$SCR/baseredial/.git/HEAD"
append_mod "$SCR/baseredial/$RTF" "$HERE/edge/base_redial.rs"
check $? "redial test appended to the base copy"
if br=$(build baseredial baseredial-node-lib -p postfiat-node --lib); then
  check 0 "base+redial test builds (base APIs only)"
  base_redial=$(run_one "$br" "cobalt_v2_runtime::tests::$REDIAL")
  case "$base_redial" in PASS) v=GREEN-AT-BASE ;; "FAIL not-found") v=HARNESS ;; *) v=ASSERT-RED ;; esac
  printf '%-14s %-10s %-10s %s\n' result base head test
  printf '%-14s %-10s %-10s %s\n' "$v" "${base_redial%% *}" "${head_redial%% *}" "cobalt_v2_runtime::tests::$REDIAL"
  case "$base_redial" in FAIL*) echo "    base: ${base_redial#FAIL }" ;; esac
  [ "$v" != HARNESS ]; check $? "base run found the redial test"
else
  check 1 "base+redial test builds (base APIs only)"; first_errors baseredial-node-lib
fi

touch "$OUT/stale.txt"; n=$(wc -l < "$OUT/stale.txt")
[ "$n" -eq 0 ]; check $? "every build recompiled the PR crates from its own workspace ($n stale)"
echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
