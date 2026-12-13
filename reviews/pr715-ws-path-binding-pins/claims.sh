#!/usr/bin/env bash
# Claim table for PR #715: where each implementing line sits on parent / merge / main.
# Usage: claims.sh <parent tree> <merge tree> <main tree>
# Each row is a fixed string searched with grep -nF in one file; the first match is printed
# as file:line with the tree's commit SHA, or "absent". Prints a markdown table and ends
# with "CLAIMS rows=N parent_present=P merge_present=M main_present=Q".
set -uo pipefail
[ $# -eq 3 ] || { echo "usage: $0 <parent> <merge> <main>" >&2; exit 2; }

JS=wallet-proxy/message-protocol.js
SRV=wallet-proxy/server.js
PY=python/postfiat_rpc/message_protocol.py
# claim|file|fixed string
ROWS=(
  "A path set|$SRV|const WS_UPGRADE_PATHS = new Set(['/', '/rpc', '/ws']);"
  "A raw path check before parsing/origin/caps|$SRV|WS_UPGRADE_PATHS.has(req.url.split('?', 1)[0])"
  "B JS default pin store|$JS|const defaultBindingPins = new Map();"
  "B JS pins option|$JS|bindingPins = defaultBindingPins } = {}"
  "B JS object input re-encoded (snapshot)|$JS|bindingOrBytes instanceof Uint8Array ? bindingOrBytes : encodeMessageKeyBinding(bindingOrBytes)"
  "B JS signature check (before pin)|$JS|throw new MessageProtocolError('MessageKeyBinding ML-DSA-65 signature invalid');"
  "B JS digest of canonical binding|$JS|const digest = sha256(encodeMessageKeyBinding(binding)).toString('hex');"
  "B JS rollback vs pin|$JS|if (known && binding.key_epoch < known.epoch) {"
  "B JS same-epoch conflict|$JS|if (known.digest !== digest) throw new MessageProtocolError('MessageKeyBinding key_epoch conflict');"
  "B JS pin advance|$JS|bindingPins.set(scope, { epoch: binding.key_epoch, digest });"
  "B Py default pin store|$PY|_default_binding_pins: _BindingPins = {}"
  "B Py pins keyword|$PY|binding_pins: _BindingPins | None = None,"
  "B Py signature check (before pin)|$PY|raise MessageProtocolError(\"MessageKeyBinding ML-DSA-65 signature invalid\")"
  "B Py lock around compare+advance|$PY|with _binding_pins_lock:"
  "B Py rollback vs pin|$PY|if known is not None and binding.key_epoch < known[0]:"
  "B Py same-epoch conflict|$PY|raise MessageProtocolError(\"MessageKeyBinding key_epoch conflict\")"
  "B Py pin advance|$PY|pins[scope] = (binding.key_epoch, digest)"
  "C JS default requires commitment|$JS|requireCekCommitment = true,"
  "C JS missing unless explicit legacy|$JS|if (commitment.length === 0 && requireCekCommitment !== false) {"
  "C JS present commitment length|$JS|if (commitment.length !== 0 && commitment.length !== 32) {"
  "C JS present commitment verified|$JS|if (commitment.length && !crypto.timingSafeEqual(commitment, computeCekCommitment(cek, expectedAad))) {"
  "C Py default requires commitment|$PY|require_cek_commitment: bool = True,"
  "C Py missing unless explicit legacy|$PY|if not commitment and require_cek_commitment is not False:"
  "C Py present commitment length|$PY|if commitment and len(commitment) != 32:"
  "C Py present commitment verified|$PY|if commitment and not hmac.compare_digest(commitment, compute_cek_commitment(cek, expected_aad)):"
  "D JS X-Wing width in verify|$JS|if (binding.xwing_public_key.length !== XWING_PUBKEY_BYTES) {"
  "D (context) Py X-Wing width in verify, pre-existing|$PY|if len(binding.xwing_public_key) != XWING_PUBKEY_BYTES:"
)

declare -A present=([parent]=0 [merge]=0 [main]=0)
echo "| claim | parent | merge | main |"
echo "|---|---|---|---|"
names=(parent merge main)
trees=("$1" "$2" "$3")
for i in 0 1 2; do
  sha[$i]=$(git -C "${trees[$i]}" rev-parse --short=8 HEAD) || exit 2
done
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
echo "CLAIMS rows=${#ROWS[@]} parent_present=${present[parent]} merge_present=${present[merge]} main_present=${present[main]}"
