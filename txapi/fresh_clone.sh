#!/usr/bin/env bash
# Fresh public clone check of txapi at a pinned commit (offline: no RPC, no docker):
#   PY=/path/to/python-with-pytest bash txapi/fresh_clone.sh <sha> <run-number>
# Clones the public repo anonymously, checks out <sha>, verifies the committed run files with
# sha256sum -c, runs the tests, re-runs the reconciliation, the --negative check and the report on the
# committed data and compares reconcile.json and REPORT.md byte for byte (sha256 of both copies printed).
set -uo pipefail
SHA=${1:?commit sha}
N=${2:?run number}
REPO=${REPO:-https://github.com/darkmatter-sudo/pft-ledger-stats.git}
: "${PY:?PY=python3 that has pytest (the clone itself needs only the stdlib)}"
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
work=$(mktemp -d)
echo "# txapi fresh clone | $(date -u +%FT%TZ) | $(sed -n 's/^PRETTY_NAME="\(.*\)"$/\1/p' /etc/os-release) | $("$PY" --version)"
x env GIT_TERMINAL_PROMPT=0 git clone -q "$REPO" "$work/repo" || exit 1
cd "$work/repo" || exit 1
x git -c advice.detachedHead=false checkout -q "$SHA"
x git rev-parse HEAD
R=txapi/data/live-$N
# shellcheck disable=SC2016 # $1 is expanded by the inner sh
x sh -c 'cd "$1" && sha256sum -c SHA256SUMS' _ "$R"
x "$PY" -m pytest --version
x "$PY" -m pytest -q -p no:cacheprovider tests/test_txapi.py
x "$PY" txapi/reconcile_txapi.py "$R" --json "$work/reconcile.json"
x "$PY" txapi/reconcile_txapi.py "$R" --negative
x "$PY" txapi/report_txapi.py "$R" --out "$work/REPORT.md" --name "live-$N"
x sha256sum "$R/reconcile.json" "$work/reconcile.json"
x cmp "$R/reconcile.json" "$work/reconcile.json"
x sha256sum txapi/REPORT.md "$work/REPORT.md"
x cmp txapi/REPORT.md "$work/REPORT.md"
rm -rf "$work"
echo "fails=$fails"
[ "$fails" -eq 0 ]
