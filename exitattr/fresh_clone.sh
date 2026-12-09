#!/usr/bin/env bash
# Fresh public clone of a pinned commit, then the offline checks (checksums, lint, tests + controls,
# byte-identical rebuild). Needs no node, no Prometheus and no credentials.
#   bash exitattr/fresh_clone.sh <commit-sha>
set -uo pipefail
PIN=${1:?commit sha}
REPO=https://github.com/darkmatter-sudo/pft-ledger-stats.git
dir=$(mktemp -d)
trap 'rm -rf "$dir"' EXIT
echo "\$ git clone -q $REPO <tmp> && git -C <tmp> checkout -q $PIN"
git clone -q "$REPO" "$dir/c" && git -C "$dir/c" checkout -q "$PIN" || exit 1
echo "HEAD $(git -C "$dir/c" rev-parse HEAD)"
echo "\$ sha256sum exitattr/*.py exitattr/*.sh"
(cd "$dir/c" && sha256sum exitattr/*.py exitattr/*.sh exitattr/tests/*.py)
bash "$dir/c/exitattr/checks.sh"
