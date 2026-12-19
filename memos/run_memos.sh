#!/usr/bin/env bash
# Recorded post-collection run of memos (after run_collect.sh finished the window):
#   PY=/path/to/python-with-pytest bash memos/run_memos.sh | tee LOG
# seeded cross-check against the second endpoint (WebSocket API, `server_info` + 100 `tx` calls)
# -> analysis -> offline rebuild inside `unshare -rn` (no network: link list + failing probe logged first)
# compared byte for byte with the report -> pytest -> ruff -> shellcheck -> SHA256SUMS. Ends RESULT fails=N.
# Every graded step runs as one command and is graded on its own exit code (and a sentinel where noted).
set -uo pipefail
: "${PY:?PY=python3 that has pytest (the tools need only the stdlib)}"
cd "$(dirname "$0")/.." || exit 1
D=memos
fails=0
x() {
	local cmd="$*"
	echo "\$ ${cmd//"$PY"/<py>}"
	XOUT=$("$@" 2>&1)
	local rc=$?
	printf '%s\n' "$XOUT"
	echo "(exit $rc)"
	[ "$rc" -eq 0 ] || fails=$((fails + 1))
	return "$rc"
}
need() { # need <sentinel>: the previous x output must contain the sentinel line
	if grep -qx -- "$1" <<<"$XOUT"; then echo "CHECK sentinel '$1' ok"; else
		echo "CHECK sentinel '$1' FAIL"
		fails=$((fails + 1))
	fi
}
echo "# memos recorded run | $(date -u +%FT%TZ) | $(sed -n 's/^PRETTY_NAME="\(.*\)"$/\1/p' /etc/os-release) | $("$PY" --version)"
x git rev-parse HEAD
x git status --porcelain -- "$D" tests/test_memos.py
x "$PY" -I "$D/crosscheck_memos.py" --data "$D/data" --n "${XN:-50}"
x "$PY" -I "$D/analyze_memos.py" --data "$D/data" --out "$D/report" --xcheck "$D/data/crosscheck.jsonl" --xn "${XN:-50}"
need "ANALYZE_RESULT fails=0"
off=$D/offline.tmp # relative: no local path in the log; *.tmp is gitignored
rm -rf "$off" && mkdir -p "$off"
# shellcheck disable=SC2016 # $1..$3 are expanded by the inner sh
x unshare -rn sh -c 'ip -o link | cut -d: -f2 | tr -d " " | tr "\n" " "; echo "<- links in this namespace"
curl -s -m 5 -o /dev/null https://rpc.testnet.postfiat.org/; echo "network probe rc=$?"
"$1" -I "$2/analyze_memos.py" --data "$2/data" --out "$3" --xcheck "$2/data/crosscheck.jsonl" --xn "$4" >/dev/null && echo offline-rebuild-ok' \
	_ "$PY" "$D" "$off" "${XN:-50}"
need "offline-rebuild-ok"
need "lo <- links in this namespace"
grep -q '^network probe rc=0$' <<<"$XOUT" && {
	echo "CHECK network probe failed inside sandbox FAIL"
	fails=$((fails + 1))
} || echo "CHECK network probe failed inside sandbox ok"
x diff -r "$D/report" "$off"
x "$PY" -m pytest -q -p no:cacheprovider tests/test_memos.py
x ruff check "$D" tests/test_memos.py
x shellcheck "$D/run_collect.sh" "$D/run_memos.sh" "$D/fresh_clone.sh"
rm -rf "$off"
# shellcheck disable=SC2016 # $1 is expanded by the inner sh
x sh -c 'cd "$1" && sha256sum data/window.json data/ledgers.jsonl data/tx.jsonl data/crosscheck.jsonl data/retries.jsonl \
	report/REPORT.md report/summary.json report/by_type.csv report/labels.csv report/bytes.csv report/senders.csv \
	report/series.csv >SHA256SUMS && cat SHA256SUMS' _ "$D"
echo "$(date -u +%FT%TZ) RESULT fails=$fails"
[ "$fails" -eq 0 ]
