#!/usr/bin/env bash
# Fresh public clone check of dirgraph at a pinned commit (offline: no RPC, no docker):
#   PY=/path/to/python-with-pytest bash dirgraph/fresh_clone.sh <sha> <run-number>
# Clones the public repo anonymously, checks out <sha>, verifies the committed snapshot and run files
# with sha256sum -c, runs the tests, re-runs the audit and every negative control on the committed
# snapshot and compares summary.json, violations.csv and controls.json byte for byte.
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
	"$@"
	local rc=$?
	echo "(exit $rc)"
	[ "$rc" -eq 0 ] || fails=$((fails + 1))
	return "$rc"
}
work=$(mktemp -d)
echo "# dirgraph fresh clone | $(date -u +%FT%TZ) | $(sed -n 's/^PRETTY_NAME="\(.*\)"$/\1/p' /etc/os-release) | $("$PY" --version)"
x env GIT_TERMINAL_PROMPT=0 git clone -q "$REPO" "$work/repo" || exit 1
cd "$work/repo" || exit 1
x git -c advice.detachedHead=false checkout -q "$SHA"
x git rev-parse HEAD
R=dirgraph/data/live-$N
# shellcheck disable=SC2016 # $1 is expanded by the inner sh
x sh -c 'cd "$1" && sha256sum -c SHA256SUMS' _ "$R/snapshot"
# shellcheck disable=SC2016
x sh -c 'cd "$1" && sha256sum -c SHA256SUMS' _ "$R"
# shellcheck disable=SC2016
x sh -c 'cd "$1" && sha256sum -c SHA256SUMS' _ tests/fixtures/dirgraph/8733429
x "$PY" -m pytest --version
x "$PY" -m pytest -q -p no:cacheprovider tests/test_dirgraph.py
x "$PY" dirgraph/audit_dirgraph.py "$R/snapshot" --out "$work/re"
x cmp "$R/summary.json" "$work/re/summary.json"
x cmp "$R/violations.csv" "$work/re/violations.csv"
x "$PY" dirgraph/controls_dirgraph.py "$R/snapshot" --json "$work/re/controls.json"
x cmp "$R/controls.json" "$work/re/controls.json"
rm -rf "$work"
echo "fails=$fails"
[ "$fails" -eq 0 ]
