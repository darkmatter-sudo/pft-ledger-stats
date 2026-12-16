#!/usr/bin/env bash
# The two keyless, finalized Solana mainnet reads of PR #757's example stake account, exactly as the PR
# description replays them: getBalance, then getAccountInfo jsonParsed. Each raw response body is saved
# verbatim with its HTTP status; nothing else is fetched. review-run.sh step 3 recomputes from these files
# offline, so later reruns (and the fresh-clone check) do not query Solana again.
# Usage: solana-reads.sh <out dir>   (writes getBalance.json, getAccountInfo.json, reads.txt)
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8
ADDR=2oZ8LtZeDqRfr4f1L9BTxPP25bEXzZSVnmsZ68szqa51
RPC=https://api.mainnet-beta.solana.com
OUT=${1:?usage: solana-reads.sh <out dir>}
command -v curl >/dev/null || { echo "missing tool: curl" >&2; exit 2; }
mkdir -p "$OUT" || exit 2
fails=0
read_one() { # <name> <json-rpc body>
  local code
  echo "READ $1 $(date -u +%FT%TZ) POST $RPC $2"
  code=$(curl -s --max-time 20 -o "$OUT/$1.json" -w '%{http_code}' "$RPC" -H 'Content-Type: application/json' -d "$2")
  echo "READ $1 http=$code bytes=$(wc -c < "$OUT/$1.json") sha256=$(sha256sum < "$OUT/$1.json" | cut -c1-64)"
  [ "$code" = 200 ] || fails=$((fails + 1))
}
{
  read_one getBalance '{"jsonrpc":"2.0","id":1,"method":"getBalance","params":["'$ADDR'",{"commitment":"finalized"}]}'
  read_one getAccountInfo '{"jsonrpc":"2.0","id":1,"method":"getAccountInfo","params":["'$ADDR'",{"encoding":"jsonParsed","commitment":"finalized"}]}'
  echo "READS 2 fails=$fails"
} | tee "$OUT/reads.txt"
[ "$fails" = 0 ]
