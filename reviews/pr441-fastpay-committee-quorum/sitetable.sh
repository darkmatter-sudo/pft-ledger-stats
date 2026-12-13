#!/usr/bin/env bash
# Six-site table for postfiatl1v2 issue #381 on three pinned trees.
# For every site: the file:line of the fleet-based form (issue #381) and of
# the committee-based form, per tree, and a status derived from those hits:
#   still-fleet = fleet form present, committee form absent
#   fixed       = fleet form absent, committee form present
#   changed     = both present, or committee form + a residual list-based path
#   MISSING     = neither form found (counted as an error)
# Usage: sitetable.sh <parent-dir> <merge-dir> <main-dir>
# Exit: 0 table printed, every site found on every tree; 1 a site is MISSING; 2 usage.
set -euo pipefail
[ $# -eq 3 ] || { echo "usage: $0 <parent-dir> <merge-dir> <main-dir>" >&2; exit 2; }
for d in "$@"; do
  if [ ! -f "$d/wallet-proxy/rpc-routing.js" ] || [ ! -f "$d/crates/rpc_sdk/src/main.rs" ]; then
    echo "not a postfiatl1v2 tree: $d" >&2; exit 2
  fi
done
for tool in git grep awk cut; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done

JS=wallet-proxy/rpc-routing.js
RS=crates/rpc_sdk/src/main.rs
# Fields are separated by "~" (the regexes contain "|").
# id ~ issue #381 item ~ file ~ fleet-form ERE ~ committee-form ERE ~ residual ERE (optional)
# A residual hit turns "fixed" into "changed": the committee form exists but an
# older list-based path is still reachable (see README).
SITES=(
  "1~waitForFastpayConvergedGroup quorum (#381 :1491)~$JS~const quorum = bftQuorumThreshold\(fleet\.length\);~^                const quorum = committee\.quorum;~"
  "2~certificate vote quorum + membership (#381 :2174)~$JS~distinct fleet votes, need~distinct committee votes, need~"
  "3a~route warmup quorum (#381 :2480)~$JS~warmup found only \\$\{majority\.length\}/\\$\{RPC_FLEET\.length\}~converged committee validators \(need~"
  "3b~broadcast required-count default (#381 :2559)~$JS~\) \|\| bftQuorumThreshold\(RPC_FLEET\.length\);~: committee\.validator_count;~"
  "4~'exact-six replication' messages (#381 :2422/:2459)~$JS~exact-six~fleet replication continues from the|acknowledgements; fleet replication continues~"
  "5~rpc_sdk validators-file key count (#381 main.rs:1661)~$RS~validator_keys\.len\(\) != capabilities\.validator_count~committee\.validators\.len\(\) != capabilities\.validator_count~validator_keys\.len\(\) < capabilities\.quorum"
  "6~rpc_sdk response fleet_count check (#381 main.rs:1767)~$RS~response_fleet_count != Some\(capabilities\.validator_count\)~committee_validator_count_mismatch$~"
)

hits() { # <tree> <file> <regex> -> "L12,L40" or "-"
  local out
  out=$(grep -nE -- "$3" "$1/$2" | cut -d: -f1 | awk '{printf "%sL%s", (NR>1?",":""), $1}') || true
  printf '%s' "${out:--}"
}

missing=0
names=(parent merge main)
echo "| site | issue #381 item | tree @ sha | fleet form | committee form | status |"
echo "|---|---|---|---|---|---|"
for row in "${SITES[@]}"; do
  IFS='~' read -r id what file fleet_re comm_re resid_re <<<"$row"
  i=0
  for d in "$@"; do
    sha=$(git -C "$d" rev-parse --short=12 HEAD)
    f=$(hits "$d" "$file" "$fleet_re"); c=$(hits "$d" "$file" "$comm_re"); r=-
    [ -z "$resid_re" ] || r=$(hits "$d" "$file" "$resid_re")
    if [ "$f" != - ] && [ "$c" = - ]; then st=still-fleet
    elif [ "$f" = - ] && [ "$c" != - ] && [ "$r" != - ]; then st="changed (residual list path ${r/#L/$file:L})"
    elif [ "$f" = - ] && [ "$c" != - ]; then st=fixed
    elif [ "$f" != - ] && [ "$c" != - ]; then st=changed
    else st=MISSING; missing=$((missing + 1)); fi
    echo "| $id | $what | ${names[$i]} @ $sha | ${f/#L/$file:L} | ${c/#L/$file:L} | $st |"
    i=$((i + 1))
  done
done
echo "SITETABLE sites=${#SITES[@]} trees=3 missing=$missing"
[ "$missing" -eq 0 ]
