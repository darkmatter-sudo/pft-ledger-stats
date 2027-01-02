#!/usr/bin/env bash
# Test stage of the independent Linux review of postfiatorg/postfiatl1v2 PR #981: runs, by name, every test in the
# suites the PR adds to or changes, from the base and head lib test binaries that build.sh produced, and classifies
# each test as
#   new-green / new-red   listed only at head, passed / failed at head
#   kept-green            listed at both pins, passed at both
#   kept-changed          listed at both pins, result differs (a regression or a fix: quoted)
#   kept-red              listed at both pins, failed at both
# Groups (binary | filter | expected runnable count at head, from the PR body / grep of the head source):
#   cobalt-lib  | v2::                  consensus_cobalt v2 suite (slots.rs, sync.rs, sync_tests.rs changed)
#   network-lib | cobalt_v2             network cobalt_v2 suite (cobalt_v2.rs changed)
#   node-lib    | cobalt_v2_runtime     node runtime suite (cobalt_v2_runtime.rs changed; 11 new check_memory_ tests)
# The 12 new tests (1 consensus + 11 runtime) must all be new-green; every other listed test must be kept-green.
# Usage: tests.sh <bin dir> <out dir> <scratch dir> [test threads, default 3]
#   <bin dir>  build.sh's <out dir>/bin (base/head-cobalt-lib, -network-lib, -node-lib)
#   <out dir>  new or empty dir; receives one redacted transcript per (group, pin) in runs/ and results.tsv
#   <scratch dir>  build.sh's <scratch dir>; its base/ and head/ git-archive workspaces are mounted read-only at /src
# Every run is a throwaway container of the local image rust:1.95.0-bookworm with --network none, --memory 4500m,
# --cpus 3, the binaries and the pin's workspace mounted read-only and a 3600 s timeout, one run at a time. No live
# node, key, wallet or RPC is touched. PR981_GROUPS=<regex> limits the run to matching groups (development runs only).
# Prints per-group counts and ends with "RESULT fails=N"; a fail is a harness problem (missing binary, timeout, no
# "test result:" line, a listed test without a result line), a count mismatch, or any test that is not green at
# head that step R does not classify as a pre-existing flake.
# Step R re-runs every test that was not green in its suite run alone (--exact, --test-threads 1), REPEAT times
# (default 10) at base and at head. "wall-clock deadline" = a kept test (listed at both pins) whose every failure, in
# the suite run and in the re-runs at both pins, panics at one of the two wall-clock assertions in unchanged test code
# (DEADLINES below); timing.sh then proves those are timing-only with relaxed deadlines. Anything else counts as a
# fail. Exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8
HOME=${HOME:-$(getent passwd "$(id -u)" | cut -d: -f6)}

IMG=rust:1.95.0-bookworm
MEM=4500m
CPUS=3
TIMEOUT=3600
REPEAT=${PR981_REPEAT:-10}
# wall-clock assertions (identical at base and head): cob_20 elapsed < 1 s; network until() 5 s deadline
DEADLINES="crates/consensus_cobalt/src/v2/value_tests.rs:264 crates/network/src/cobalt_v2/tests.rs:92"
GROUPS_SPEC="cobalt-lib|v2::
network-lib|cobalt_v2
node-lib|cobalt_v2_runtime"
NEW_TESTS="v2::slots_tests::sync_tests::answer_get_messages_omits_remembered_checks_on_start_0_and_1_and_keys_by_digest
cobalt_v2_runtime::tests::check_memory_"
if [ -n "${PR981_GROUPS:-}" ]; then
  GROUPS_SPEC=$(grep -E -- "$PR981_GROUPS" <<< "$GROUPS_SPEC") || { echo "PR981_GROUPS matches no group" >&2; exit 2; }
fi

if [ $# -lt 3 ] || [ $# -gt 4 ]; then echo "usage: $0 <bin dir> <out dir> <scratch dir> [test threads]" >&2; exit 2; fi
for tool in docker sha256sum awk sed grep sort comm timeout; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
docker image inspect "$IMG" >/dev/null 2>&1 || { echo "missing local docker image: $IMG" >&2; exit 2; }
BINDIR=$(cd "$1" && pwd) || exit 2
for b in base-cobalt-lib head-cobalt-lib base-network-lib head-network-lib base-node-lib head-node-lib; do
  [ -x "$BINDIR/$b" ] || { echo "missing $BINDIR/$b (run build.sh)" >&2; exit 2; }
done
mkdir -p "$2" && OUT=$(cd "$2" && pwd) || exit 2
[ -z "$(ls -A "$OUT")" ] || { echo "not empty: $OUT" >&2; exit 2; }
SCR=$(cd "$3" && pwd) || exit 2
for pin in base head; do
  [ -f "$SCR/$pin/Cargo.toml" ] || { echo "missing $SCR/$pin workspace (run build.sh)" >&2; exit 2; }
done
THREADS=${4:-3}
case "$THREADS" in '' | *[!0-9]*) echo "test threads must be an integer" >&2; exit 2 ;; esac
mkdir -p "$OUT/runs" "$OUT/lists" || exit 2

