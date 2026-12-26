#!/usr/bin/env bash
# Recorded offline run of supplytrend (read-only; no RPC, no node or host change):
#   inventory of every committed full-state snapshot at the base pin + the committed fresh snapshot
#   -> verification (supply to the drop, header records, binary SHAMap roots)
#   -> analysis (trend.csv, metrics.json, REPORT.md, trend.png) -> tests + ruff + shellcheck
#   -> mutants -> SHA256SUMS
#   PY=/path/to/python-with-pytest-and-matplotlib bash supplytrend/run_supplytrend.sh <base-pin> | tee LOG
# The fresh snapshot itself was captured once before this run by statehash/collect_statehash.py
# (logs/01-fresh-snapshot.log); this script only reads committed files and git blobs.
set -uo pipefail
PIN=${1:?base commit whose tracked snapshots are the input}
: "${PY:?PY=python3 that has pytest and matplotlib}"
cd "$(dirname "$0")/.." || exit 1
D=supplytrend
FRESH=$D/data/fresh-9234234
fails=0
x() {
	local shown
	shown=$(printf ' %q' "$@")
	shown=${shown//"$PY"/<py>}
	echo "\$${shown//"$HOME"/<home>}"
	"$@" 2>&1
	local rc=$?
	echo "(exit $rc)"
	[ "$rc" -eq 0 ] || fails=$((fails + 1))
	return "$rc"
}
echo "# supplytrend recorded run | $(date -u +%FT%TZ) | $(sed -n 's/^PRETTY_NAME="\(.*\)"$/\1/p' /etc/os-release) | $("$PY" --version)"
x git rev-parse HEAD
x git rev-parse "$PIN^{commit}"
x git status --short --untracked-files=no
mkdir -p "$D/data" "$D/report"
x "$PY" -B "$D/inventory_supplytrend.py" --repo . --pin "$PIN" --fresh "$FRESH" --out "$D/data/inventory.json"
x "$PY" -B "$D/verify_supplytrend.py" --repo . --inventory "$D/data/inventory.json" --out "$D/data/verify.json"
x "$PY" -B "$D/analyze_supplytrend.py" --repo . --inventory "$D/data/inventory.json" \
	--verify "$D/data/verify.json" --out "$D/report" --chart
x env TMPDIR="$HOME/.cache" "$PY" -B -m pytest -q -p no:cacheprovider tests/test_supplytrend.py
x ruff check "$D" tests/test_supplytrend.py
x ruff format --check "$D"/*.py tests/test_supplytrend.py
x shellcheck "$D/run_supplytrend.sh" "$D/fresh_clone.sh"
x env TMPDIR="$HOME/.cache" "$PY" -B "$D/mutants_supplytrend.py"
# shellcheck disable=SC2016 # $1 is expanded by the inner sh
x sh -c 'cd "$1" && git ls-files -co --exclude-standard . | grep -v -e "^SHA256SUMS$" -e "^logs/" | LC_ALL=C sort |
	xargs sha256sum >"$HOME/.cache/supplytrend.sums" && mv "$HOME/.cache/supplytrend.sums" SHA256SUMS && cat SHA256SUMS' _ "$D"
echo "$(date -u +%FT%TZ) RESULT fails=$fails"
[ "$fails" -eq 0 ]
