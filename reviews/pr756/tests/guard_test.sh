#!/usr/bin/env bash
# Exercise the row guard of postfiatl1v2 benchmarks/fee-sizing/run (PR #756) with a stub `cargo`.
# Usage: guard_test.sh <path to the PR's benchmarks/fee-sizing/run> <empty scratch dir>
# The real script is copied unchanged into <scratch>/tree/benchmarks/fee-sizing/run; a stub `cargo`
# first on PATH prints N JSON rows (split over its two calls), libtest-style noise on stdout, and
# records the RAYON_NUM_THREADS it saw. Each case prints GUARD lines; ends with "GUARD_RESULT fails=N".
set -uo pipefail
RUN=${1:?usage: guard_test.sh <run script> <scratch dir>}
SCR=${2:?usage: guard_test.sh <run script> <scratch dir>}
for tool in bash awk grep wc cp mkdir; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
mkdir -p "$SCR/tree/benchmarks/fee-sizing" "$SCR/bin" || exit 2
cp "$RUN" "$SCR/tree/benchmarks/fee-sizing/run" && chmod +x "$SCR/tree/benchmarks/fee-sizing/run" || exit 2
cat > "$SCR/bin/cargo" <<'STUB'
#!/usr/bin/env bash
# stub cargo: call 1 (execution crate) prints STUB_ROWS1 rows, call 2 (node crate) STUB_ROWS2 rows
n=$STUB_ROWS2; [ "$*" = "${*#*postfiat-execution}" ] || n=$STUB_ROWS1
echo "rayon=${RAYON_NUM_THREADS:-unset} args=$*" >> "$STUB_DIR/calls"
echo "running 9 tests"
for i in $(seq 1 "$n"); do echo; echo "{\"current_min_fee_atoms\":1,\"family\":\"f$i\",\"samples\":40}"; done
echo '{"not_a_row":true}'
echo "test result: ok. 1 passed; 0 failed"
exit "${STUB_RC:-0}"
STUB
chmod +x "$SCR/bin/cargo"
fails=0
case_run() { # <name> <rows1> <rows2> <cargo rc> <want exit 0|nonzero> <want stdout rows>
  local name=$1 r1=$2 r2=$3 crc=$4 want=$5 wrows=$6 rc rows noise
  rm -f "$SCR/calls"
  PATH="$SCR/bin:$PATH" STUB_DIR=$SCR STUB_ROWS1=$r1 STUB_ROWS2=$r2 STUB_RC=$crc RAYON_NUM_THREADS=3 \
    "$SCR/tree/benchmarks/fee-sizing/run" > "$SCR/$name.out" 2> "$SCR/$name.err"; rc=$?
  rows=$(grep -c '"family":' "$SCR/$name.out"); noise=$(grep -vc '^{.*"family":' "$SCR/$name.out")
  local ok=1
  if [ "$want" = 0 ]; then [ "$rc" = 0 ] || ok=0; else [ "$rc" != 0 ] || ok=0; fi
  [ "$rows" = "$wrows" ] && [ "$noise" = 0 ] || ok=0
  echo "GUARD $name rows=$((r1 + r2)) (exec $r1 + node $r2) cargo_rc=$crc -> exit=$rc stdout_rows=$rows" \
    "stdout_non_row_lines=$noise stderr_lines=$(wc -l < "$SCR/$name.err") rayon_seen=$(cut -d' ' -f1 "$SCR/calls" | sort -u | tr '\n' ' ')" \
    "-> $([ $ok = 1 ] && echo ok || echo FAIL) (want exit ${want/nonzero/!=0}, $wrows rows on stdout)"
  [ $ok = 1 ] || fails=$((fails + 1))
}
case_run rows14 9 5 0 0 14
case_run rows13 9 4 0 nonzero 13
case_run rows15 9 6 0 nonzero 15
case_run rows0 0 0 0 nonzero 0
case_run cargo_fail_exec 9 5 101 nonzero 9   # set -e stops before the node crate: partial stdout, nonzero exit
grep -q '^rayon=8 ' "$SCR/calls" && ! grep -qv '^rayon=8 ' "$SCR/calls"
r=$?; echo "GUARD rayon: caller exported RAYON_NUM_THREADS=3, cargo saw $(cut -d' ' -f1 "$SCR/calls" | sort -u | tr '\n' ' ')-> $([ $r = 0 ] && echo 'ok (script overrides the caller)' || echo FAIL)"
[ $r = 0 ] || fails=$((fails + 1))
echo "GUARD_RESULT fails=$fails"
[ "$fails" = 0 ]
