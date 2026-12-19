#!/usr/bin/env bash
# Fresh anonymous clone re-check of memos at a published commit (offline after the clone):
#   PY=/path/to/python-with-pytest bash memos/fresh_clone.sh <published-sha> | tee LOG
# Clones the public repo anonymously, checks out <published-sha>, prints and verifies memos/SHA256SUMS,
# runs tests/test_memos.py, rebuilds the report from the committed data inside `unshare -rn` and diffs it
# against the committed report (empty diff required), scans the committed data for MemoData keys, and
# prints the headline lines of REPORT.md with line numbers. Ends CLONE_RESULT fails=N.
set -uo pipefail
SHA=${1:?published commit}
REPO=${REPO:-https://github.com/darkmatter-sudo/pft-ledger-stats.git}
: "${PY:?PY=python3 that has pytest (the tools need only the stdlib)}"
fails=0
work=$(mktemp -d "${TMPDIR:-$HOME/.cache}/memos-clone.XXXXXX")
x() {
	local cmd="$*"
	cmd=${cmd//"$PY"/<py>}
	echo "\$ ${cmd//"$work"/<tmp>}" # no local paths in the published log
	XOUT=$("$@" 2>&1)
	local rc=$?
	printf '%s\n' "${XOUT//"$work"/<tmp>}"
	echo "(exit $rc)"
	[ "$rc" -eq 0 ] || fails=$((fails + 1))
	return "$rc"
}
echo "# memos fresh clone | $(date -u +%FT%TZ) | $(sed -n 's/^PRETTY_NAME="\(.*\)"$/\1/p' /etc/os-release) | $("$PY" --version)"
x env GIT_TERMINAL_PROMPT=0 git clone -q "$REPO" "$work/repo" || exit 1
cd "$work/repo" || exit 1
x git -c advice.detachedHead=false checkout -q "$SHA"
x git rev-parse HEAD
D=memos
x cat "$D/SHA256SUMS"
# shellcheck disable=SC2016 # $1 is expanded by the inner sh
x sh -c 'cd "$1" && sha256sum -c SHA256SUMS' _ "$D"
x "$PY" -m pytest -q -p no:cacheprovider tests/test_memos.py
mkdir -p "$work/re"
# shellcheck disable=SC2016 # $1..$3 are expanded by the inner sh
x unshare -rn sh -c 'ip -o link | cut -d: -f2 | tr -d " " | tr "\n" " "; echo "<- links in this namespace"
curl -s -m 5 -o /dev/null https://github.com/; echo "network probe rc=$?"
"$1" -I "$2/analyze_memos.py" --data "$2/data" --out "$3" --xcheck "$2/data/crosscheck.jsonl"' _ "$PY" "$D" "$work/re"
x diff -r "$D/report" "$work/re"
echo "\$ grep -c MemoData in committed data (expect 0 per file)"
for f in "$D"/data/*.json "$D"/data/*.jsonl; do
	n=$(grep -c 'MemoData' "$f")
	echo "$f $n"
	[ "$n" -eq 0 ] || fails=$((fails + 1))
done
x grep -n -e '^- ' -e '| ok |' -e '| FAIL |' "$D/report/REPORT.md"
cd / && rm -rf "$work"
echo "$(date -u +%FT%TZ) CLONE_RESULT fails=$fails"
[ "$fails" -eq 0 ]
