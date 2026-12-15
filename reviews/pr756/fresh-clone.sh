#!/usr/bin/env bash
# Fresh anonymous check of the published PR #756 review: clone darkmatter-sudo/pft-ledger-stats at a
# pinned commit with no credentials, verify reviews/pr756/SHA256SUMS, download the
# PR's baseline, report and run script as raw files pinned to the PR head (sha256-checked), then rerun
# from the clone: the unit tests, the row-guard test, claims.py and compare.py on the published run logs.
# The reruns must reproduce the published claims.txt, compare.txt and comparison.csv byte for byte.
# Finally every file of the folder must return HTTP 200 as a raw URL pinned to the commit.
# The benchmarks themselves are not rerun here (they need the ~1 h release build; see review-run.sh).
# Clones live under ~/.cache (/tmp is noexec here) and are removed afterwards.
# Usage: fresh-clone.sh <pft-ledger-stats-commit-sha>   (prints to stdout; the caller tees it to a log)
set -uo pipefail
export TZ=UTC
PIN=${1:?usage: fresh-clone.sh <commit-sha>}
REPO=https://github.com/darkmatter-sudo/pft-ledger-stats.git
RAW=https://raw.githubusercontent.com/darkmatter-sudo/pft-ledger-stats
L1V2_RAW=https://raw.githubusercontent.com/postfiatorg/postfiatl1v2/f45e96af2739ea0bb63988d339c5afb59231a77a
DIR=reviews/pr756
IMG=rust:1.95.0-bookworm
# sha256 of the PR-head inputs (git show f45e96af:<path> | sha256sum)
INPUTS="benchmarks/fee-sizing/baseline-20261215.jsonl 8046640ea1a656993051a48ecf2b0020d172a26038ea761ebf8575aa689e61d4
docs/status/empirical-fee-sizing-and-soak-20261215.md 4a6021ffc27206a1db2b02ca0de93bfa197d228ee2615554aaf824819421af6b
benchmarks/fee-sizing/run e7c2d12e1cadfefc00442ff533bc062a1fa4c1131cef0544487f7aa44c484ccf"
for tool in git curl sha256sum awk diff docker python3 cmp; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
FAILS=0
check() { local what=$1; shift
  if "$@"; then echo "CHECK ok   $what"; else echo "CHECK FAIL $what"; FAILS=$((FAILS + 1)); fi; }
WORK=$(mktemp -d "$HOME/.cache/pr756fresh.XXXXXX"); chmod 755 "$WORK"
trap 'rm -rf "$WORK"' EXIT

echo "pr756 fresh clone - $(date -u +%FT%TZ) - $REPO @ $PIN"
echo "## A. anonymous clone of the review repo, checksums"
echo "\$ git clone -q $REPO <tmp>/stats && git -C <tmp>/stats checkout -q $PIN"
if ! { GIT_TERMINAL_PROMPT=0 git -c credential.helper= clone -q "$REPO" "$WORK/stats" \
       && git -C "$WORK/stats" checkout -q "$PIN"; }; then echo "clone failed"; exit 1; fi
check "HEAD = $PIN" [ "$(git -C "$WORK/stats" rev-parse HEAD)" = "$PIN" ]
D=$WORK/stats/$DIR
echo "\$ (cd $DIR && sha256sum -c SHA256SUMS)"
(cd "$D" && sha256sum -c SHA256SUMS); rc=$?
check "sha256sum -c SHA256SUMS exit 0" [ $rc = 0 ]
check "SHA256SUMS lists every other file of the folder" \
  diff <(cd "$D" && git ls-files | grep -vx SHA256SUMS | sort) <(awk '{print $2}' "$D/SHA256SUMS" | sed 's/^\*//' | sort)

echo "## B. PR-head inputs as pinned raw files"
mkdir -p "$WORK/in"
while read -r path sum; do
  f=$WORK/in/$(basename "$path")
  code=$(curl -s -o "$f" -w '%{http_code}' "$L1V2_RAW/$path")
  got=$(sha256sum < "$f" | cut -d' ' -f1)
  echo "$code $L1V2_RAW/$path sha256=$got"
  check "$path: HTTP 200 and sha256 = $sum" [ "$code:$got" = "200:$sum" ]
done <<< "$INPUTS"

echo "## C. rerun the review scripts from the clone"
echo "\$ python3 -I -m unittest discover -s tests   (python:3.12-slim, --network none)"
docker run --rm --network none --user "$(id -u):$(id -g)" -e PYTHONDONTWRITEBYTECODE=1 -v "$D:/r:ro" -w /r \
  python:3.12-slim python -I -m unittest discover -s tests 2>&1 | tail -3
check "compare.py unit tests pass" [ "${PIPESTATUS[0]}" = 0 ]
echo "\$ tests/guard_test.sh <PR run script> <scratch>   ($IMG, --network none)"
docker run --rm --network none --user "$(id -u):$(id -g)" -e HOME=/tmp -v "$D/tests:/t:ro" \
  -v "$WORK/in/run:/run.sh:ro" --tmpfs /s:exec "$IMG" bash /t/guard_test.sh /run.sh /s/g
check "guard_test.sh GUARD_RESULT fails=0" [ $? = 0 ]
echo "\$ python3 -I claims.py <report> <baseline> <run>"
python3 -I "$D/claims.py" "$WORK/in/empirical-fee-sizing-and-soak-20261215.md" \
  "$WORK/in/baseline-20261215.jsonl" "$WORK/in/run" > "$WORK/claims.txt"; rc=$?
tail -1 "$WORK/claims.txt"
check "claims.py exit 0" [ $rc = 0 ]
check "claims.txt byte-identical" cmp "$WORK/claims.txt" "$D/logs/claims.txt"
echo "\$ python3 -I compare.py <baseline> logs/run1.jsonl logs/run2.jsonl logs/run3.jsonl --csv <tmp>/comparison.csv"
python3 -I "$D/compare.py" "$WORK/in/baseline-20261215.jsonl" "$D/logs/run1.jsonl" "$D/logs/run2.jsonl" \
  "$D/logs/run3.jsonl" --csv "$WORK/comparison.csv" | sed "s#$D/logs/#<out>/#" > "$WORK/compare.txt"; rc=$?
grep -E '^(RANK|COMPARE|DISCREPANCY)' "$WORK/compare.txt"
check "compare.py exit 0" [ $rc = 0 ]
check "compare.txt byte-identical to published logs/compare.txt" cmp "$WORK/compare.txt" "$D/logs/compare.txt"
check "comparison.csv byte-identical to published logs/comparison.csv" cmp "$WORK/comparison.csv" "$D/logs/comparison.csv"

echo "## D. raw URLs pinned to $PIN (unauthenticated)"
n=0
while read -r f; do
  code=$(curl -s -o /dev/null -w '%{http_code}' "$RAW/$PIN/$DIR/$f"); n=$((n + 1))
  echo "$code $RAW/$PIN/$DIR/$f"
  [ "$code" = 200 ] || { echo "CHECK FAIL raw $f -> $code"; FAILS=$((FAILS + 1)); }
done < <(git -C "$D" ls-files)
echo "# raw URLs checked: $n"

echo
echo "FRESH CLONE $PIN failures=$FAILS"
[ "$FAILS" = 0 ]
