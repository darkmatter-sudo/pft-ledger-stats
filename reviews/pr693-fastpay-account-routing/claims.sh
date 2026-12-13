#!/usr/bin/env bash
# Claim table for PR #693: where each relevant line sits on merge-base / head / main.
# Usage: claims.sh <merge-base tree> <head tree> <main tree>
# Each row is a fixed string searched with grep -nF in one file; the first match is printed as
# <tree sha>:file:line, or "absent". Prints a markdown table and ends with
# "CLAIMS rows=N base_present=B head_present=H main_present=M".
set -uo pipefail
[ $# -eq 3 ] || { echo "usage: $0 <merge-base> <head> <main>" >&2; exit 2; }

R=wallet-proxy/rpc-routing.js
T=wallet-proxy/test_read_replica_routing.js
N=crates/node/src/fastpay_recovery_node.rs
Q=crates/node/src/lifecycle_queries.rs
X=crates/execution/src/owned_transfer.rs
# claim|file|fixed string
ROWS=(
  "1 old set: account is a replica method (removed by the PR)|$R|'account', 'account_assets', 'account_bridge_holds', 'account_escrows',"
  "1 new set: account dropped, reason comment|$R|block height. Keep account and owned_objects on the validator fleet"
  "1 new set first line (no account, no owned_objects)|$R|        'account_assets', 'account_bridge_holds', 'account_escrows',"
  "2 resolveRpcTarget/majority gate: replica only for set members|$R|if (READ_REPLICAS.length === 0 || !REPLICA_READ_METHODS.has(method)) return null;"
  "2 rpcForwardLine: replica preferredEndpoint used only for set members|$R|if (REPLICA_READ_METHODS.has(request?.method)) {"
  "3 subscription snapshot: account via readFleetRpcMajority|$R|? readFleetRpcMajority('account', { address })"
  "3 subscription snapshot: owned_objects via readFleetRpcMajority|$R|? readFleetRpcMajority('owned_objects', {"
  "R residual: include_assets reads account_assets (still a replica method)|$R|? readFleetRpcMajority('account_assets', { account: address })"
  "R residual: issued FastPay unwrap touches the recipient trustline|$N|.trustline_for_account_asset(&certificate.order.to_address, &certificate.order.asset)"
  "R issued-asset unwrap only on new-devnet-accounts builds with everyday-key owners|$X|if !cfg!(feature = \"new-devnet-accounts\") || ledger.everyday_key_owners.is_none() || height.is_none() {"
  "R account_assets reads the FastPay view (read_fastpay_ledger 3 lines below)|$Q|let limit = bounded_read_query_limit(options.limit, \"account_assets\")?;"
  "R non-transactional storage: FastPay view = stored ledger|$N|return store.read_ledger().map(std::sync::Arc::new);"
  "R non-transactional storage: FastPay apply writes the stored ledger|$N|if state.cache_key.is_none() && !store.transactional_storage_active()? {"
  "T new test: direct account target must be a validator|$T|const accountTarget = await routing.resolveRpcTarget('account');"
  "T new test: direct owned_objects target must be a validator|$T|const ownedTarget = await routing.resolveRpcTarget('owned_objects');"
  "T new test: replica request count unchanged by these reads|$T|assert.strictEqual(replica0.requests.length + replica1.requests.length, before);"
  "T unchanged: replica count before writes|$T|const replicaCountBeforeWrites = replica0.requests.length + replica1.requests.length;"
)

declare -A present=([base]=0 [head]=0 [main]=0)
names=(base head main)
trees=("$1" "$2" "$3")
for i in 0 1 2; do
  sha[i]=$(git -C "${trees[$i]}" rev-parse --short=8 HEAD) || exit 2
done
echo "| claim | merge-base ${sha[0]} | head ${sha[1]} | main ${sha[2]} |"
echo "|---|---|---|---|"
for row in "${ROWS[@]}"; do
  IFS='|' read -r claim file text <<<"$row"
  line="| $claim |"
  for i in 0 1 2; do
    n=$(grep -nF -- "$text" "${trees[$i]}/$file" | head -1 | cut -d: -f1)
    if [ -n "$n" ]; then
      line="$line ${sha[$i]}:$file:$n |"; present[${names[$i]}]=$((present[${names[$i]}] + 1))
    else
      line="$line absent |"
    fi
  done
  echo "$line"
done
echo "CLAIMS rows=${#ROWS[@]} base_present=${present[base]} head_present=${present[head]} main_present=${present[main]}"
