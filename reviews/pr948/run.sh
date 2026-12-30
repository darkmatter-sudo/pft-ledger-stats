#!/usr/bin/env bash
# Run stage of the independent Linux review of postfiatorg/postfiatl1v2 PR #948: runs the WHOLE
# cobalt_v2_six_process test file (every test in the binary, --test-threads 1) from the head test binary that
# build.sh produced, N times with --cpus 2 and N times with --cpus 4 under the same --memory cap, interleaved
# (2,4,2,4,...) so a slow period hits both CPU limits alike.
# Usage: run.sh <bin dir> <out dir> [N per CPU limit, default 10]
#   <bin dir>  build.sh's <out dir>/bin (head-six-process)
#   <out dir>  new or empty dir; receives one redacted transcript per run (runs/), results.tsv and tests.tsv
# Every run is a fresh throwaway container of the local image rust:1.95.0-bookworm with --network none,
# --memory 4500m --memory-swap 4500m, the binary mounted read-only and a 1800 s timeout; the first run of each CPU
# limit also prints the container's own cgroup memory.max / cpu.max. No live node, key, wallet or RPC is touched.
# A harness fail (missing binary, timeout, no test result line) counts in "RESULT fails=N"; test failures are the
# data and are counted and quoted. Exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8
HOME=${HOME:-$(getent passwd "$(id -u)" | cut -d: -f6)}

IMG=rust:1.95.0-bookworm
BIN=head-six-process
MEM=4500m
TIMEOUT=1800

if [ $# -lt 2 ] || [ $# -gt 3 ]; then echo "usage: $0 <bin dir> <out dir> [N per CPU limit]" >&2; exit 2; fi
for tool in docker sha256sum awk sed grep timeout paste; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
docker image inspect "$IMG" >/dev/null 2>&1 || { echo "missing local docker image: $IMG" >&2; exit 2; }
BINDIR=$(cd "$1" && pwd) || exit 2
[ -x "$BINDIR/$BIN" ] || { echo "missing $BINDIR/$BIN" >&2; exit 2; }
mkdir -p "$2" && OUT=$(cd "$2" && pwd) || exit 2
[ -z "$(ls -A "$OUT")" ] || { echo "not empty: $OUT" >&2; exit 2; }
N=${3:-10}
case "$N" in '' | *[!0-9]*) echo "N must be an integer" >&2; exit 2 ;; esac
mkdir -p "$OUT/runs" || exit 2

fails=0
check() { if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi; }
red() { sed -E "s#$BINDIR#<bin>#g; s#$OUT#<out>#g; s#(^|[ \"'=(:])$HOME/#\1<home>/#g"; }

echo "pr948 run stage - $(date -u +%FT%TZ)"
echo "bundle: run.sh=$(sha256sum "$0" | cut -c1-16)"
echo "host: $(nproc) cpus, $(awk '/MemTotal/ {printf "%.1f GiB", $2/1048576}' /proc/meminfo), load $(cut -d' ' -f1-3 /proc/loadavg), image $IMG $(docker image inspect -f '{{.Id}}' "$IMG" | cut -c1-19)"
(cd "$BINDIR" && sha256sum "$BIN") | sed 's/^/  /'
docker run --rm --network none --user "$(id -u):$(id -g)" -v "$BINDIR:/bin2:ro" "$IMG" "/bin2/$BIN" --list 2>/dev/null \
  | grep ': test$' | sed 's/: test$//' > "$OUT/tests.txt"
NT=$(wc -l < "$OUT/tests.txt")
echo "tests in the file ($NT):"; sed 's/^/  /' "$OUT/tests.txt"
[ "$NT" -gt 0 ]; check $? "test list read from the binary"
echo "each run: $BIN --test-threads 1 (all $NT tests); --cpus 2 x $N and --cpus 4 x $N interleaved; --memory $MEM --memory-swap $MEM, --network none, timeout ${TIMEOUT}s"
printf 'cpus\trun\texit\twall_s\tpassed\tfailed\tresult\tfailed_tests\tfirst_failure_line\n' > "$OUT/results.tsv"