fails=0
check() { # <0|1> <text>
  if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi
}
red() { sed -E "s#$BINDIR#<bin>#g; s#$OUT#<out>#g; s#$SCR#<scratch>#g; s#(^|[ \"'=(:])$HOME/#\1<home>/#g"; }
box() { # <extra docker args...> -- <cmd...>
  local a=()
  while [ "$1" != -- ]; do a+=("$1"); shift; done
  shift
  docker run --rm --network none --memory "$MEM" --memory-swap "$MEM" --cpus "$CPUS" --user "$(id -u):$(id -g)" \
    -e HOME=/tmp -e RUST_BACKTRACE=0 -v "$BINDIR:/b:ro" "${a[@]}" "$IMG" "$@"
}
list() { # <binary> <filter> [--ignored]: sorted test names
  box -- "/b/$1" --list "$2" ${3:+"$3"} 2>/dev/null | sed -n 's/: test$//p' | sort
}

echo "pr981 tests stage - $(date -u +%FT%TZ)"
echo "bundle: tests.sh=$(sha256sum "$0" | cut -c1-16)"
echo "host: $(nproc) cpus, $(awk '/MemTotal/ {printf "%.1f GiB", $2/1048576}' /proc/meminfo), load $(cut -d' ' -f1-3 /proc/loadavg), image $IMG $(docker image inspect -f '{{.Id}}' "$IMG" | cut -c1-19)"
[ -z "${PR981_GROUPS:-}" ] || echo "DEVELOPMENT RUN: groups limited by PR981_GROUPS='$PR981_GROUPS'"
echo "runs: --network none --memory $MEM --cpus $CPUS --test-threads $THREADS, timeout ${TIMEOUT}s, pin workspace ro at /src"
(cd "$BINDIR" && sha256sum base-cobalt-lib head-cobalt-lib base-network-lib head-network-lib base-node-lib head-node-lib) | sed 's/^/  /'
printf 'group\ttest\tbase\thead\tclass\n' > "$OUT/results.tsv"

