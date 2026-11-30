#!/usr/bin/env bash
# Run the vhsaudit recorder until its window ends. A failed run (exit other than 0 or 2) is re-entered
# after 10 s: the collector resumes the same record, keeps the first session's schedule and logs the
# down time as a `restart` gap. Exit 2 (stopped by a signal) is not re-entered.
# Usage: bash run_host.sh DATA_DIR
set -uo pipefail
out=${1:?usage: run_host.sh DATA_DIR}
here="$(cd "$(dirname "$0")" && pwd)"
while true; do
	/usr/bin/python3 -I -u "$here/collect_vhsaudit.py" record --out "$out" --log "$out/collect.log"
	rc=$?
	echo "$(date -u +%FT%TZ) collector exit $rc" >>"$out/collect.log"
	if [ "$rc" = 0 ] || [ "$rc" = 2 ]; then
		exit "$rc"
	fi
	sleep 10
done
