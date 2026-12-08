#!/usr/bin/env bash
# Recorded live run of dirgraph (read-only): snapshot -> pack -> tests -> audit -> controls ->
# public-RPC cross-check -> REPORT.md. One log per step in dirgraph/logs/<run>-NN-<step>.log.
#   PY=/path/to/python-with-pytest bash dirgraph/run_dirgraph.sh <run-number>
# Talks to the own node only through `docker exec postfiatd curl` (read-only allowlist, 1 req/s) and to
# the public RPC with ledger/ledger_entry only. Changes no node configuration or container.
set -uo pipefail
N=${1:?run number}
: "${PY:?PY=python3 that has pytest (the tools need only the stdlib)}"
cd "$(dirname "$0")/.." || exit 1
D=dirgraph
OUT=$D/data/live-$N
LOGS=$D/logs
pre=$(git status --porcelain) # before this run writes its own logs into the tree
mkdir -p "$LOGS"
fails=0
step=""
x() {
	local cmd="$*"
	echo "\$ ${cmd//"$PY"/<py>}" >>"$step"
	"$@" >>"$step" 2>&1
	local rc=$?
	echo "(exit $rc)" >>"$step"
	[ "$rc" -eq 0 ] || fails=$((fails + 1))
	return "$rc"
}
begin() {
	step="$LOGS/run$N-$1.log"
	: >"$step"
	echo "# dirgraph run $N step $1 | $(date -u +%FT%TZ) | commit $(git rev-parse HEAD) | $("$PY" --version)" >>"$step"
	echo "== step $1 -> $step"
}
if [ -e "$OUT" ]; then
	echo "$OUT exists: use a new run number" >&2
	exit 2
fi
begin 01-snapshot
x test -z "$pre"
x sudo postfiat-health
x sh -c 'sudo pft-integrity verify | tail -1'
x "$PY" statehash/collect_statehash.py snapshot --out "$OUT/raw" --rate 1.0
x "$PY" $D/pack_dirgraph.py "$OUT/raw" "$OUT/snapshot"
# shellcheck disable=SC2016 # $1 is expanded by the inner sh
x sh -c 'cd "$1" && sha256sum -c SHA256SUMS' _ "$OUT/snapshot"
x cat "$OUT/snapshot/pages.json"
begin 02-tests
x "$PY" -m pytest -q -p no:cacheprovider tests/test_dirgraph.py
x "$PY" -m ruff --version
begin 03-audit
x "$PY" $D/audit_dirgraph.py "$OUT/snapshot" --out "$OUT"
begin 04-controls
x "$PY" $D/controls_dirgraph.py "$OUT/snapshot" --json "$OUT/controls.json"
while read -r name _; do
	x "$PY" $D/controls_dirgraph.py "$OUT/snapshot" --only "$name"
done < <("$PY" $D/controls_dirgraph.py --list "$OUT/snapshot")
begin 05-crosscheck
x "$PY" $D/crosscheck_dirgraph.py "$OUT/snapshot" --summary "$OUT/summary.json" --n 50 --json "$OUT/crosscheck.json"
begin 06-report
x "$PY" $D/report_dirgraph.py "$OUT" --out $D/REPORT.md
x sh -c 'sudo pft-integrity verify | tail -1'
x sudo postfiat-health
# shellcheck disable=SC2016
x sh -c 'cd "$1" && sha256sum summary.json violations.csv controls.json crosscheck.json > SHA256SUMS && cat SHA256SUMS' _ "$OUT"
echo "fails=$fails" | tee -a "$step"
[ "$fails" -eq 0 ]