while IFS='|' read -r kind filter; do
  g=$kind
  echo
  echo "## group $g: $kind binary, filter '$filter'"
  for pin in base head; do
    list "$pin-$kind" "$filter" > "$OUT/lists/$g-$pin.all"
    list "$pin-$kind" "$filter" --ignored > "$OUT/lists/$g-$pin.ignored"
    comm -23 "$OUT/lists/$g-$pin.all" "$OUT/lists/$g-$pin.ignored" > "$OUT/lists/$g-$pin.run"
    echo "  $pin lists $(wc -l < "$OUT/lists/$g-$pin.all") ($(wc -l < "$OUT/lists/$g-$pin.run") run + $(wc -l < "$OUT/lists/$g-$pin.ignored") #[ignore]d)"
    [ "$pin" = base ] || { [ -s "$OUT/lists/$g-$pin.run" ]; check $? "$g: head lists runnable tests"; }
    log="$OUT/runs/$g-$pin.txt"
    if [ ! -s "$OUT/lists/$g-$pin.run" ]; then
      echo "# $pin lists no runnable test under $filter" > "$log"
      echo "  $pin: nothing to run"
      continue
    fi
    t0=$(date +%s)
    {
      echo "# $pin $kind '$filter' start $(date -u +%FT%TZ) load $(cut -d' ' -f1-3 /proc/loadavg)"
      echo "# \$ $pin-$kind '$filter' --test-threads $THREADS"
      timeout --kill-after 30 "$((TIMEOUT + 60))" docker run --rm --network none --memory "$MEM" --memory-swap "$MEM" \
        --cpus "$CPUS" --user "$(id -u):$(id -g)" -e HOME=/tmp -e RUST_BACKTRACE=0 -v "$BINDIR:/b:ro" -v "$SCR/$pin:/src:ro" -w /src "$IMG" \
        timeout "$TIMEOUT" "/b/$pin-$kind" "$filter" --test-threads "$THREADS" 2>&1
      echo "# exit $?"
    } > "$OUT/runs/.raw" 2>&1
    wall=$(( $(date +%s) - t0 ))
    red < "$OUT/runs/.raw" > "$log" && rm -f "$OUT/runs/.raw"
    echo "# wall ${wall}s" >> "$log"
    # some tests re-run this binary as a child process (--exact NAME), whose own "test result:" lines come first;
    # the run's own summary is the last one
    summary=$(grep '^test result:' "$log" | tail -1)
    echo "  $pin: exit=$(sed -n 's/^# exit //p' "$log" | tail -1) wall=${wall}s ${summary:-NO RESULT LINE} (runs/$g-$pin.txt)"
    [ -n "$summary" ]; check $? "$g $pin produced a 'test result:' line"
    done_n=$(echo "$summary" | awk '{for (i = 1; i <= NF; i++) if ($(i + 1) ~ /^(passed|failed);$/) n += $i} END {print n + 0}')
    [ "$done_n" -eq "$(wc -l < "$OUT/lists/$g-$pin.run")" ]
    check $? "$g $pin: summary passed+failed ($done_n) = runnable listed tests ($(wc -l < "$OUT/lists/$g-$pin.run"))"
    # per-test result lines; tests that print their own output may split "... ok" onto a later line, so take the
    # name/status pair from "test NAME ... STATUS" where present and from "---- NAME stdout ----" for failures
    sed -nE 's/^test ([^ ]+) \.\.\. (ok|FAILED|ignored)$/\1\t\2/p' "$log" | sort -u > "$OUT/lists/$g-$pin.status"
    sed -nE 's/^---- ([^ ]+) stdout ----$/\1\tFAILED/p' "$log" | sort -u >> "$OUT/lists/$g-$pin.status"
    sort -u -o "$OUT/lists/$g-$pin.status" "$OUT/lists/$g-$pin.status"
    missing=$(cut -f1 "$OUT/lists/$g-$pin.status" | sort -u | comm -23 "$OUT/lists/$g-$pin.run" - | wc -l)
    [ "$missing" -eq 0 ]; check $? "$g $pin: every runnable listed test has a result line ($missing missing)"
  done
  # classify every runnable test of the union
  sort -u "$OUT/lists/$g-base.run" "$OUT/lists/$g-head.run" | while read -r t; do
    st() { [ -f "$OUT/lists/$g-$1.status" ] || { echo absent; return; }
      s=$(awk -F'\t' -v t="$t" '$1 == t {print $2}' "$OUT/lists/$g-$1.status" | sort -u | paste -sd/)
      if [ -n "$s" ]; then echo "$s"; elif grep -qxF "$t" "$OUT/lists/$g-$1.all"; then echo missing; else echo absent; fi; }
    b=$(st base); h=$(st head)
    case "$b/$h" in
      absent/ok) c=new-green ;;
      absent/*) c=new-red ;;
      ok/ok) c=kept-green ;;
      FAILED/FAILED) c=kept-red ;;
      *) c=kept-changed ;;
    esac
    printf '%s\t%s\t%s\t%s\t%s\n' "$g" "$t" "$b" "$h" "$c" >> "$OUT/results.tsv"
  done
  awk -F'\t' -v g="$g" '$1 == g {n[$5]++} END {printf "  classes:"; for (c in n) printf " %s=%d", c, n[c]; print ""}' "$OUT/results.tsv"
  awk -F'\t' -v g="$g" '$1 == g && $5 ~ /^new-/ {printf "  %-11s %s (base %s, head %s)\n", $5, $2, $3, $4}' "$OUT/results.tsv"
  awk -F'\t' -v g="$g" '$1 == g && $5 !~ /^(new-green|kept-green)$/ {printf "  NOT GREEN %-12s %s (base %s, head %s)\n", $5, $2, $3, $4}' "$OUT/results.tsv"
  bad=$(awk -F'\t' -v g="$g" '$1 == g && $4 != "ok" {n++} END {print n + 0}' "$OUT/results.tsv")
  echo "  $g: $bad runnable test(s) not ok at head in the suite run (-> step R)"
done <<< "$GROUPS_SPEC"

echo
echo "## the PR's new tests"
newl=$(awk -F'\t' 'NR > 1 && $5 ~ /^new-/ {print $2 "\t" $5}' "$OUT/results.tsv")
# shellcheck disable=SC2001
sed 's/^/  /' <<< "$newl"
nnew=$(grep -c . <<< "$newl")
exp=0
while read -r p; do exp=$((exp + $(awk -F'\t' -v p="$p" 'NR > 1 && index($2, p) == 1 && $5 ~ /^new-/' "$OUT/results.tsv" | wc -l))); done <<< "$NEW_TESTS"
echo "  new tests listed only at head: $nnew (matching the PR's new test names: $exp)"
if [ -z "${PR981_GROUPS:-}" ]; then
  [ "$nnew" -eq 12 ] && [ "$exp" -eq 12 ]; check $? "exactly 12 new tests (1 consensus + 11 runtime check_memory_), all by the PR's names"
fi
ng=$(awk -F'\t' 'NR > 1 && $5 == "new-green"' "$OUT/results.tsv" | wc -l)
[ "$ng" -eq "$nnew" ]; check $? "every new test is new-green ($ng of $nnew)"

echo
echo "## R. isolated re-runs of every test not green in its suite run (--exact --test-threads 1, $REPEAT x per pin)"
panicloc() { sed -nE 's/.*panicked at ([^ ]+:[0-9]+):[0-9]+:?$/\1/p' "$1" | sort -u | paste -sd,; }
nflaky=0; nreg=0
printf 'group\ttest\tbase_ok\tbase_failed\thead_ok\thead_failed\tpanic_at\tverdict\n' > "$OUT/reruns.tsv"
mkdir -p "$OUT/reruns"
while IFS=$'\t' read -r g t b h c; do
  declare -A ok=() ko=()
  locs=
  for pin in base head; do
    ok[$pin]=0; ko[$pin]=0
    [ "$c" = new-green ] || [ "$c" = new-red ] && [ "$pin" = base ] && continue
    for i in $(seq 1 "$REPEAT"); do
      r="$OUT/reruns/$g-${t##*::}-$pin-$i.txt"
      { echo "# \$ $pin-$g '$t' --exact --test-threads 1 (run $i)"
        timeout --kill-after 30 660 docker run --rm --network none --memory "$MEM" --memory-swap "$MEM" --cpus "$CPUS" \
          --user "$(id -u):$(id -g)" -e HOME=/tmp -e RUST_BACKTRACE=0 -v "$BINDIR:/b:ro" -v "$SCR/$pin:/src:ro" -w /src \
          "$IMG" timeout 600 "/b/$pin-$g" "$t" --exact --test-threads 1 2>&1
        echo "# exit $?"; } 2>&1 | red > "$r"
      res=$(grep '^test result:' "$r" | tail -1)
      case "$res" in
        "test result: ok. 1 passed; 0 failed;"*) ok[$pin]=$((ok[$pin] + 1)) ;;
        "test result: FAILED. 0 passed; 1 failed;"*) ko[$pin]=$((ko[$pin] + 1)); locs="$locs,$pin=$(panicloc "$r")" ;;
        *) echo "  no usable result line: reruns/${r##*/}"; ko[$pin]=$((ko[$pin] + 1)); locs="$locs,$pin=none" ;;
      esac
    done
  done
  for pin in base head; do
    [ -f "$OUT/runs/$g-$pin.txt" ] && locs="$locs,$pin=$(awk -v t="---- $t stdout ----" '$0 == t {f = 1; next}
      f && /^---- / {exit} f && /panicked at/ {print; exit}' "$OUT/runs/$g-$pin.txt" \
      | sed -nE 's/.*panicked at ([^ ]+:[0-9]+):[0-9]+:?$/\1/p')"
  done
  ul=$(tr ',' '\n' <<< "$locs" | sed -n 's/^[a-z]*=//p' | grep . | sort -u | paste -sd' ')
  known=1
  [ -n "$ul" ] && for l in $ul; do case " $DEADLINES " in *" $l "*) ;; *) known=0 ;; esac; done
  [ -n "$ul" ] || known=0
  if [ "${c#new-}" = "$c" ] && [ "$known" -eq 1 ]; then
    v="wall-clock-deadline"; nflaky=$((nflaky + 1))
  else
    v="not-explained"; nreg=$((nreg + 1))
  fi
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$g" "$t" "${ok[base]}" "${ko[base]}" "${ok[head]}" "${ko[head]}" "${ul:--}" "$v" >> "$OUT/reruns.tsv"
  echo "  RERUN $t: suite base=$b head=$h; isolated base ok=${ok[base]} failed=${ko[base]}, head ok=${ok[head]} failed=${ko[head]}; panics at ${ul:--} -> $v"
  unset ok ko
done < <(awk -F'\t' 'NR > 1 && $5 !~ /^(new-green|kept-green)$/' "$OUT/results.tsv")
kc=$(awk -F'\t' 'NR > 1 && $5 !~ /^(new-green|kept-green)$/' "$OUT/results.tsv" | wc -l)
echo "  not green in the suite runs: $kc; wall-clock deadline only (-> timing.sh): $nflaky; not explained: $nreg"
[ "$nreg" -eq 0 ]; check $? "every test not green in its suite run failed only at a listed wall-clock assertion ($nreg not explained)"

echo
echo "## totals (class count)"
awk -F'\t' 'NR > 1 {n[$5]++} END {for (c in n) printf "  %-12s %d\n", c, n[c]}' "$OUT/results.tsv" | sort
ign_h=$(cat "$OUT"/lists/*-head.ignored | wc -l)
ign_b=$(cat "$OUT"/lists/*-base.ignored | wc -l)
echo "  #[ignore]d in the groups (not run): head $ign_h, base $ign_b"
echo "load at end $(cut -d' ' -f1-3 /proc/loadavg)"
echo
echo "$(date -u +%FT%TZ) RESULT fails=$fails"
[ "$fails" -eq 0 ]
