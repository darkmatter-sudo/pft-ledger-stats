#!/usr/bin/env bash
# txsig pipeline stages (run from the repo root; prints every command it runs).
#   fixtures    rebuild tests/fixtures/txsig on a throwaway standalone postfiatd (needs docker)
#   window  N   500 consecutive validated ledgers from the own node (read-only RPC): record,
#               verify, offline re-verify (must be byte-identical), negative controls, SHA256SUMS
#   report  N   txsig/REPORT.md from txsig/data/window-N
#   checks      pytest + ruff + shellcheck
# The live node is only read (ledger, ledger_entry, server_info); it is never restarted or changed.
set -uo pipefail
PY=${PY:-.venv/bin/python}
LOCAL=${LOCAL:-http://127.0.0.1:5005}
PUBLIC=${PUBLIC:-https://rpc.testnet.postfiat.org}
WINDOW=${WINDOW:-500}
FIX=tests/fixtures/txsig
D=txsig/data
fails=0

x() {
	echo "\$ $*"
	"$@"
	local rc=$?
	echo "(exit $rc)"
	[ "$rc" -eq 0 ] || fails=$((fails + 1))
	return "$rc"
}

stage=${1:-}
n=${2:-}
echo "# txsig $stage $n | $(date -u +%FT%TZ) | $(sed -n 's/^PRETTY_NAME="\(.*\)"$/\1/p' /etc/os-release) | git $(git rev-parse HEAD)"
case "$stage" in
fixtures)
	url=http://127.0.0.1:${PORT:-15005}
	x sudo txsig/standalone/standalone.sh up
	x "$PY" -u txsig/standalone/make_fixtures.py --url "$url" --out "$FIX"
	range=$("$PY" -c 'import json,sys; m=json.load(open(sys.argv[1])); print("%d-%d" % (m["first_ledger"], m["last_ledger"]))' "$FIX/manifest.json")
	x "$PY" -u txsig/verify_txsig.py --source "$url" --range "$range" \
		--record "$FIX/standalone.jsonl.gz" --out "$(mktemp -d)"
	x sudo txsig/standalone/standalone.sh down
	;;
window)
	: "${n:?run number}"
	out=$D/window-$n
	mkdir -p "$out"
	info=$(curl -s -m 20 -d '{"method":"server_info","params":[{}]}' "$LOCAL")
	span=$(echo "$info" | "$PY" -c 'import json,sys; print(json.load(sys.stdin)["result"]["info"]["complete_ledgers"])')
	val=$(echo "$info" | "$PY" -c 'import json,sys; print(json.load(sys.stdin)["result"]["info"]["validated_ledger"]["seq"])')
	hi=$((val - 2))
	lo=$((hi - WINDOW + 1))
	echo "own node complete_ledgers=$span validated=$val -> window $lo-$hi ($WINDOW ledgers; parent state read at $((lo - 1))-$((hi - 1)))"
	if [ $((lo - 1)) -lt "${span%%-*}" ] || [[ "$span" == *,* ]]; then
		echo "FAIL window start $((lo - 1)) not inside one complete_ledgers span $span"
		exit 1
	fi
	x "$PY" -u txsig/verify_txsig.py --source "$LOCAL" --fallback "$PUBLIC" --range "$lo-$hi" \
		--record "$out/record.jsonl.gz" --out "$out" || {
		echo "fails=$fails"
		exit 1
	}
	x "$PY" -u txsig/verify_txsig.py --offline "$out/record.jsonl.gz" --out "$out/offline"
	for f in txsig.csv ledgers.csv; do
		x cmp "$out/$f" "$out/offline/$f"
	done
	rm -r "$out/offline"
	x "$PY" -u txsig/controls.py --standalone "$FIX/standalone.jsonl.gz" \
		--unsubmitted "$FIX/unsubmitted.jsonl" --window "$out/record.jsonl.gz" | tee "$out/controls.txt"
	[ "${PIPESTATUS[0]}" -eq 0 ] || fails=$((fails + 1))
	# shellcheck disable=SC2016 # $1 is expanded by the inner sh
	x sh -c 'cd "$1" && sha256sum record.jsonl.gz txsig.csv ledgers.csv summary.json controls.txt >SHA256SUMS && cat SHA256SUMS' _ "$out"
	;;
report)
	: "${n:?run number}"
	x "$PY" txsig/report_txsig.py --run "$D/window-$n" --out txsig/REPORT.md
	;;
checks)
	x "$PY" -m pytest -q tests/test_txsig.py
	x ruff check txsig tests/test_txsig.py
	x ruff format --check txsig tests/test_txsig.py
	x shellcheck txsig/run_txsig.sh txsig/fresh_clone.sh txsig/standalone/standalone.sh
	;;
*)
	echo "usage: $0 fixtures|window N|report N|checks" >&2
	exit 3
	;;
esac
echo "fails=$fails"
[ "$fails" -eq 0 ]
