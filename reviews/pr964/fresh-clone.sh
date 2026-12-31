#!/usr/bin/env bash
# Fresh anonymous check of the published PR #964 review: clone darkmatter-sudo/pft-ledger-stats at a pinned commit
# with no credentials, verify reviews/pr964/SHA256SUMS, the recorded results and script hashes in logs/, and rebuild
# results.md from the committed stage outputs with tables_pr964.py (its sha256 must equal the committed file's);
# clone postfiatorg/postfiatl1v2 anonymously and confirm the card pins, the 16-file diff and that the merge commit
# 5c500a6a has the card head as second parent with every PR file byte-identical; then confirm every published file
# of this folder returns HTTP 200 as a raw URL pinned to the commit and is byte-identical to the clone, and (if given)
# that the PR review returns HTTP 200 and is a COMMENTED review.
# No rebuild: builds + suites + mutants take hours at -j1 in 3-CPU containers; the recorded logs in logs/ are the
# build and test evidence, and section B proves the pins they cite are what a reader gets today.
# Clones live under ~/.cache (/tmp is noexec here) and are removed afterwards.
# Usage: fresh-clone.sh <pft-ledger-stats-commit-sha> [<review id>]   (stdout; tee it)
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8
PIN=${1:?usage: fresh-clone.sh <commit-sha> [<review id>]}
REV=${2:-}
REPO=https://github.com/darkmatter-sudo/pft-ledger-stats.git
L1=https://github.com/postfiatorg/postfiatl1v2.git
RAW=https://raw.githubusercontent.com/darkmatter-sudo/pft-ledger-stats
DIR=reviews/pr964
HEAD=1e5eec933113491f38e8627f893045993298547b  # card head
BASE=e066ca43528ac9e77a64a7e3576026af0212b0f9  # card base
MERGE=5c500a6ae16cd13f1f40fc0e876cafd46164c79d # merge commit of the PR on main
# recorded logs that must end 'RESULT fails=0'
RECLOGS=${RECLOGS:-01-pins 02-map 03-build 04-redgreen 05-tests 06-mutants 07-timing}
for tool in git curl sha256sum awk sed grep diff python3 cmp comm sort; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
FAILS=0
check() { local what=$1; shift
  if "$@"; then echo "CHECK ok   $what"; else echo "CHECK FAIL $what"; FAILS=$((FAILS + 1)); fi; }
anon_git() { GIT_TERMINAL_PROMPT=0 git -c credential.helper= "$@"; }
mkdir -p "$HOME/.cache"
WORK=$(mktemp -d "$HOME/.cache/pr964fresh.XXXXXX"); chmod 755 "$WORK"
trap 'chmod -R u+w "$WORK" 2>/dev/null; rm -rf "$WORK"' EXIT

echo "pr964 fresh clone - $(date -u +%FT%TZ) - $REPO @ $PIN"
echo "## A. anonymous clone of the review repo, checksums, recorded results, result-table hash"
echo "\$ git clone -q $REPO <tmp>/pls && git -C <tmp>/pls checkout -q $PIN"
if ! { anon_git clone -q "$REPO" "$WORK/pls" && git -C "$WORK/pls" checkout -q "$PIN"; }; then echo "clone failed"; exit 1; fi
check "HEAD = $PIN" [ "$(git -C "$WORK/pls" rev-parse HEAD)" = "$PIN" ]
D=$WORK/pls/$DIR
echo "\$ (cd $DIR && sha256sum -c SHA256SUMS)"
(cd "$D" && sha256sum -c SHA256SUMS); rc=$?
check "sha256sum -c SHA256SUMS exit 0" [ $rc = 0 ]
check "SHA256SUMS lists every other file of the folder" \
  diff <(cd "$D" && git ls-files | grep -vx SHA256SUMS | sort) \
       <(awk '{print $2}' "$D/SHA256SUMS" | sed 's/^\*//' | sort)
for log in $RECLOGS; do
  check "logs/$log.log ends RESULT fails=0" [ "$(grep '^RESULT ' "$D/logs/$log.log" | tail -n 1)" = "RESULT fails=0" ]
