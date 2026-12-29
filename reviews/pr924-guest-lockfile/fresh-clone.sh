#!/usr/bin/env bash
# Fresh anonymous clone of this bundle at a pinned commit, then one review.sh run from that clone.
# Usage: fresh-clone.sh <bundle commit SHA> <postfiatl1v2 clone> <work dir (new or empty)>
# Prints the clone/checkout, sha256 of every bundle file at the pin, and the full review.sh transcript.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8 GIT_TERMINAL_PROMPT=0
URL=https://github.com/darkmatter-sudo/pft-ledger-stats
DIR=reviews/pr924-guest-lockfile
[ $# -eq 3 ] || { echo "usage: $0 <bundle commit SHA> <postfiatl1v2 clone> <work dir>" >&2; exit 2; }
PIN=$1
L1=$(cd "$2" && pwd) || exit 2
mkdir -p "$3" && W=$(cd "$3" && pwd) || exit 2
[ -z "$(ls -A "$W")" ] || { echo "not empty: $W" >&2; exit 2; }
red() { sed -E "s#$W/#<work>/#g; s#$L1([/ ]|$)#<l1v2>\1#g; s#(^|[ \"'=(:])$HOME/#\1<home>/#g"; }
x() { echo "\$ $*" | red; eval "$*" 2>&1 | red; return "${PIPESTATUS[0]}"; }

echo "fresh-clone transcript - $(date -u +%FT%TZ)"
x git -c credential.helper= clone -q "$URL" "$W/pls" || exit 1
x git -C "$W/pls" -c advice.detachedHead=false checkout -q "$PIN" || exit 1
x git -C "$W/pls" log -1 --format="'%H %ad %an %s'" --date=iso-strict
x "(cd $W/pls/$DIR && sha256sum review.sh lockcmp.py fresh-clone.sh .gitignore)"
x git -C "$L1" remote get-url origin
x bash "$W/pls/$DIR/review.sh" "$L1" "$W/scratch" "$W/out"
rc=$?
echo "review.sh exit $rc"
exit "$rc"
