#!/usr/bin/env bash
# Start/stop the throwaway standalone postfiatd used to build txsig fixtures.
#   standalone.sh up    start (fresh genesis ledger every time), wait until server_state=full
#   standalone.sh down  remove the container
# The live node is never touched: separate container, no peers (-a), RPC on 127.0.0.1:$PORT only.
set -euo pipefail
NAME=${NAME:-pft-txsig-standalone}
IMAGE=${IMAGE:-agtipft/postfiatd:testnet-light-latest}
PORT=${PORT:-15005}
here=$(cd "$(dirname "$0")" && pwd)
case "${1:-}" in
up)
	docker rm -f "$NAME" >/dev/null 2>&1 || true
	docker run -d --name "$NAME" --memory 1g -p "127.0.0.1:$PORT:5005" \
		-v "$here/postfiatd-standalone.cfg:/cfg/postfiatd.cfg:ro" \
		--entrypoint /usr/local/bin/postfiatd "$IMAGE" --conf /cfg/postfiatd.cfg -a --start >/dev/null
	for _ in $(seq 1 30); do
		if curl -s -m 2 "http://127.0.0.1:$PORT" -d '{"method":"server_info"}' | grep -q '"server_state" *: *"full"'; then
			echo "standalone up: $(docker inspect -f '{{.Config.Image}} {{.Image}}' "$NAME") on 127.0.0.1:$PORT"
			exit 0
		fi
		sleep 1
	done
	echo "standalone did not reach full" >&2
	exit 1
	;;
down)
	docker rm -f "$NAME" >/dev/null
	echo "standalone removed"
	;;
*)
	echo "usage: $0 up|down" >&2
	exit 3
	;;
esac
