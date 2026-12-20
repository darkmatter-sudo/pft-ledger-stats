#!/usr/bin/env bash
# Fresh anonymous check of the published PR #823 review: clone darkmatter-sudo/pft-ledger-stats at a
# pinned commit with no credentials, verify reviews/pr823/SHA256SUMS, clone postfiatorg/postfiatl1v2
# anonymously, and run the CLONED review-run.sh with STEPS="1 3 5" and an EMPTY toolchain/cargo cache:
# step 1 (pins, four-file PR diff, file hashes, mutant match check, dependency fetch), step 3 (red/green:
# the seven new tests at head, then on the red tree = base + the PR's test file + its lib_tests.rs
# registration) and step 5 (scratch probes: root_sequence()+1 retention at head, base vs head quotes
# byte-identical with no committed entry listed). Then confirm every published file of this folder
# returns HTTP 200 as a raw URL pinned to the commit and is byte-identical to the clone, and (if given)
# that the PR review returns HTTP 200 without credentials.
# Clones live under ~/.cache (/tmp is noexec here) and are removed afterwards.
# Usage: fresh-clone.sh <pft-ledger-stats-commit-sha> [<review id>]   (prints to stdout; tee it to a log)
set -uo pipefail
export TZ=UTC
PIN=${1:?usage: fresh-clone.sh <commit-sha> [<review id>]}
REVIEW=${2:-}
REPO=https://github.com/darkmatter-sudo/pft-ledger-stats.git
L1V2=https://github.com/postfiatorg/postfiatl1v2.git
RAW=https://raw.githubusercontent.com/darkmatter-sudo/pft-ledger-stats
DIR=reviews/pr823
for tool in git curl sha256sum awk diff python3; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
FAILS=0
check() { local what=$1; shift
  if "$@"; then echo "CHECK ok   $what"; else echo "CHECK FAIL $what"; FAILS=$((FAILS + 1)); fi; }
anon_clone() { GIT_TERMINAL_PROMPT=0 git -c credential.helper= clone -q "$@"; }
WORK=$(mktemp -d "$HOME/.cache/pr823fresh.XXXXXX"); chmod 755 "$WORK"
# build outputs written by the containers belong to this user (docker --user), so rm works without sudo
trap 'rm -rf "$WORK"' EXIT

echo "pr823 fresh clone - $(date -u +%FT%TZ) - $REPO @ $PIN"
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

echo "## B. anonymous postfiatl1v2 clone, cloned review-run.sh STEPS=\"1 3 5\" (fresh scratch, empty caches)"
echo "\$ git clone -q $L1V2 <tmp>/l1v2"
# a ~270 MB anonymous clone can end in 'early EOF'; one unchanged retry
anon_clone "$L1V2" "$WORK/l1v2" || { echo "l1v2 clone failed once, retrying"; rm -rf "$WORK/l1v2"; anon_clone "$L1V2" "$WORK/l1v2"; } ||
  { echo "l1v2 clone failed"; exit 1; }
echo "\$ STEPS=\"1 3 5\" PR823_CACHE=<tmp>/cache $DIR/review-run.sh <tmp>/l1v2 <tmp>/scratch"
STEPS="1 3 5" PR823_CACHE="$WORK/cache" bash "$WORK/stats/$DIR/review-run.sh" "$WORK/l1v2" "$WORK/scratch" > "$WORK/run.txt" 2>&1; rc=$?
sed "s|$WORK|<tmp>|g; s|$HOME|<home>|g; s/^RESULT fails=/RERUN_RESULT fails=/" "$WORK/run.txt"
check "cloned review-run.sh exit 0" [ $rc = 0 ]
check "cloned review-run.sh RESULT fails=0" grep -qx 'RESULT fails=0' "$WORK/run.txt"
echo "# CHECK lines in the cloned run: $(grep -c '^CHECK ok' "$WORK/run.txt") ok, $(grep -c '^CHECK FAIL' "$WORK/run.txt") FAIL"

echo "## C. raw URLs pinned to $PIN (unauthenticated)"
while read -r f; do
  code=$(curl -s -o "$WORK/raw.bin" -w '%{http_code}' "$RAW/$PIN/$DIR/$f")
  same=no; cmp -s "$WORK/raw.bin" "$WORK/stats/$DIR/$f" && same=identical
  echo "$code $same $RAW/$PIN/$DIR/$f"
  if [ "$code" != 200 ] || [ $same != identical ]; then echo "CHECK FAIL raw $f -> $code $same"; FAILS=$((FAILS + 1)); fi
done < <(git -C "$WORK/stats/$DIR" ls-files)
echo "# raw URLs checked: $(git -C "$WORK/stats/$DIR" ls-files | wc -l)"

if [ -n "$REVIEW" ]; then
  echo "## D. PR #823 review $REVIEW (unauthenticated)"
  for u in "https://github.com/postfiatorg/postfiatl1v2/pull/823#pullrequestreview-$REVIEW" \
           "https://api.github.com/repos/postfiatorg/postfiatl1v2/pulls/823/reviews/$REVIEW"; do
    code=$(curl -s -o /dev/null -w '%{http_code}' "$u"); echo "$code $u"
    [ "$code" = 200 ] || { echo "CHECK FAIL review URL -> $code"; FAILS=$((FAILS + 1)); }
  done
  curl -s -D "$WORK/hdr" -o "$WORK/review.json" "https://api.github.com/repos/postfiatorg/postfiatl1v2/pulls/823/reviews/$REVIEW"
  echo "single-review API status line: $(head -1 "$WORK/hdr" | tr -d '\r')"
  python3 -I -c '
import json, sys
r = json.load(open(sys.argv[1], encoding="utf-8"))
print("review state=%s user=%s commit_id=%s submitted_at=%s" % (r["state"], r["user"]["login"], r["commit_id"], r["submitted_at"]))
for n, line in enumerate(r["body"].splitlines()[:2], 1):
    print("review body L%d: %s" % (n, line))' "$WORK/review.json"
fi

echo
echo "FRESH CLONE $PIN fails=$FAILS"
[ "$FAILS" = 0 ]
