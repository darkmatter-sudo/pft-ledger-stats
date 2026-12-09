#!/usr/bin/env bash
# Offline checks for exitattr (no network, no node): input checksums, lint, tests + controls, and a
# byte-identical rebuild of results.json, REPORT.md and the charts from the committed inputs.
#   PY=python3-with-pytest bash exitattr/checks.sh
set -uo pipefail
cd "$(dirname "$0")" || exit 1
PY=${PY:-python3}
fails=0
x() {
	echo "\$ $*"
	"$@"
	local rc=$?
	echo "(exit $rc)"
	[ "$rc" -eq 0 ] || fails=$((fails + 1))
}
x sh -c 'cd data/raw && sha256sum -c ../SHA256SUMS'
x sha256sum -c SHA256SUMS.outputs
x ruff check .
x ruff format --check .
x shellcheck run_exitattr.sh checks.sh fresh_clone.sh
x "$PY" -m pytest -q -p no:cacheprovider tests
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
x "$PY" report_exitattr.py --data data --out "$out" --results "$out/results.json"
for f in REPORT.md charts/timeline.svg charts/features.svg data/results.json; do
	x diff -u "$f" "$out/${f#data/}" # empty output = byte-identical rebuild
done
echo "CHECKS: $([ "$fails" -eq 0 ] && echo PASS || echo "FAIL ($fails)")"
[ "$fails" -eq 0 ]
