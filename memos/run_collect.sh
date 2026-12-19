#!/usr/bin/env bash
# Recorded collection of the memos census window (read-only; public RPC `server_info`/`ledger`, one own-node
# `ledger` call for the anchor):
#   PY=python3 bash memos/run_collect.sh <start> <end> <main-pin> | tee LOG
# Prints the code commit and a clean-tree check for memos/, then runs collect_memos.py into memos/data/.
# Re-running with the same arguments resumes the window (the log then shows a RESUME line).
set -uo pipefail
START=${1:?first ledger}
END=${2:?last ledger}
PIN=${3:?main commit the window was pinned against}
PY=${PY:-python3}
cd "$(dirname "$0")/.." || exit 1
echo "# memos collection | $(date -u +%FT%TZ) | $(sed -n 's/^PRETTY_NAME="\(.*\)"$/\1/p' /etc/os-release) | $("$PY" --version)"
echo "code commit: $(git rev-parse HEAD)"
echo "memos/ code changes vs commit (empty = clean): [$(git status --porcelain -- memos/*.py memos/*.sh | tr '\n' ' ')]"
"$PY" -I memos/collect_memos.py --start "$START" --end "$END" --pin "$PIN" --out memos/data \
	--anchor-container postfiatd
rc=$?
echo "$(date -u +%FT%TZ) COLLECT_RESULT rc=$rc"
exit "$rc"
