#!/usr/bin/env bash
# Recorded live run of txapi (read-only): preflight -> tests -> plan -> collect (follows the window, ~2 h
# for 2000 ledgers) -> reconcile + --negative -> REPORT.md + SHA256SUMS. One log per step in txapi/logs/.
#   PY=/path/to/python-with-pytest-and-ruff bash txapi/run_txapi.sh <run-number> [seed]
# Talks to the own node's public RPC methods on its loopback port (5 req/s, cap in plan.json) and to the
# public testnet RPC (1 req/s, hard cap in plan.json). Signs nothing, changes no node.
set -uo pipefail
N=${1:?run number}
SEED=${2:-txapi-live-$N}
: "${PY:?PY=python3 that has pytest and ruff (the tools need only the stdlib)}"
cd "$(dirname "$0")/.." || exit 1
D=txapi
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
	echo "# txapi run $N step $1 | $(date -u +%FT%TZ) | commit $(git rev-parse HEAD) | $("$PY" --version)" >>"$step"
	echo "== step $1 -> $step"
}
if [ -e "$OUT" ]; then
	echo "$OUT exists: use a new run number" >&2
	exit 2
fi
begin 01-preflight
x test -z "$pre"
x test -z "${PLAN_ARGS:-}" # a rehearsal (PLAN_ARGS set) counts this as a failure on purpose
x sudo postfiat-health
x sh -c 'sudo pft-integrity verify | tail -1'
begin 02-tests
x "$PY" -m pytest -q -p no:cacheprovider tests/test_txapi.py
x "$PY" -m ruff check --config $D/ruff.toml $D tests/test_txapi.py
x "$PY" -m ruff format --check --config $D/ruff.toml $D tests/test_txapi.py
x shellcheck $D/run_txapi.sh $D/fresh_clone.sh
begin 03-plan
# PLAN_ARGS (rehearsals only) overrides the plan defaults; recorded runs leave it empty
# shellcheck disable=SC2086 # word splitting of PLAN_ARGS is intended
x "$PY" -u $D/collect_txapi.py plan --out "$OUT" --seed "$SEED" ${PLAN_ARGS:-}
x "$PY" -c 'import json,sys; p=json.load(open(sys.argv[1])); print(json.dumps({k: p[k] for k in ("seed", "window", "segments", "servers", "frame", "plan_requests")}, indent=1, sort_keys=True))' "$OUT/plan.json"
begin 04-collect
x "$PY" -u $D/collect_txapi.py run "$OUT"
begin 05-reconcile
x "$PY" $D/reconcile_txapi.py "$OUT" --json "$OUT/reconcile.json"
x "$PY" $D/reconcile_txapi.py "$OUT" --negative
begin 06-report
x "$PY" $D/report_txapi.py "$OUT" --out $D/REPORT.md --name "live-$N"
x cat $D/REPORT.md
x sh -c 'sudo pft-integrity verify | tail -1'
x sudo postfiat-health
# shellcheck disable=SC2016 # $1 is expanded by the inner sh
x sh -c 'cd "$1" && sha256sum plan.json truth.jsonl pages.jsonl lookups.jsonl segments.jsonl requests.json reconcile.json > SHA256SUMS && cat SHA256SUMS && wc -l truth.jsonl pages.jsonl lookups.jsonl segments.jsonl' _ "$OUT"
x sha256sum $D/REPORT.md
echo "fails=$fails" | tee -a "$step"
[ "$fails" -eq 0 ]
