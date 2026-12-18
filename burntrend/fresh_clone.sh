#!/usr/bin/env bash
# Fresh anonymous clone re-check of burntrend at a published commit (offline: no RPC, no docker):
#   PY=/path/to/python-with-pytest bash burntrend/fresh_clone.sh <published-sha> <pin-commit> | tee LOG
# Clones the public repo anonymously, checks out <published-sha>, verifies burntrend/SHA256SUMS, re-runs
# the extraction at <pin-commit> from the clone's own git objects, the consistency windows and the
# analysis on the committed fresh point, and compares points.json, REPORT.md, analysis.json and
# intervals.csv byte for byte (sha256 of both copies printed). The chart is not rebuilt.
set -uo pipefail
SHA=${1:?published commit}
PIN=${2:?pinned input commit}
REPO=${REPO:-https://github.com/darkmatter-sudo/pft-ledger-stats.git}
: "${PY:?PY=python3 that has pytest (the tools need only the stdlib)}"
fails=0
x() {
	local cmd="$*"
	cmd=${cmd//"$PY"/<py>}
	echo "\$ ${cmd//"$work"/<tmp>}" # no local paths in the published log
	"$@" 2>&1 | sed "s|$work|<tmp>|g"
	local rc=${PIPESTATUS[0]}
	echo "(exit $rc)"
	[ "$rc" -eq 0 ] || fails=$((fails + 1))
	return "$rc"
}
work=$(mktemp -d "${TMPDIR:-$HOME/.cache}/burntrend-clone.XXXXXX")
echo "# burntrend fresh clone | $(date -u +%FT%TZ) | $(sed -n 's/^PRETTY_NAME="\(.*\)"$/\1/p' /etc/os-release) | $("$PY" --version)"
x env GIT_TERMINAL_PROMPT=0 git clone -q "$REPO" "$work/repo" || exit 1
cd "$work/repo" || exit 1
x git -c advice.detachedHead=false checkout -q "$SHA"
x git rev-parse HEAD
D=burntrend
# shellcheck disable=SC2016 # $1 is expanded by the inner sh
x sh -c 'cd "$1" && sha256sum -c SHA256SUMS' _ "$D"
x "$PY" -m pytest -q -p no:cacheprovider tests/test_burntrend_extract.py tests/test_burntrend_analyze.py
mkdir -p "$work/re"
x "$PY" -I "$D/extract_points.py" --repo . --commit "$PIN" --out "$work/re/points.json"
x "$PY" -I "$D/consistency_burntrend.py" --repo . --points "$work/re/points.json"
x "$PY" -I "$D/analyze_burntrend.py" --points "$work/re/points.json" --fresh "$D/data/fresh_point.json" --out "$work/re"
for f in data/points.json report/REPORT.md report/analysis.json report/intervals.csv; do
	x sha256sum "$D/$f" "$work/re/$(basename "$f")"
	x cmp "$D/$f" "$work/re/$(basename "$f")"
done
cd / && rm -rf "$work"
echo "$(date -u +%FT%TZ) CLONE_RESULT fails=$fails"
[ "$fails" -eq 0 ]
