#!/usr/bin/env bash
# The two read-only eth_calls PR #777 adds, sent once each to the tool's default Ethereum RPC
# (exit_capacity.py DEFAULT_ETH_RPC) with the PR's own calldata: USDC isBlacklisted(pfUSDC vault)
# and USDC paused(). Plain JSON-RPC eth_call at "latest"; nothing is signed or sent on chain.
# Usage: live-reads.sh   (prints request, raw answer and decoded value; ends "LIVE fails=N")
set -uo pipefail
export TZ=UTC
RPC=https://ethereum-rpc.publicnode.com
USDC=0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48
VAULT=0xe7a432a28b20621a70e845c7f202004cf98e7a2c
for tool in curl python3; do command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }; done
fails=0
echo "pr777 live reads - $(date -u +%FT%TZ) - $RPC"
call() { # <label> <to> <data>
  local body ans
  body=$(printf '{"jsonrpc":"2.0","id":1,"method":"eth_call","params":[{"to":"%s","data":"%s"},"latest"]}' "$2" "$3")
  echo "REQUEST $1 $body"
  ans=$(curl -sS --max-time 20 -H 'Content-Type: application/json' -d "$body" "$RPC"); echo "ANSWER  $1 $ans"
  python3 -I -c '
import json, sys
r = json.loads(sys.argv[1]).get("result")
ok = isinstance(r, str) and len(r) == 66 and int(r, 16) in (0, 1)
print("DECODED %s %s" % (sys.argv[2], ("bool=" + str(int(r, 16) == 1).lower()) if ok else "unreadable (the PR would exit 4)"))
sys.exit(0 if ok else 1)' "$ans" "$1" || fails=$((fails + 1))
}
call "isBlacklisted(vault)" "$USDC" "0xfe575a87000000000000000000000000${VAULT#0x}"
call "usdc.paused()" "$USDC" "0x5c975abb"
echo "LIVE fails=$fails"
[ "$fails" = 0 ]
