#!/usr/bin/env bash
# memattr recorded checks (run from the repo root, as the agent user). Prints every command and its
# output, home directory and user name redacted.
#   tests            pytest (real fixtures), ruff check + ruff format --check on the named .py files,
#                    the shell linter, mutants
#   report N         export the live window's object counts from the loopback Prometheus (window start ..
#                    last sample) into memattr/data/live/run-N/prom, write memattr/REPORT.md and
#                    memattr/results.json, then replay offline in an empty network namespace
#                    (unshare -rn) and require byte-identical output (cmp)
#   fresh SHA N      anonymous clone of the public repo, checkout SHA, then OFFLINE (unshare -rn): pytest and
#                    the report from the clone's committed inputs; REPORT.md and results.json must equal the
#                    committed files byte for byte
set -uo pipefail
stage=${1:-}
export TZ=UTC
PY=${PY:-/usr/bin/python3}
VPY=${VPY:-$PWD/.venv/bin/python}
REPO_URL=${REPO_URL:-https://github.com/darkmatter-sudo/pft-ledger-stats.git}
PYFILES="memattr/export_history.py memattr/analyze_memattr.py memattr/mutants_memattr.py tests/test_memattr.py"
red() { sed -u -E "s#$HOME#~#g; s#\b$(id -un)\b#<user>#g"; }
x() {
	printf '$' | red
	printf ' %q' "$@" | red
	echo
	("$@") 2>&1 | red
	local rc=${PIPESTATUS[0]}
	echo "(exit $rc)"
	return "$rc"
}
FAILS=0
must() { x "$@" || FAILS=$((FAILS + 1)); }
analyze() { # $1 = output dir prefix for REPORT.md/results.json, $2 = live run dir
	"$PY" -I -u memattr/analyze_memattr.py --history memattr/data/history --live "$2" --report "$1/REPORT.md" --json "$1/results.json"
}
echo "# memattr $stage | $(date -u +%FT%TZ) | $(lsb_release -ds) | $($PY --version) | git $(git rev-parse HEAD)" | red
case "$stage" in
tests)
	export TMPDIR=${TEST_TMPDIR:-$HOME/.cache}
	# shellcheck disable=SC2086 # PYFILES is a list of file names
	{
		must "$VPY" -m pytest -q -p no:cacheprovider tests/test_memattr.py
		must "$VPY" -m ruff check $PYFILES
		must "$VPY" -m ruff format --check $PYFILES
		must shellcheck memattr/sample_live.sh memattr/run_window.sh memattr/checks.sh
		must "$VPY" -u memattr/mutants_memattr.py
	}
	;;
report)
	N=${2:?run number}
	D=memattr/data/live/run-$N
	start=$(cat "$D/window-start-epoch")
	last=$(grep -h '^=== sample' "$D/validator.samples.txt" "$D/sentry.samples.txt" | sed -E 's/.* ts=([0-9]+) .*/\1/' | sort -n | tail -n 1)
	s=$((start / 300 * 300 - 300))
	e=$(((last / 300 + 1) * 300))
	echo "live window run-$N: start $start, last sample $last -> Prometheus export $s..$e"
	must "$PY" -I memattr/export_history.py --out "$D/prom" --start "$s" --end "$e"
	must bash -c "cd $D/prom && sha256sum -c SHA256SUMS"
	must analyze memattr "$D"
	S=$(mktemp -d -p "$HOME/.cache")
	must unshare -rn bash -c "ip -o link | wc -l; $(declare -f analyze); PY=$PY; analyze $S $D"
	must cmp memattr/REPORT.md "$S/REPORT.md"
	must cmp memattr/results.json "$S/results.json"
	must sha256sum memattr/REPORT.md "$S/REPORT.md" memattr/results.json "$S/results.json"
	rm -rf "$S"
	;;
fresh)
	SHA=${2:?commit}
	N=${3:?run number}
	S=$(mktemp -d -p "$HOME/.cache")
	must git -c credential.helper= clone -q "$REPO_URL" "$S/repo"
	must git -C "$S/repo" -c advice.detachedHead=false checkout -q "$SHA"
	must git -C "$S/repo" log -1 --format='%H %cI %s'
	must git -C "$S/repo" status --short
	must bash -c "cd $S/repo/memattr/data/history && sha256sum -c SHA256SUMS && cd ../live/run-$N/prom && sha256sum -c SHA256SUMS"
	must unshare -rn bash -c "ip -o link | wc -l; cd $S/repo && TMPDIR=$S $VPY -m pytest -q -p no:cacheprovider tests/test_memattr.py"
	must unshare -rn bash -c "cd $S/repo && mkdir -p $S/out && $(declare -f analyze); PY=$PY; analyze $S/out memattr/data/live/run-$N"
	must cmp "$S/repo/memattr/REPORT.md" "$S/out/REPORT.md"
	must cmp "$S/repo/memattr/results.json" "$S/out/results.json"
	must sha256sum "$S/repo/memattr/REPORT.md" "$S/out/REPORT.md" "$S/repo/memattr/results.json" "$S/out/results.json"
	rm -rf "$S"
	;;
*)
	echo "usage: checks.sh tests | report N | fresh SHA N"
	exit 2
	;;
esac
echo "$(date -u +%FT%TZ) $stage: $FAILS check(s) failed -> $([ "$FAILS" = 0 ] && echo PASS || echo FAIL)"
[ "$FAILS" = 0 ]