one() { # <cpus> <i>
  local cpus=$1 i=$2 log t0 rc wall result fl passed failed ft pre=""
  log="$OUT/runs/cpus$cpus-$i.txt"
  # shellcheck disable=SC2016 # expanded inside the container
  [ "$i" -eq 1 ] && pre='echo "# cgroup memory.max=$(cat /sys/fs/cgroup/memory.max) memory.swap.max=$(cat /sys/fs/cgroup/memory.swap.max) cpu.max=$(cat /sys/fs/cgroup/cpu.max)"; '
  t0=$(date +%s)
  {
    echo "# cpus=$cpus run $i start $(date -u +%FT%TZ) load $(cut -d' ' -f1-3 /proc/loadavg)"
    timeout --kill-after 30 "$((TIMEOUT + 60))" docker run --rm --network none --memory "$MEM" --memory-swap "$MEM" \
      --cpus "$cpus" --user "$(id -u):$(id -g)" -e HOME=/tmp -e RUST_BACKTRACE=0 -v "$BINDIR:/bin2:ro" "$IMG" \
      bash -c "${pre}timeout $TIMEOUT /bin2/$BIN --test-threads 1 2>&1"
    echo "# exit $?"
  } > "$OUT/runs/.raw" 2>&1
  rc=$(sed -n 's/^# exit //p' "$OUT/runs/.raw" | tail -1)
  wall=$(( $(date +%s) - t0 ))
  red < "$OUT/runs/.raw" > "$log" && rm -f "$OUT/runs/.raw"
  echo "# wall ${wall}s" >> "$log"
  passed=$(sed -nE 's/^test result: [A-Za-z]+\. ([0-9]+) passed; ([0-9]+) failed.*/\1/p' "$log" | tail -1)
  failed=$(sed -nE 's/^test result: [A-Za-z]+\. ([0-9]+) passed; ([0-9]+) failed.*/\2/p' "$log" | tail -1)
  if [ -z "$passed" ]; then result=HARNESS; passed=-; failed=-
  elif [ "$failed" -eq 0 ] && [ "$passed" -eq "$NT" ]; then result=PASS
  else result=FAIL; fi
  ft=$(sed -nE 's/^test (.*) \.\.\. FAILED$/\1/p' "$log" | paste -sd, -)
  fl=$(grep -m1 -A1 'panicked at' "$log" | paste -sd ' ' | cut -c1-300)
  [ "$result" = PASS ] && fl=""
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$cpus" "$i" "$rc" "$wall" "$passed" "$failed" "$result" "$ft" "$fl" >> "$OUT/results.tsv"
  echo "RUN cpus=$cpus $i exit=$rc wall=${wall}s passed=$passed failed=$failed $result${ft:+ [$ft]}${fl:+ | $fl} (runs/$(basename "$log"))"
  [ "$i" -eq 1 ] && grep '^# cgroup' "$log" | sed 's/^/  /'
  [ "$result" != HARNESS ]; check $? "cpus=$cpus run $i produced a test result line"
}

for i in $(seq 1 "$N"); do one 2 "$i"; one 4 "$i"; done
grep -q "memory.max=4718592000 memory.swap.max=0 cpu.max=200000 100000" "$OUT/runs/cpus2-1.txt"; check $? "cpus=2 container cgroup readback (4500m, swap 0, 2 cpus)"
grep -q "memory.max=4718592000 memory.swap.max=0 cpu.max=400000 100000" "$OUT/runs/cpus4-1.txt"; check $? "cpus=4 container cgroup readback (4500m, swap 0, 4 cpus)"

echo
echo "## counts (cpus runs pass fail harness median_wall_s)"
awk -F'\t' 'NR > 1 {k = "cpus=" $1; n[k]++; c[k, $7]++; w[k] = w[k] " " $4}
  END {for (k in n) {split(substr(w[k], 2), a, " "); m = asort(a); med = (m % 2) ? a[(m + 1) / 2] : (a[m / 2] + a[m / 2 + 1]) / 2;
    printf "  %-8s runs=%d pass=%d fail=%d harness=%d median_wall=%s\n", k, n[k], c[k, "PASS"] + 0, c[k, "FAIL"] + 0, c[k, "HARNESS"] + 0, med}}' \
  "$OUT/results.tsv" | sort
echo "per-test failures across all runs:"
awk -F'\t' 'NR > 1 && $8 != "" {n = split($8, t, ","); for (j = 1; j <= n; j++) f[t[j]]++} END {for (k in f) printf "  %s %d\n", k, f[k]}' "$OUT/results.tsv" | sort
echo "load at end $(cut -d' ' -f1-3 /proc/loadavg)"
echo
echo "$(date -u +%FT%TZ) RESULT fails=$fails"
[ "$fails" -eq 0 ]
