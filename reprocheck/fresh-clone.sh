#!/usr/bin/env bash
# fresh-clone.sh: anonymous fresh-clone verification of one published commit (for logs/reprocheck/03-fresh-clone.log).
# Usage: PY=/path/to/venv/python PUBSCAN=/path/to/pft-pubscan bash reprocheck/fresh-clone.sh SHA [LABEL]
# Clones the public repo over HTTPS with no credentials into a new temp dir (under REPROCHECK_CLONE_PARENT,
# default ~/.cache; /tmp is noexec on hardened hosts), checks out SHA, prints sha256 of the reprocheck files and
# runs `reprocheck/record.sh LABEL --full` there (LABEL default 03-fresh-clone; checker over every REPORT.md,
# the whole pytest suite, ruff, the script linter and pft-pubscan). The temp dir is removed afterwards; its path is never printed.
set -uo pipefail
sha="${1:?usage: bash reprocheck/fresh-clone.sh SHA [LABEL]}"
label="${2:-03-fresh-clone}"
url="https://github.com/darkmatter-sudo/pft-ledger-stats.git"
parent="${REPROCHECK_CLONE_PARENT:-${XDG_CACHE_HOME:-$HOME/.cache}}"
mkdir -p "$parent" || exit 2
work="$(mktemp -d "$parent/reprocheck-clone-XXXXXX")"
trap 'rm -rf "$work"' EXIT
cd "$work" || exit 2
echo "reprocheck fresh clone - $(date -u +%FT%TZ) - $url @ $sha"
echo
echo "\$ GIT_TERMINAL_PROMPT=0 git -c credential.helper= clone -q $url repo"
GIT_TERMINAL_PROMPT=0 git -c credential.helper= clone -q "$url" repo || { echo "clone failed"; exit 1; }
cd repo || exit 2
echo "\$ git checkout -q $sha"
git checkout -q "$sha" || { echo "checkout failed"; exit 1; }
echo "HEAD $(git rev-parse HEAD) | $(git log -1 --format='%an <%ae> %s')"
echo
files="reprocheck/*.py reprocheck/*.sh reprocheck/manifest.tsv reprocheck/tests/*.py"
[ -f requirements-dev.txt ] && files="$files requirements-dev.txt .github/workflows/ci.yml"
echo "\$ sha256sum $files"
# shellcheck disable=SC2086 # word splitting of the file list is intended
sha256sum $files
echo
bash reprocheck/record.sh "$label" --full
rc=$?
echo
echo "FRESH CLONE $sha exit $rc"
exit "$rc"
