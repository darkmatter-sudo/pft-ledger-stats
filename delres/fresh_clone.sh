#!/usr/bin/env bash
# Fresh public clone check of delres at a pinned commit (offline: no RPC, no docker):
#   PY=/path/to/python-with-pytest bash delres/fresh_clone.sh <sha> <run-number>
# Clones the public repo anonymously, checks out <sha>, verifies the committed snapshot and run files
# with sha256sum -c, runs the tests and the mutation check, re-runs census, controls and the report on
# the committed snapshot and compares census.csv, summary.json, controls.json and REPORT.md byte for
# byte (sha256 of both copies printed).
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
echo "# delres fresh clone | $(date -u +%FT%TZ) | $(sed -n 's/^PRETTY_NAME="\(.*\)"$/\1/p' /etc/os-release) | $("$PY" --version)"
x env GIT_TERMINAL_PROMPT=0 git clone -q "$REPO" "$work/repo" || exit 1
cd "$work/repo" || exit 1
x git -c advice.detachedHead=false checkout -q "$SHA"
x git rev-parse HEAD
R=delres/data/live-$N
# shellcheck disable=SC2016 # $1 is expanded by the inner sh
x sh -c 'cd "$1" && sha256sum -c SHA256SUMS' _ "$R/snapshot"
# shellcheck disable=SC2016
x sh -c 'cd "$1" && sha256sum -c SHA256SUMS' _ "$R"
x "$PY" -m pytest --version
x "$PY" -m pytest -q -p no:cacheprovider tests/test_delres.py
x "$PY" delres/census_delres.py "$R/snapshot" --out "$work/re"
x "$PY" delres/controls_delres.py "$R/snapshot" --json "$work/re/controls.json"
cp "$R/crosscheck.json" "$R/rules.json" "$work/re/"
x "$PY" delres/report_delres.py "$work/re" --out "$work/re/REPORT.md" --name "live-$N"
for f in census.csv summary.json controls.json; do
	x sha256sum "$R/$f" "$work/re/$f"
	x cmp "$R/$f" "$work/re/$f"
done
x sha256sum delres/REPORT.md "$work/re/REPORT.md"
x cmp delres/REPORT.md "$work/re/REPORT.md"
x "$PY" delres/mutants_delres.py
rm -rf "$work"
echo "fails=$fails"
[ "$fails" -eq 0 ]
