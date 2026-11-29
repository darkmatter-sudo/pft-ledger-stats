#!/usr/bin/env bash
# Read-only skiplist stages (run from the repo root; prints every command it runs).
#   live    N   recent + long against your own node and the public RPC -> skiplist/data/run-N/
#               (resumable: re-running continues from record.jsonl), then packs record.jsonl.gz
#   tests       pytest + ruff + shellcheck + mutants
#   tamper  N   negative controls, offline from run-N's record (each must exit 1)
#   replay  N   offline re-run of run-N from record.jsonl.gz into a scratch dir + REPORT.md diff
#   report  N   skiplist/REPORT.md from run-N
set -uo pipefail
PY=${PY:-.venv/bin/python}
LOCAL=${LOCAL:-http://127.0.0.1:5005}
PUBLIC=${PUBLIC:-https://rpc.testnet.postfiat.org}
D=skiplist/data
T=skiplist/pft_skiplist.py

x() {
	echo "\$ $*"
	"$@"
	local rc=$?
	echo "(exit $rc)"
	return "$rc"
}

stage=${1:-}
n=${2:-}
echo "# skiplist $stage $n | $(date -u +%FT%TZ) | $(sed -n 's/^PRETTY_NAME="\(.*\)"$/\1/p' /etc/os-release) | git $(git rev-parse HEAD)"
case "$stage" in
live)
	x "$PY" -u "$T" recent --data "$D/run-$n" --local "$LOCAL" --public "$PUBLIC"
	x "$PY" -u "$T" long --data "$D/run-$n" --local "$LOCAL" --public "$PUBLIC"
	# deterministic pack: gzip without name/mtime
	x gzip -9 -n -k -f "$D/run-$n/record.jsonl"
	x sha256sum "$D/run-$n/record.jsonl.gz" "$D/run-$n/recent.json" "$D/run-$n/long.json"
	;;
tests)
	x "$PY" -m pytest -q -p no:cacheprovider tests/test_skiplist.py
	x "$PY" -m ruff check skiplist/ tests/test_skiplist.py
	x "$PY" -m ruff format --check skiplist/ tests/test_skiplist.py
	x shellcheck skiplist/run_skiplist.sh
	x "$PY" -u skiplist/mutants_skiplist.py
	;;
tamper)
	rec="$D/run-$n/record.jsonl.gz"
	at=$("$PY" -c 'import json,sys; print(json.load(open(sys.argv[1]))["meta"]["at"])' "$D/run-$n/recent.json")
	page=$(((at - 1) >> 16))
	s=skiplist/.scratch/tamper-$n
	echo "controls on T=$at (recent list at T, current long page $page, old page 5); each must exit 1"
	for spec in "hash:public:recent:$at" "seq:local:recent:$at" "index:local:recent:$at" \
		"header:local:$((at - 1))" "disagree:public:page:5" "hash:public:page:$page"; do
		mode=recent
		case "$spec" in *page*) mode=long ;; esac
		o="$s/${spec//:/_}.out"
		mkdir -p "$s"
		x "$PY" -u "$T" "$mode" --data "$s/${spec//:/_}" --offline "$rec" --tamper "$spec" >"$o"
		echo "(exit $?) control $spec"
		grep -E '^(\$|TAMPER)' "$o"
		grep '^FINDING' "$o" | head -n 3
		echo "findings: $(grep -c '^FINDING' "$o") (first 3 shown)"
		grep -E '^(COUNTS|RESULT|\(exit)' "$o"
	done
	;;
replay)
	s=skiplist/.scratch/replay-$n
	rm -rf "$s"
	x "$PY" -u "$T" recent --data "$s" --offline "$D/run-$n/record.jsonl.gz"
	x "$PY" -u "$T" long --data "$s" --offline "$D/run-$n/record.jsonl.gz"
	x "$PY" "$T" report --data "$s" --out "$s/REPORT.md"
	x cmp "$s/recent.json" "$D/run-$n/recent.json"
	x cmp "$s/long.json" "$D/run-$n/long.json"
	x cmp "$s/REPORT.md" skiplist/REPORT.md
	x sha256sum "$s/REPORT.md" skiplist/REPORT.md
	;;
report)
	x "$PY" "$T" report --data "$D/run-$n" --out skiplist/REPORT.md
	;;
*)
	echo "usage: $0 live|tests|tamper|replay|report [N]" >&2
	exit 2
	;;
esac