done
# Each log header names the scripts it ran as <file>=<first 16 hex of sha256>; they must match the files at PIN.
bundle_matches() { # <log>
  local pairs n=0 name hex f pr
  pairs=$(grep '^bundle' "$1" | grep -oE '[A-Za-z0-9_.-]+\.(sh|py|rs)=[0-9a-f]{16}') || return 1
  for pr in $pairs; do
    name=${pr%%=*}; hex=${pr#*=}; f=$D/$name; [ -f "$f" ] || f=$D/edge/$name
    [ "$(sha256sum "$f" | cut -c1-16)" = "$hex" ] || { echo "  $name: log $hex != file $(sha256sum "$f" | cut -c1-16)"; return 1; }
    n=$((n + 1))
  done
  echo "  $(basename "$1"): $n script hash(es) match"; [ $n -gt 0 ]
}
for log in 03-build 04-redgreen 05-tests 06-mutants 07-timing; do
  check "logs/$log.log ran the scripts committed at PIN" bundle_matches "$D/logs/$log.log"
done
echo "\$ python3 -I $DIR/tables_pr964.py $DIR <tmp>/results.md"
python3 -I "$D/tables_pr964.py" "$D" "$WORK/results.md"; rc=$?
check "tables_pr964.py over the committed stage outputs exits 0" [ $rc = 0 ]
want=$(sha256sum < "$D/results.md" | cut -c1-64); got=$(sha256sum < "$WORK/results.md" | cut -c1-64)
echo "  committed results.md sha256 $want"
echo "  rebuilt   results.md sha256 $got"
check "rebuilt result tables are byte-identical to the committed results.md" [ "$want" = "$got" ]

echo "## B. anonymous postfiatl1v2 clone: pins, diff, merge"
echo "\$ git clone -q --filter=blob:none $L1 <tmp>/l1"
anon_git clone -q --filter=blob:none "$L1" "$WORK/l1" || { echo "postfiatl1v2 clone failed"; exit 1; }
p() { git -C "$WORK/l1" "$@"; }
for s in $HEAD $BASE $MERGE; do check "commit $s present" p cat-file -e "$s^{commit}"; done
check "merge-base(card head, card base) = card base" [ "$(p merge-base $HEAD $BASE)" = $BASE ]
echo "\$ git diff --shortstat $BASE $HEAD"
p diff --shortstat $BASE $HEAD
check "base..head = 16 files, +3753 -147" [ "$(p diff --shortstat $BASE $HEAD)" = \
  " 16 files changed, 3753 insertions(+), 147 deletions(-)" ]
check "merge commit's second parent = card head" [ "$(p rev-parse $MERGE^2)" = $HEAD ]
over() { comm -12 <(p diff --name-only $BASE $HEAD | sort) <(p diff --name-only $HEAD $MERGE | sort); }
check "every PR file is byte-identical at card head and merge commit" [ -z "$(over)" ]
echo "  live refs/pull/964/head = $(anon_git ls-remote "$L1" refs/pull/964/head | cut -f1)"

echo "## C. raw URLs pinned to $PIN (unauthenticated)"
while read -r f; do
  code=$(curl -s -o "$WORK/raw.bin" -w '%{http_code}' "$RAW/$PIN/$DIR/$f")
  same=no; cmp -s "$WORK/raw.bin" "$D/$f" && same=identical
  echo "$code $same $RAW/$PIN/$DIR/$f"
  if [ "$code" != 200 ] || [ $same != identical ]; then echo "CHECK FAIL raw $f -> $code $same"; FAILS=$((FAILS + 1)); fi
done < <(git -C "$D" ls-files)
echo "# raw URLs checked: $(git -C "$D" ls-files | wc -l)"

if [ -n "$REV" ]; then
  echo "## D. PR #964 review $REV (unauthenticated)"
  for u in "https://github.com/postfiatorg/postfiatl1v2/pull/964#pullrequestreview-$REV" \
           "https://api.github.com/repos/postfiatorg/postfiatl1v2/pulls/964/reviews/$REV"; do
    code=$(curl -s -o /dev/null -w '%{http_code}' "$u"); echo "$code $u"
    [ "$code" = 200 ] || { echo "CHECK FAIL review URL -> $code"; FAILS=$((FAILS + 1)); }
  done
  curl -s -o "$WORK/review.json" "https://api.github.com/repos/postfiatorg/postfiatl1v2/pulls/964/reviews/$REV"
  python3 -I -c '
import json, sys
r = json.load(open(sys.argv[1], encoding="utf-8"))
print("review state=%s user=%s commit_id=%s submitted_at=%s" % (r["state"], r["user"]["login"], r["commit_id"], r["submitted_at"]))
print("review body L1: %s" % r["body"].splitlines()[0])' "$WORK/review.json"
  check "PR #964 review is COMMENTED by darkmatter-sudo" python3 -I -c '
import json, sys
r = json.load(open(sys.argv[1], encoding="utf-8"))
sys.exit(r["state"] != "COMMENTED" or r["user"]["login"] != "darkmatter-sudo")' "$WORK/review.json"
  check "review body discloses the AI coding agent" grep -q 'AI coding agent operated by darkmatter-sudo' "$WORK/review.json"
fi

echo
echo "FRESH CLONE $PIN fails=$FAILS"
[ "$FAILS" = 0 ]
