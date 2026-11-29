#!/usr/bin/env bash
# Run `collect_roundtime.py record` inside the node container's network namespace (the WebSocket
# listens on the container's own 127.0.0.1:6006, which docker-proxy cannot reach), as an
# unprivileged user: nsenter enters only the net namespace, then drops to RUN_UID/RUN_GID.
# Nothing is executed inside the container itself (no docker exec).
# Usage: sudo RUN_UID=1000 RUN_GID=1000 CONTAINER=postfiatd bash run-collector.sh --out DIR --host NAME --hours 6
set -euo pipefail
CONTAINER="${CONTAINER:-postfiatd}"
: "${RUN_UID:?set RUN_UID}" "${RUN_GID:?set RUN_GID}"
here="$(cd "$(dirname "$0")" && pwd)"
pid="$(docker inspect -f '{{.State.Pid}}' "$CONTAINER")"
[ "$pid" -gt 0 ] || { echo "container $CONTAINER not running" >&2; exit 1; }
exec nsenter -t "$pid" -n --setuid "$RUN_UID" --setgid "$RUN_GID" -- \
  nice -n 10 /usr/bin/python3 -I -u "$here/collect_roundtime.py" record "$@"
