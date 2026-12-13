#!/usr/bin/env bash
# Recorded live run of delres (read-only): snapshot -> pack -> source rules -> tests -> census ->
# controls -> public-RPC cross-check -> mutants -> REPORT.md. One log per step in delres/logs/.
#   PY=/path/to/python-with-pytest-and-ruff bash delres/run_delres.sh <run-number>
# Talks to the own node only through `docker exec postfiatd curl` on its loopback admin port (read-only
# methods, 1 req/s), to the public RPC with ledger/ledger_entry/account_info/account_objects (0.5 req/s)
# and to raw.githubusercontent.com for the pinned postfiatd source. Signs nothing, changes no node.
set -uo pipefail
N=${1:?run number}
: "${PY:?PY=python3 that has pytest and ruff (the tools need only the stdlib)}"
cd "$(dirname "$0")/.." || exit 1
D=delres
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
	echo "# delres run $N step $1 | $(date -u +%FT%TZ) | commit $(git rev-parse HEAD) | $("$PY" --version)" >>"$step"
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
x "$PY" dirgraph/pack_dirgraph.py "$OUT/raw" "$OUT/snapshot"
# shellcheck disable=SC2016 # $1 is expanded by the inner sh
x sh -c 'cd "$1" && sha256sum -c SHA256SUMS' _ "$OUT/snapshot"
x cat "$OUT/snapshot/pages.json"
begin 02-rules
x "$PY" $D/rules_delres.py --json "$OUT/rules.json"
begin 03-tests
x "$PY" -m pytest -q -p no:cacheprovider tests/test_delres.py
x "$PY" -m ruff check --config $D/ruff.toml $D tests/test_delres.py
x "$PY" -m ruff format --check --config $D/ruff.toml $D tests/test_delres.py
begin 04-census
x "$PY" $D/census_delres.py "$OUT/snapshot" --out "$OUT"
begin 05-controls
x "$PY" $D/controls_delres.py "$OUT/snapshot" --json "$OUT/controls.json"
begin 06-crosscheck
x "$PY" $D/crosscheck_delres.py "$OUT/snapshot" --census "$OUT/census.csv" --n 50 --json "$OUT/crosscheck.json"
begin 07-mutants
x "$PY" $D/mutants_delres.py
begin 08-report
x "$PY" $D/report_delres.py "$OUT" --out $D/REPORT.md
x sh -c 'sudo pft-integrity verify | tail -1'
x sudo postfiat-health
# shellcheck disable=SC2016
x sh -c 'cd "$1" && sha256sum census.csv summary.json controls.json crosscheck.json rules.json > SHA256SUMS && cat SHA256SUMS' _ "$OUT"
x sha256sum $D/REPORT.md
echo "fails=$fails" | tee -a "$step"
[ "$fails" -eq 0 ]
