#!/usr/bin/env bash
# Fresh anonymous check of the published PR #968 benchmark claim re-derivation review: clone darkmatter-sudo/pft-ledger-stats
# at a pinned commit with no credentials, verify reviews/pr968/SHA256SUMS, clone
# postfiatorg/postfiatl1v2 anonymously, run the CLONED review-run.sh end to end (same steps as the recorded
# run: pins, export of the 8 JSON + document + wire.rs at the pins, rederive.py claims + controls, pytest), check that the
# re-derived claim table hash equals the committed claims.tsv hash (and the README's), then confirm every
# published file of this folder returns HTTP 200 as a raw URL pinned to the commit, and (if given) that the
# PR review returns HTTP 200 without credentials.
# Clones live under ~/.cache (/tmp is noexec here) and are removed afterwards.
# Usage: fresh-clone.sh <pft-ledger-stats-commit-sha> [<review id>]   (prints to stdout; tee it to a log)
set -uo pipefail
export TZ=UTC
PIN=${1:?usage: fresh-clone.sh <commit-sha> [<review id>]}
REVIEW=${2:-}
REPO=https://github.com/darkmatter-sudo/pft-ledger-stats.git
L1V2=https://github.com/postfiatorg/postfiatl1v2.git
RAW=https://raw.githubusercontent.com/darkmatter-sudo/pft-ledger-stats
DIR=reviews/pr968
for tool in git curl sha256sum awk diff python3 tar cmp; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
FAILS=0
check() { local what=$1; shift
  if "$@"; then echo "CHECK ok   $what"; else echo "CHECK FAIL $what"; FAILS=$((FAILS + 1)); fi; }
anon_clone() { GIT_TERMINAL_PROMPT=0 git -c credential.helper= clone -q "$@"; }
WORK=$(mktemp -d "$HOME/.cache/pr968fresh.XXXXXX"); chmod 755 "$WORK"
trap 'rm -rf "$WORK"' EXIT

echo "pr968 fresh clone - $(date -u +%FT%TZ) - $REPO @ $PIN"
echo "## A. anonymous clone of the review repo, checksums"
echo "\$ git clone -q $REPO <tmp>/stats && git -C <tmp>/stats checkout -q $PIN"
if ! { anon_clone "$REPO" "$WORK/stats" && git -C "$WORK/stats" checkout -q "$PIN"; }; then echo "clone failed"; exit 1; fi
check "HEAD = $PIN" [ "$(git -C "$WORK/stats" rev-parse HEAD)" = "$PIN" ]
echo "\$ (cd $DIR && sha256sum -c SHA256SUMS)"
(cd "$WORK/stats/$DIR" && sha256sum -c SHA256SUMS); rc=$?
check "sha256sum -c SHA256SUMS exit 0" [ $rc = 0 ]
check "SHA256SUMS lists every other file of the folder" \
  diff <(cd "$WORK/stats/$DIR" && git ls-files | grep -vx SHA256SUMS | sort) \
       <(awk '{print $2}' "$WORK/stats/$DIR/SHA256SUMS" | sed 's/^\*//' | sort)

echo "## B. anonymous postfiatl1v2 clone, cloned review-run.sh (fresh scratch)"
echo "\$ git clone -q $L1V2 <tmp>/l1v2"
anon_clone "$L1V2" "$WORK/l1v2" || { echo "l1v2 clone failed"; exit 1; }
echo "\$ $DIR/review-run.sh <tmp>/l1v2 <tmp>/scratch"
bash "$WORK/stats/$DIR/review-run.sh" "$WORK/l1v2" "$WORK/scratch" > "$WORK/run.txt" 2>&1; rc=$?
cat "$WORK/run.txt"
check "cloned review-run.sh exit 0" [ $rc = 0 ]
check "cloned review-run.sh RESULT fails=0" grep -qx 'RESULT fails=0' "$WORK/run.txt"
echo "# CHECK lines in the cloned run: $(grep -c '^CHECK ok' "$WORK/run.txt") ok, $(grep -c '^CHECK FAIL' "$WORK/run.txt") FAIL"
echo "## B2. claim table hash"
COMMITTED=$(sha256sum "$WORK/stats/$DIR/claims.tsv" | cut -c1-64)
REDERIVED=$(sed -n 's/^claims.tsv: [0-9]* rows, sha256 \([0-9a-f]\{64\}\)$/\1/p' "$WORK/run.txt")
echo "committed claims.tsv sha256 $COMMITTED"
echo "re-derived (cloned run)    $REDERIVED"
check "re-derived claim table hash == committed claims.tsv hash" [ "$REDERIVED" = "$COMMITTED" ]
check "README states the same table hash" grep -q "$COMMITTED" "$WORK/stats/$DIR/README.md"

echo "## C. raw URLs pinned to $PIN (unauthenticated)"
while read -r f; do
  code=$(curl -s -o /dev/null -w '%{http_code}' "$RAW/$PIN/$DIR/$f")
  echo "$code $RAW/$PIN/$DIR/$f"
  [ "$code" = 200 ] || { echo "CHECK FAIL raw $f -> $code"; FAILS=$((FAILS + 1)); }
done < <(git -C "$WORK/stats/$DIR" ls-files)
echo "# raw URLs checked: $(git -C "$WORK/stats/$DIR" ls-files | wc -l)"

if [ -n "$REVIEW" ]; then
  echo "## D. PR #968 review $REVIEW (unauthenticated)"
  for u in "https://github.com/postfiatorg/postfiatl1v2/pull/968#pullrequestreview-$REVIEW" \
           "https://api.github.com/repos/postfiatorg/postfiatl1v2/pulls/968/reviews/$REVIEW"; do
    code=$(curl -s -o /dev/null -w '%{http_code}' "$u"); echo "$code $u"
    [ "$code" = 200 ] || { echo "CHECK FAIL review URL -> $code"; FAILS=$((FAILS + 1)); }
  done
  curl -fsS "https://api.github.com/repos/postfiatorg/postfiatl1v2/pulls/968/reviews/$REVIEW" | python3 -I -c '
import json, sys
r = json.load(sys.stdin)
print("review state=%s user=%s commit_id=%s submitted_at=%s" % (r["state"], r["user"]["login"], r["commit_id"], r["submitted_at"]))'
fi

echo
echo "FRESH CLONE $PIN failures=$FAILS"
[ "$FAILS" = 0 ]
