#!/usr/bin/env bash
# Fresh anonymous-clone re-check of the PR #917 review bundle, offline against the committed fetch records.
# Usage: fresh-clone.sh <pft-ledger-stats commit SHA> <scratch dir (new or empty)>
# Network: anonymous git clone of darkmatter-sudo/pft-ledger-stats and shallow fetches of the three pinned
# postfiatl1v2 commits. No external link, API or PyPI request: the checker replays the committed fetch records.
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8 GIT_TERMINAL_PROMPT=0
HEAD=b2ecdc7eea459f160d63d2613bf5a8c2c7fbc6c2
MAIN=b722f82c7d06a129113a1abfabc52b151c3fbfac
SPEC=docs/specs/validator-set-changes-live-v1.md
[ $# -eq 2 ] || { echo "usage: $0 <pft-ledger-stats commit> <scratch dir>" >&2; exit 2; }
PIN=$1
mkdir -p "$2" && SCR=$(cd "$2" && pwd) || exit 2
[ -z "$(ls -A "$SCR")" ] || { echo "not empty: $SCR" >&2; exit 2; }
fails=0
check() { if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi; }
red() { sed "s|$SCR|<scratch>|g; s|$HOME|<home>|g; s|$(id -un)|<user>|g"; }
x() { echo "\$ $*" | red; eval "$*" 2>&1 | red; return "${PIPESTATUS[0]}"; }

date -u +%Y-%m-%dT%H:%M:%SZ
x "git -c credential.helper= clone -q https://github.com/darkmatter-sudo/pft-ledger-stats.git '$SCR/stats'"
x "git -C '$SCR/stats' checkout -q $PIN"
[ "$(git -C "$SCR/stats" rev-parse HEAD)" = "$PIN" ]; check $? "pft-ledger-stats checked out at $PIN"
B=$SCR/stats/reviews/pr917
x "git -C '$SCR/stats' log -1 --format='%H %ad %an' --date=iso-strict"
x "cd '$B' && sha256sum -c SHA256SUMS | tail -n 3"
(cd "$B" && sha256sum -c --quiet SHA256SUMS); check $? "every file in reviews/pr917/SHA256SUMS matches"
x "git init -q '$SCR/l1v2' && git -C '$SCR/l1v2' -c credential.helper= fetch -q --depth 1 https://github.com/postfiatorg/postfiatl1v2.git $HEAD $MAIN"
for c in $HEAD $MAIN; do
  [ "$(git -C "$SCR/l1v2" cat-file -t $c 2>/dev/null)" = commit ]; check $? "postfiatl1v2 $c fetched"
done
x "cd '$B' && python3 -I -m unittest discover -s tests 2>&1 | tail -n 3"
(cd "$B" && python3 -I -m unittest discover -s tests >/dev/null 2>&1); check $? "fixture tests pass"
x "cd '$B' && COLUMNS=400 python3 -I mutants.py > '$SCR/mutants.txt'"; check $? "mutants.py exit 0"
cat "$SCR/mutants.txt"
cmp -s "$SCR/mutants.txt" "$B/logs/out/mutants.txt"; check $? "mutant results identical to logs/out/mutants.txt"
for t in head main; do
  rev=$HEAD; [ $t = main ] && rev=$MAIN
  x "python3 -I '$B/check_spec.py' --repo '$SCR/l1v2' --rev $rev --spec $SPEC --spec-rev $HEAD --offline '$B/logs/out/fetch-$t.json' > '$SCR/check-$t.txt'"
  check $? "check_spec.py --offline at $t exit 0"
  cmp -s <(sed 's/ MODE offline$/ MODE -/' "$SCR/check-$t.txt") <(sed 's/ MODE record$/ MODE -/' "$B/logs/out/check-$t.txt")
  check $? "offline check-$t identical to logs/out/check-$t.txt (MODE word aside)"
  grep -E '^(COUNT|FINDINGS)' "$SCR/check-$t.txt"
done
x "python3 -I '$B/facts_main.py' --repo '$SCR/l1v2' --rev $MAIN > '$SCR/facts-main.txt'"; check $? "facts_main.py at MAIN exit 0"
cmp -s "$SCR/facts-main.txt" "$B/logs/out/facts-main.txt"; check $? "facts at MAIN identical to logs/out/facts-main.txt"
grep '^PREMISE' "$SCR/facts-main.txt"
echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
