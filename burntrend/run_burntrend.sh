#!/usr/bin/env bash
# Recorded run of burntrend (read-only): extract header points at the pinned commit -> fresh point from
# the own node + public RPC -> fee consistency windows -> analysis + chart -> tests + ruff -> SHA256SUMS.
#   PY=/path/to/python-with-pytest-and-matplotlib bash burntrend/run_burntrend.sh <pin-commit> | tee LOG
# Talks to the own node only through `docker exec postfiatd curl` on its loopback admin port (one
# `ledger` call) and to the public RPC with at most 5 `ledger` calls. Signs nothing, changes no node.
set -uo pipefail
PIN=${1:?pinned commit whose tracked files are the input}
: "${PY:?PY=python3 that has pytest and matplotlib (extract/consistency/analysis need only the stdlib)}"
cd "$(dirname "$0")/.." || exit 1
D=burntrend
fails=0
x() {
	local cmd="$*"
	echo "\$ ${cmd//"$PY"/<py>}"
	"$@" 2>&1
	local rc=$?
	echo "(exit $rc)"
	[ "$rc" -eq 0 ] || fails=$((fails + 1))
	return "$rc"
}
echo "# burntrend recorded run | $(date -u +%FT%TZ) | $(sed -n 's/^PRETTY_NAME="\(.*\)"$/\1/p' /etc/os-release) | $("$PY" --version)"
mkdir -p "$D/data" "$D/report"
x git rev-parse "$PIN^{commit}"
x "$PY" -I "$D/extract_points.py" --repo . --commit "$PIN" --out "$D/data/points.json"
x "$PY" -I "$D/fresh_point.py" --out "$D/data/fresh_point.json"
x "$PY" -I "$D/consistency_burntrend.py" --repo . --points "$D/data/points.json"
x "$PY" -I "$D/analyze_burntrend.py" --points "$D/data/points.json" --fresh "$D/data/fresh_point.json" \
	--out "$D/report" --charts
x "$PY" -m pytest -q -p no:cacheprovider tests/test_burntrend_extract.py tests/test_burntrend_analyze.py
x ruff check "$D" tests/test_burntrend_extract.py tests/test_burntrend_analyze.py
x shellcheck "$D/run_burntrend.sh" "$D/fresh_clone.sh"
# shellcheck disable=SC2016 # $1 is expanded by the inner sh
x sh -c 'cd "$1" && sha256sum data/points.json data/fresh_point.json report/REPORT.md report/analysis.json report/intervals.csv report/burn.png >SHA256SUMS && cat SHA256SUMS' _ "$D"
echo "$(date -u +%FT%TZ) RESULT fails=$fails"
[ "$fails" -eq 0 ]
