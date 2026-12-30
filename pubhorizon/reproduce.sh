#!/usr/bin/env bash
# reproduce.sh: offline re-derivation of the committed pubhorizon results (stdlib python3 only, no network).
# 1. runs the unit tests; 2. rebuilds report/horizon-summary.{json,md} from data/horizon.jsonl;
# 3. rebuilds report/map.{json,md} with map_reports.py --offline from data/horizon.jsonl + data/spotchecks.jsonl
# and the committed reports; 4. compares every rebuilt file byte-for-byte (cmp) with the committed one.
# Usage: bash pubhorizon/reproduce.sh   (from any directory of the repo)
# Prints one CHECK line per step and ends with "RESULT fails=N"; exit 0 only if N=0, 2 on a missing input/tool.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8 PYTHONDONTWRITEBYTECODE=1
cd "$(git -C "$(dirname "$0")" rev-parse --show-toplevel)/pubhorizon" || exit 2
for t in python3 cmp sha256sum; do
  command -v "$t" >/dev/null || { echo "missing tool: $t" >&2; exit 2; }
done
for f in data/horizon.jsonl data/spotchecks.jsonl report/horizon-summary.json report/horizon-summary.md \
  report/map.json report/map.md; do
  [ -f "$f" ] || { echo "missing input: pubhorizon/$f" >&2; exit 2; }
done
T="$(mktemp -d)"
trap 'rm -rf "$T"' EXIT
fails=0
check() { # <0|1> <text>
  if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi
}
same() { # <committed> <rebuilt>
  echo "  sha256 committed $1: $(sha256sum < "$1" | cut -d' ' -f1)"
  echo "  sha256 rebuilt   <tmp>/$(basename "$2"): $(sha256sum < "$2" | cut -d' ' -f1)"
  cmp "$1" "$2"
  check $? "$1 byte-identical"
}

echo "pubhorizon reproduce (offline) - $(date -u +%FT%TZ)"
echo "HEAD $(git rev-parse HEAD)$(git diff --quiet HEAD -- . || echo ' (+ uncommitted changes in pubhorizon/)')"
echo "python $(python3 -c 'import platform; print(platform.python_version())')"
echo "data/horizon.jsonl rows: $(wc -l < data/horizon.jsonl)"

echo; echo "== unit tests"
python3 -I -m unittest discover -s tests 2>&1 | sed 's/^/  | /'
check "${PIPESTATUS[0]}" "unit tests pass"

echo; echo "== horizon summary"
python3 -I summarize_horizon.py --horizon data/horizon.jsonl --out "$T/report" 2>&1 | sed "s#$T#<tmp>#g; s/^/  | /"
check "${PIPESTATUS[0]}" "summarize_horizon.py exit 0"
for f in horizon-summary.json horizon-summary.md; do same "report/$f" "$T/report/$f"; done

echo; echo "== report map (--offline)"
cp data/spotchecks.jsonl "$T/spotchecks.jsonl"
python3 -I map_reports.py --horizon data/horizon.jsonl --spot-file "$T/spotchecks.jsonl" --out "$T/report" \
  --offline 2>&1 | sed "s#$T#<tmp>#g; s/^/  | /"
check "${PIPESTATUS[0]}" "map_reports.py --offline exit 0"
cmp data/spotchecks.jsonl "$T/spotchecks.jsonl"
check $? "--offline left the spot-check file unchanged"
for f in map.json map.md; do same "report/$f" "$T/report/$f"; done

echo; echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
