#!/usr/bin/env bash
# Fresh public clone check of txsig at a pinned commit (no RPC, no docker):
#   PY=/path/to/python-with-pytest bash txsig/fresh_clone.sh <sha> <window-run-number>
# Clones the public repo anonymously, checks out <sha>, verifies the committed window files with
# sha256sum -c, runs the offline tests, re-verifies the committed 500-ledger record offline and
# compares the result byte for byte with the committed CSVs, and re-runs every negative control.
set -uo pipefail
SHA=${1:?commit sha}
N=${2:?window run number}
REPO=${REPO:-https://github.com/darkmatter-sudo/pft-ledger-stats.git}
: "${PY:?PY=python3 that has pytest (the clone itself needs only the stdlib)}"
fails=0
x() {
	local cmd="$*"
	echo "\$ ${cmd//"$PY"/<py>}" # no local paths in the published log
	"$@"
	local rc=$?
	echo "(exit $rc)"
	[ "$rc" -eq 0 ] || fails=$((fails + 1))
	return "$rc"
}
work=$(mktemp -d)
echo "# txsig fresh clone | $(date -u +%FT%TZ) | $(sed -n 's/^PRETTY_NAME="\(.*\)"$/\1/p' /etc/os-release) | $("$PY" --version)"
x env GIT_TERMINAL_PROMPT=0 git clone -q "$REPO" "$work/repo" || exit 1
cd "$work/repo" || exit 1
x git -c advice.detachedHead=false checkout -q "$SHA"
x git rev-parse HEAD
W=txsig/data/window-$N
# shellcheck disable=SC2016 # $1 is expanded by the inner sh
x sh -c 'cd "$1" && sha256sum -c SHA256SUMS' _ "$W"
x "$PY" -m pytest --version
x "$PY" -m pytest -q -p no:cacheprovider tests/test_txsig.py
x "$PY" txsig/verify_txsig.py --offline "$W/record.jsonl.gz" --out "$work/re"
x cmp "$W/txsig.csv" "$work/re/txsig.csv"
x cmp "$W/ledgers.csv" "$work/re/ledgers.csv"
x "$PY" txsig/controls.py --standalone tests/fixtures/txsig/standalone.jsonl.gz \
	--unsubmitted tests/fixtures/txsig/unsubmitted.jsonl --window "$W/record.jsonl.gz"
rm -rf "$work"
echo "fails=$fails"
[ "$fails" -eq 0 ]
