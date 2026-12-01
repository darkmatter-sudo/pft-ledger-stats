#!/usr/bin/env bash
# runguard recorded checks. Prints every command and its output (home directory and user name redacted).
#   tests        in this work tree: pytest (runguard + roundtime), ruff check (repo root and folder cwd),
#                ruff format --check, shellcheck, the old-runner control (main 1311bc7 line 83 must be
#                flagged, exit 1) and the repo-wide static scan (must exit 0)
#   fresh PIN    the same in a fresh anonymous public clone checked out at PIN, after printing HEAD and
#                the sha256 of the key files
# `git status --short` prints nothing for a clean work tree.
# Usage: bash runguard/checks.sh tests | fresh PIN
set -uo pipefail
stage=${1:-}
export TZ=UTC
PY=${PY:-python3}
REPO_URL=${REPO_URL:-https://github.com/darkmatter-sudo/pft-ledger-stats.git}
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
expect1() { # command that must exit 1 (findings)
	x "$@"
	local rc=$?
	[ "$rc" = 1 ] && echo "(expected exit 1: findings reported)" || FAILS=$((FAILS + 1))
}
KEY=(runguard/check_runguard.py runguard/smoke.sh runguard/checks.sh roundtime/run_window.sh roundtime/run_host.sh
	tests/test_runguard.py tests/fixtures/runguard/run_window_main_1311bc7.sh.txt)
checks() {
	local bt
	bt=$(mktemp -d -p "$HOME/.cache" rg-pyt.XXXXXX)
	must env TMPDIR="$HOME/.cache" "$PY" -m pytest -q -p no:cacheprovider --basetemp "$bt/t" tests/test_runguard.py tests/test_roundtime.py
	rm -rf "$bt"
	must "$PY" -m ruff check runguard roundtime tests/test_runguard.py tests/test_roundtime.py
	must env -C runguard "$PY" -m ruff check .
	must "$PY" -m ruff format --check runguard tests/test_runguard.py
	must shellcheck runguard/smoke.sh runguard/checks.sh roundtime/run-collector.sh roundtime/run_host.sh roundtime/run_window.sh
	echo "== control: roundtime/run_window.sh at main 1311bc7 (line 83 starts a root unit running code under \$HOME)"
	must sed -n 83p tests/fixtures/runguard/run_window_main_1311bc7.sh.txt
	expect1 "$PY" -I runguard/check_runguard.py static tests/fixtures/runguard/run_window_main_1311bc7.sh.txt
	echo "== fixed tree: repo-wide static scan"
	must "$PY" -I runguard/check_runguard.py static .
	must "$PY" -I runguard/check_runguard.py static roundtime/run_window.sh
}
echo "# runguard checks $stage | $(date -u +%FT%TZ) | $(lsb_release -ds) | $($PY --version) | $($PY -m ruff --version) | $(shellcheck --version | sed -n 2p)" | red
case "$stage" in
tests)
	must git rev-parse HEAD
	must git status --short
	must sha256sum "${KEY[@]}"
	checks
	;;
fresh)
	PIN=${2:?usage: checks.sh fresh PIN}
	T=$(mktemp -d -p "$HOME/.cache" rg-fresh.XXXXXX)
	chmod 755 "$T"
	cd "$T" || exit 2
	must env -u GH_TOKEN -u GITHUB_TOKEN git -c credential.helper= clone -q "$REPO_URL" c
	cd c || exit 2
	must git checkout -q "$PIN"
	must git rev-parse HEAD
	must git status --short
	must sha256sum "${KEY[@]}"
	checks
	cd / && rm -rf "$T"
	;;
*)
	echo "usage: checks.sh tests | fresh PIN"
	exit 2
	;;
esac
echo "$(date -u +%FT%TZ) checks $stage: $FAILS check(s) failed -> $([ "$FAILS" = 0 ] && echo PASS || echo FAIL)"
[ "$FAILS" = 0 ]
