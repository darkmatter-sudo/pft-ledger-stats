#!/usr/bin/env bash
# Anonymous fresh-clone check of supplytrend at one commit:
#   clone over anonymous HTTPS -> checkout PIN -> sha256sum -c SHA256SUMS -> pytest + ruff
#   -> offline rebuild of every artifact inside `unshare -cn` (own network namespace with only lo)
#   -> cmp each rebuilt file with the committed one.
#   PY=/path/to/python-with-pytest-and-matplotlib bash supplytrend/fresh_clone.sh <pin> <base-pin> | tee LOG
set -uo pipefail
PIN=${1:?commit to verify}
BASE=${2:?base commit whose tracked snapshots are the input}
: "${PY:?PY=python3 that has pytest and matplotlib}"
URL=https://github.com/darkmatter-sudo/pft-ledger-stats.git
fails=0
T=$(mktemp -d -p "$HOME/.cache" st-fresh.XXXXXX) || exit 1
chmod 755 "$T"
red() { sed -u -e "s#$T#<clone>#g" -e "s#$PY#<py>#g" -e "s#$HOME#<home>#g"; }
x() {
	local shown
	shown=$(printf ' %q' "$@")
	echo "\$$shown" | red
	"$@" 2>&1 | red
	local rc=${PIPESTATUS[0]}
	echo "(exit $rc)"
	[ "$rc" -eq 0 ] || fails=$((fails + 1))
	return "$rc"
}
echo "# supplytrend fresh clone | $(date -u +%FT%TZ) | $(sed -n 's/^PRETTY_NAME="\(.*\)"$/\1/p' /etc/os-release) | $("$PY" --version)"
x env GIT_TERMINAL_PROMPT=0 git -c credential.helper= clone -q "$URL" "$T/repo"
cd "$T/repo" || exit 1
x git checkout -q "$PIN"
x git log -1 --format='%H %P %cI'
x git rev-parse "$BASE^{commit}"
x git merge-base --is-ancestor "$BASE" "$PIN"
x sh -c 'cd supplytrend && sha256sum -c SHA256SUMS'
x env TMPDIR="$HOME/.cache" "$PY" -B -m pytest -q -p no:cacheprovider tests/test_supplytrend.py
x ruff check supplytrend tests/test_supplytrend.py
x ruff format --check supplytrend/inventory_supplytrend.py supplytrend/verify_supplytrend.py \
	supplytrend/analyze_supplytrend.py supplytrend/lib_supplytrend.py supplytrend/mutants_supplytrend.py \
	tests/test_supplytrend.py
# offline rebuild: a new network namespace (same uid) has only the loopback link, so any network use fails
cat >"$T/offline.sh" <<'OFF'
set -u
R=$1 BASE=$2 PY=$3 OUT=$4
cd "$R" || exit 1
ip -o link | cut -d: -f2 | tr -d ' ' | sed 's/^/link /'
if curl -s -m 5 -o /dev/null https://github.com/; then echo "network: REACHABLE"; exit 9; else echo "network: unreachable (curl rc=$?)"; fi
"$PY" -B supplytrend/inventory_supplytrend.py --repo . --pin "$BASE" --fresh supplytrend/data/fresh-9234234 --out "$OUT/inventory.json" >"$OUT/inventory.out" || exit 2
"$PY" -B supplytrend/verify_supplytrend.py --repo . --inventory "$OUT/inventory.json" --out "$OUT/verify.json" >"$OUT/verify.out" || exit 3
"$PY" -B supplytrend/analyze_supplytrend.py --repo . --inventory "$OUT/inventory.json" --verify "$OUT/verify.json" --out "$OUT/report" --chart >"$OUT/analyze.out" || exit 4
tail -1 "$OUT/inventory.out"; tail -1 "$OUT/verify.out"; tail -1 "$OUT/analyze.out"
OFF
mkdir -p "$T/rebuild"
x unshare -cn bash "$T/offline.sh" "$T/repo" "$BASE" "$PY" "$T/rebuild"
for f in data/inventory.json data/verify.json report/trend.csv report/metrics.json report/REPORT.md report/trend.png; do
	x cmp "supplytrend/$f" "$T/rebuild/${f#data/}" # data/X -> rebuild/X, report/X -> rebuild/report/X
done
x sh -c "sha256sum supplytrend/data/inventory.json supplytrend/data/verify.json supplytrend/report/* $T/rebuild/inventory.json $T/rebuild/verify.json $T/rebuild/report/*"
cd / && rm -rf "$T"
echo "$(date -u +%FT%TZ) RESULT fails=$fails"
[ "$fails" -eq 0 ]
