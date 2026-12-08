#!/usr/bin/env bash
# Fresh public clone + ONE negative control in detail (offline, no RPC, no docker):
#   bash txsig/control_one.sh <pinned-sha> [helper-sha]
# Clones the public repo anonymously, checks out <pinned-sha>, prints sha256 of the verifier
# files and fixture, runs the pinned controls.py exactly as in the fresh-clone log and greps
# its signer_weight_lowered line, then runs txsig/control_one.py (taken from [helper-sha],
# default origin/main) against the PINNED txsig/ code and fixture.
set -uo pipefail
SHA=${1:?pinned commit sha}
HELPER=${2:-origin/main}
REPO=${REPO:-https://github.com/darkmatter-sudo/pft-ledger-stats.git}
PY=${PY:-python3}
fails=0
x() {
	echo "\$ $*"
	"$@"
	local rc=$?
	echo "(exit $rc)"
	[ "$rc" -eq 0 ] || fails=$((fails + 1))
	return "$rc"
}
work=$(mktemp -d -p "${TMPDIR:-$HOME/.cache}")
echo "# txsig control_one | $(date -u +%FT%TZ) | $(sed -n 's/^PRETTY_NAME="\(.*\)"$/\1/p' /etc/os-release) | $("$PY" --version)"
cd "$work" || exit 1 # relative paths below: no local paths in the published log
x env GIT_TERMINAL_PROMPT=0 git clone -q "$REPO" repo || exit 1
cd repo || exit 1
x git -c advice.detachedHead=false checkout -q "$SHA"
x git rev-parse HEAD
x git show -s --format='helper commit %H' "$HELPER"
x sh -c "git show '$HELPER:txsig/control_one.py' > ../control_one.py"
x sha256sum txsig/controls.py txsig/lib_txsig.py txsig/verify_txsig.py \
	tests/fixtures/txsig/standalone.jsonl.gz ../control_one.py
out=$("$PY" -I txsig/controls.py --standalone tests/fixtures/txsig/standalone.jsonl.gz \
	--unsubmitted tests/fixtures/txsig/unsubmitted.jsonl --window txsig/data/window-1/record.jsonl.gz)
rc=$?
echo "\$ out=\$($PY -I txsig/controls.py --standalone tests/fixtures/txsig/standalone.jsonl.gz --unsubmitted tests/fixtures/txsig/unsubmitted.jsonl --window txsig/data/window-1/record.jsonl.gz); rc=\$?"
echo "\$ grep -E 'signer_weight_lowered|^CONTROLS' <<<\"\$out\""
grep -E 'signer_weight_lowered|^CONTROLS' <<<"$out"
echo "(controls.py exit $rc)"
[ "$rc" -eq 0 ] || fails=$((fails + 1))
x "$PY" -I ../control_one.py --txsig-dir txsig --standalone tests/fixtures/txsig/standalone.jsonl.gz \
	--name signer_weight_lowered
cd / && rm -rf "$work"
echo "fails=$fails"
[ "$fails" -eq 0 ]
