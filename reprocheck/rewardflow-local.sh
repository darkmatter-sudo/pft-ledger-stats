#!/usr/bin/env bash
# rewardflow-local.sh: recorded local-only rebuild of rewardflow/report/REPORT.md from the uncommitted data/rewardflow/data.jsonl.
# Usage: bash reprocheck/rewardflow-local.sh   (needs .venv and the gitignored data/rewardflow/data.jsonl; for
# logs/reprocheck/rewardflow-local-rebuild.log). Offline (unshare -rn); prints only repo-relative paths.
set -uo pipefail
cd "$(git rev-parse --show-toplevel)" || exit 2
export TZ=UTC LC_ALL=C.UTF-8 PYTHONHASHSEED=0
w="$(mktemp -d "$HOME/.cache/rfl-XXXXXX")"; trap 'rm -rf "$w"' EXIT
export MPLCONFIGDIR="$w/mpl"
echo "rewardflow local rebuild - $(date -u +%FT%TZ) - HEAD $(git rev-parse HEAD)"
echo "data/rewardflow/data.jsonl is gitignored (rewardflow/README.md, Privacy); it exists only on the collecting host."
echo; echo '$ git check-ignore -v data/rewardflow/data.jsonl'; git check-ignore -v data/rewardflow/data.jsonl
echo; echo '$ wc -l data/rewardflow/data.jsonl; sha256sum data/rewardflow/data.jsonl rewardflow/analyze_rewardflow.py rewardflow/report/REPORT.md'
wc -l data/rewardflow/data.jsonl; sha256sum data/rewardflow/data.jsonl rewardflow/analyze_rewardflow.py rewardflow/report/REPORT.md
echo; echo "\$ unshare -rn \$PY rewardflow/analyze_rewardflow.py data/rewardflow/data.jsonl --out-dir <tmp>/out"
unshare -rn .venv/bin/python rewardflow/analyze_rewardflow.py data/rewardflow/data.jsonl --out-dir "$w/out" 2>&1 | sed "s#$w#<tmp>#g"
echo "(exit ${PIPESTATUS[0]})"
echo; echo '$ sha256sum <tmp>/out/REPORT.md; cmp <tmp>/out/REPORT.md rewardflow/report/REPORT.md'
sha256sum "$w/out/REPORT.md" | sed "s#$w#<tmp>#g"
if cmp "$w/out/REPORT.md" rewardflow/report/REPORT.md; then echo "REPORT.md byte-identical"; rc=0; else echo "REPORT.md DIFFERS"; rc=1; fi
echo; echo "RESULT exit $rc"; exit $rc
