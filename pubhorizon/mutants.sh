#!/usr/bin/env bash
# mutants.sh: prove the pubhorizon unit tests catch five plausible bugs. Each mutant is one exact text substitution
# in a throwaway copy of pubhorizon/ (never in this checkout); the named test must FAIL on the mutant, and the whole
# suite must pass on the unmutated copy (control).
# Usage: bash pubhorizon/mutants.sh            (from any directory of the repo; stdlib python3 only, no network)
#   M1 floor-off-by-one     lib_horizon.held(): lo <= ledger  ->  lo - 1 <= ledger      (floor-1 counted as held)
#   M2 first-segment-only   lib_horizon.floor_tip(): tip = max(hi)  ->  segs[0][1]      (2nd segment ignored)
#   M3 error-as-present     probe_edges.outcome(): an RPC error (lgrNotFound) -> "present"
#   M4 match-swapped        map_reports.verdict(): MATCH and MISMATCH exchanged
#   M5 reask-below-floor    probe_edges.Prober.get(): ledger >= floor -> ledger >= floor - 1  (F-1 re-asked)
# Each case prints the substitution count (must be exactly 1), the test command, every FAIL/ERROR line with its
# untruncated reason, and CHECK ok/FAIL. Ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8 PYTHONDONTWRITEBYTECODE=1
cd "$(git -C "$(dirname "$0")" rev-parse --show-toplevel)/pubhorizon" || exit 2
command -v python3 >/dev/null || { echo "missing tool: python3" >&2; exit 2; }
T="$(mktemp -d)"
trap 'rm -rf "$T"' EXIT
fails=0
check() { # <0|1> <text>
  if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi
}
fresh() { # clean copy of the tracked pubhorizon sources in $T/w
  rm -rf "$T/w" && mkdir -p "$T/w/tests" && cp ./*.py "$T/w/" && cp tests/*.py "$T/w/tests/"
}
mutate() { # <file> <old> <new>: replace exactly one occurrence, print the count
  python3 -I - "$T/w/$1" "$2" "$3" <<'EOF'
import sys
path, old, new = sys.argv[1:]
src = open(path).read()
n = src.count(old)
print(f"  substitution in {path.rsplit('/w/', 1)[1]}: {n} occurrence(s)")
print(f"    - {old}")
print(f"    + {new}")
if n != 1:
    sys.exit(1)
open(path, "w").write(src.replace(old, new))
EOF
}
case_() { # <name> <file> <old> <new> <test id>
  local name=$1 file=$2 old=$3 new=$4 test=$5
  echo; echo "== $name"
  fresh
  mutate "$file" "$old" "$new" || { check 1 "$name: substitution must apply exactly once"; return; }
  echo "  \$ python3 -I -m unittest discover -s tests -v -k $test"
  out="$(cd "$T/w" && python3 -I -m unittest discover -s tests -v -k "$test" 2>&1)"
  local rc=$?
  # failing test, the assert that fired (test-file frame + source line), the exception, and the totals
  printf '%s\n' "$out" | grep -E -A1 '^(FAIL|ERROR):|File ".*test_pubhorizon\.py"|^[A-Za-z]*Error|^Ran |^FAILED|^OK' \
    | grep -v -E '^(--|-{20,}|Traceback.*)$' | sed "s#$T#<tmp>#g; s/^/  | /"
  echo "  (exit $rc)"
  if [ "$rc" -ne 0 ] && printf '%s\n' "$out" | grep -E '^FAILED' >/dev/null; then
    check 0 "$name killed by $test"
  else
    check 1 "$name survived $test"
  fi
}

echo "pubhorizon mutants - $(date -u +%FT%TZ)"
echo "HEAD $(git rev-parse HEAD)$(git diff --quiet HEAD -- . || echo ' (+ uncommitted changes in pubhorizon/)')"
echo "python $(python3 -c 'import platform; print(platform.python_version())')"
sha256sum ./*.py tests/*.py | sed 's/^/  /'

echo; echo "== control (no mutation, whole suite)"
fresh
out="$(cd "$T/w" && python3 -I -m unittest discover -s tests 2>&1)"
rc=$?
printf '%s\n' "$out" | tail -3 | sed 's/^/  | /'
echo "  (exit $rc)"
check "$rc" "control: whole suite passes on the unmutated copy"

case_ "M1 floor-off-by-one" lib_horizon.py \
  'return any(lo <= ledger <= hi for lo, hi in segs)' \
  'return any(lo - 1 <= ledger <= hi for lo, hi in segs)' \
  test_held_bounds_are_inclusive_and_gaps_are_not_held
case_ "M2 first-segment-only" lib_horizon.py \
  'return segs[0][0], max(hi for _, hi in segs)' \
  'return segs[0][0], segs[0][1]' \
  test_floor_tip_uses_lowest_and_highest_segment
case_ "M3 error-as-present" probe_edges.py \
  'return result.get("error") or "error", None' \
  'return "present", result' \
  test_probe_edges_floor_minus_one_missing_floor_present
case_ "M4 match-swapped" map_reports.py \
  'return "MATCH" if public_hash and public_hash.upper() == next(iter(committed)) else "MISMATCH"' \
  'return "MISMATCH" if public_hash and public_hash.upper() == next(iter(committed)) else "MATCH"' \
  test_verdict
case_ "M5 reask-below-floor" probe_edges.py \
  'while row["status"] == "lgrNotFound" and ledger >= floor and n < self.reask:' \
  'while row["status"] == "lgrNotFound" and ledger >= floor - 1 and n < self.reask:' \
  test_in_range_lgrnotfound_is_reasked_and_every_answer_kept

echo; echo "$(date -u +%FT%TZ) RESULT fails=$fails"
[ "$fails" -eq 0 ]
