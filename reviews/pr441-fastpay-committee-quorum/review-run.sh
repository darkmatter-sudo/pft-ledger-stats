#!/usr/bin/env bash
# Post-merge verification of postfiatorg/postfiatl1v2 PR #441 against issue #381.
# Usage: review-run.sh <postfiatl1v2 clone> <scratch dir>
#   <postfiatl1v2 clone>  any clone that has (or can fetch) the three pinned commits
#   <scratch dir>         new or empty dir for worktrees, mutant copies and npm cache
# Tests run offline: node in node:22-bookworm-slim and cargo in rust:1.95.0-bookworm,
# both with --network none. Only `npm ci` and `cargo fetch` (dependency download,
# pinned by the lockfiles) use the network. No live node, wallet, key or RPC is used.
# PR441_TARGET names the cargo target cache under ~/.cache (default pr441-target).
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC

PARENT=a97859759b6d6e52e05bf98f6d9548c5223a7376
MERGE=371d4594902bcf50e714cbf63a5f8f350506a6fe
MAIN=545b5e74c77f081a1f8c32dfad4250fdb29813d1   # postfiatorg/postfiatl1v2 main on 2026-12-13
NODE_IMG=node:22-bookworm-slim
HERE=$(cd "$(dirname "$0")" && pwd)

[ $# -eq 2 ] || { echo "usage: $0 <postfiatl1v2 clone> <scratch dir>" >&2; exit 2; }
for tool in git docker python3 sha256sum grep awk sed; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
REPO=$(cd "$1" && pwd) || exit 2
mkdir -p "$2" && SCR=$(cd "$2" && pwd) || exit 2
if [ -n "$(ls -A "$SCR")" ]; then echo "scratch dir not empty: $SCR" >&2; exit 2; fi

fails=0
check() { # <0|1> <text>
  if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi
}
step() { echo; echo "## $*  ($(date -u +%FT%TZ))"; }
node_run() { # <tree dir> <cmd...> : offline node, tree read-only at /src, 300 s limit
  local tree=$1; shift
  timeout 300 docker run --rm --network none --tmpfs /tmp --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -v "$tree:/src:ro" -v "$HERE/tests:/adv:ro" -w /src "$NODE_IMG" "$@"
}
live_nodes() { # read-only: name, state, start time of local postfiatd containers (no exec)
  docker ps -a --filter name=postfiatd --format '{{.Names}}' | sort | while read -r c; do
    docker inspect -f '{{.Name}} {{.State.Status}} {{.State.StartedAt}}' "$c"
  done
}

step "1. guard, pins"
echo "# live node containers (before): read-only docker inspect"
BEFORE=$(live_nodes); echo "${BEFORE:-<none>}"
git -C "$REPO" fetch -q origin main 2>/dev/null || true
echo "parent=$PARENT merge=$MERGE main(pinned)=$MAIN origin/main(now)=$(git -C "$REPO" rev-parse origin/main 2>/dev/null)"
git -C "$REPO" cat-file -e "$MAIN^{commit}" 2>/dev/null; check $? "pinned main $MAIN present"
git -C "$REPO" cat-file -e "$MERGE^{commit}" 2>/dev/null; check $? "merge commit $MERGE present"
[ "$(git -C "$REPO" rev-parse "$MERGE^")" = "$PARENT" ] && [ -z "$(git -C "$REPO" rev-parse -q --verify "$MERGE^2")" ]
check $? "merge commit has exactly one parent = $PARENT (squash merge of #441)"
git -C "$REPO" merge-base --is-ancestor "$MERGE" "$MAIN"; check $? "merge commit is an ancestor of main $MAIN"
git -C "$REPO" log -1 --date=iso-strict-local --format='merge: %H %cd %s' "$MERGE"
git -C "$REPO" log -1 --date=iso-strict-local --format='main:  %H %cd %s' "$MAIN"
git -C "$REPO" diff --stat "$PARENT" "$MERGE"
for t in parent:$PARENT merge:$MERGE main:$MAIN; do
  git -C "$REPO" worktree add -q --detach "$SCR/${t%%:*}" "${t#*:}" || exit 2
done

step "2. six-site table (issue #381 sites on parent / merge / main)"
"$HERE/sitetable.sh" "$SCR/parent" "$SCR/merge" "$SCR/main" | tee "$SCR/sitetable.out"
check "${PIPESTATUS[0]}" "site table: every site found on every tree"
n=$(grep -c '| parent @ .*| still-fleet |' "$SCR/sitetable.out")
[ "$n" -eq 7 ]; check $? "parent: all 7 site rows still-fleet ($n)"
for t in merge main; do
  n=$(grep -c "| $t @ .*| still-fleet |" "$SCR/sitetable.out")
  [ "$n" -eq 0 ]; check $? "$t: 0 site rows still-fleet ($n)"
done
echo "# remaining bftQuorumThreshold() call sites on main (fleet-sized ones are the documented legacy fallback only)"
grep -n 'bftQuorumThreshold(' "$SCR/main/wallet-proxy/rpc-routing.js"
n=$(grep -cE 'bftQuorumThreshold\((fleet|RPC_FLEET)\.length\)' "$SCR/main/wallet-proxy/rpc-routing.js")
[ "$n" -eq 0 ]; check $? "main: no bftQuorumThreshold(fleet.length|RPC_FLEET.length) left ($n)"

step "3. wallet-proxy dependencies (npm ci from package-lock, network) per tree"
mkdir -p "$SCR/npm-cache"
for t in parent merge main; do
  sha256sum "$SCR/$t/wallet-proxy/package-lock.json" | sed "s#$SCR/##"
  docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp -e npm_config_cache=/npmcache \
    -v "$SCR/npm-cache:/npmcache" -v "$SCR/$t/wallet-proxy:/wp" -w /wp "$NODE_IMG" \
    npm ci --ignore-scripts --no-audit --no-fund --loglevel=error >/dev/null 2>&1
  check $? "$t: npm ci"
done

step "4. PR #441 wallet-proxy tests, offline (--network none)"
WP_TESTS="test_fastpay_committee_quorum.js test_fastpay_quorum.js test_fastpay_route_warmup.js test_fastpay_certificate_finality.js test_fastpay_v3_certificate_finality.js test_fastpay_v3_held_effect_delivery.js"
for t in parent merge main; do
  pass=0; fail=0; absent=0
  for f in $WP_TESTS; do
    if [ ! -f "$SCR/$t/wallet-proxy/$f" ]; then echo "$t $f ABSENT (added by #441)"; absent=$((absent + 1)); continue; fi
    out=$(node_run "$SCR/$t" node "wallet-proxy/$f" 2>&1); rc=$?
    echo "$out" | grep -E '^(PASS|ok|FAIL)|passed|FAILED' | sed "s#^#$t $f: #"
    echo "$t $f exit=$rc"
    if [ "$rc" -eq 0 ]; then pass=$((pass + 1)); else fail=$((fail + 1)); echo "$out" | tail -20; fi
  done
  echo "WPTESTS $t files_passed=$pass files_failed=$fail absent=$absent"
  if [ "$t" != parent ]; then [ "$pass" -eq 6 ] && [ "$fail" -eq 0 ]; check $? "$t: 6/6 PR #441 wallet-proxy test files pass"; fi
done

step "5. rpc_sdk tests (cargo test -p postfiat-rpc-sdk, offline) on merge and main"
TOUCHED="fastpay_v3_cli_allows_fleet_size_different_from_committee_size fastpay_v3_cli_committee_file_pins_votes_and_acks_to_committee fastpay_v3_cli_signs_lock_bound_order_and_verifies_distinct_ack_quorum"
for t in merge main; do
  L1V2_NET=bridge L1V2_OFFLINE=false "$HERE/l1v2-cargo.sh" "$SCR/$t" "${PR441_TARGET:-pr441-target}" fetch --locked >/dev/null 2>&1
  check $? "$t: cargo fetch --locked"
  "$HERE/l1v2-cargo.sh" "$SCR/$t" "${PR441_TARGET:-pr441-target}" test -p postfiat-rpc-sdk --locked > "$SCR/cargo-$t.out" 2>&1; rc=$?
  grep -E '^test result:|^error|FAILED|panicked' "$SCR/cargo-$t.out"
  for name in $TOUCHED; do grep -E "^test .*::$name \.\.\. " "$SCR/cargo-$t.out" | sed "s#^#$t: #"; done
  ok=$(awk '/^test result:/{for(i=1;i<=NF;i++){if($i=="passed;")p+=$(i-1); if($i=="failed;")f+=$(i-1)}} END{printf "%d %d", p, f}' "$SCR/cargo-$t.out")
  echo "RSTESTS $t exit=$rc passed=${ok% *} failed=${ok#* }"
  [ "$rc" -eq 0 ] && [ "${ok#* }" -eq 0 ] && [ "${ok% *}" -gt 0 ]; check $? "$t: rpc_sdk suite exit 0, ${ok% *} passed, ${ok#* } failed"
  for name in $TOUCHED; do
    grep -qE "^test .*::$name \.\.\. ok$" "$SCR/cargo-$t.out"; check $? "$t: $name ok"
  done
done

step "6. out-of-tree adversarial tests (tests/adversarial_committee_quorum.js), offline"
sha256sum "$HERE/tests/adversarial_committee_quorum.js" | sed "s#$HERE/##"
for t in parent merge main; do
  node_run "$SCR/$t" node /adv/adversarial_committee_quorum.js /src/wallet-proxy > "$SCR/adv-$t.out" 2>&1; rc=$?
  sed "s#^#$t #" "$SCR/adv-$t.out"
  for c in C1-control-fleet-equals-committee C2-control-below-quorum; do
    grep -q "^CASE $c .* -> PASS$" "$SCR/adv-$t.out"; check $? "$t: control $c PASS"
  done
  if [ "$t" = parent ]; then
    [ "$rc" -ge 1 ] && [ "$rc" -le 100 ]; check $? "parent RED: exit $rc = number of failed expectations (assertion, not crash)"
    for c in A1-fleet6-committee4-3votes A2-fleet3-committee6-3votes A3-noncommittee-votes A3b-noncommittee-votes-at-vote-filter A5a-committee-failed-everywhere; do
      grep -q "^CASE $c .* -> FAIL$" "$SCR/adv-$t.out"; check $? "parent RED: $c fails"
    done
  else
    [ "$rc" -eq 0 ] && grep -q '^ADVERSARIAL total=11 failed=0$' "$SCR/adv-$t.out"; check $? "$t GREEN: 11/11 adversarial cases pass"
  fi
done

step "7. mutation: revert committee-quorum lines in scratch copies, then restore"
for t in merge main; do
  for m in M1:A3b-noncommittee-votes-at-vote-filter M2:A1-fleet6-committee4-3votes; do
    name=${m%%:*}; case_id=${m#*:}; mut="$SCR/mut-$t-$name"
    mkdir -p "$mut" && cp -a "$SCR/$t/wallet-proxy" "$mut/"
    python3 -B "$HERE/mutate.py" "$name" "$mut/wallet-proxy/rpc-routing.js"; check $? "$t $name applied to scratch copy"
    diff -rq --exclude=node_modules "$SCR/$t/wallet-proxy" "$mut/wallet-proxy" | sed "s#$SCR/##g"
    node_run "$mut" node /adv/adversarial_committee_quorum.js /src/wallet-proxy > "$SCR/adv-$t-$name.out" 2>&1; rc=$?
    grep -E '^CASE|^ADVERSARIAL' "$SCR/adv-$t-$name.out" | sed "s#^#$t $name #"
    [ "$rc" -ge 1 ] && grep -q "^CASE $case_id .* -> FAIL$" "$SCR/adv-$t-$name.out"
    check $? "$t $name: mutant killed ($case_id FAIL, exit $rc)"
    rm -rf "$mut"
  done
  git -C "$SCR/$t" diff --quiet HEAD && [ -z "$(git -C "$SCR/$t" status --porcelain --untracked-files=no)" ]
  check $? "$t tree restored: git diff/status clean after mutants"
  [ "$(git -C "$SCR/$t" hash-object wallet-proxy/rpc-routing.js)" = "$(git -C "$SCR/$t" rev-parse HEAD:wallet-proxy/rpc-routing.js)" ]
  check $? "$t: rpc-routing.js blob == HEAD blob"
done

step "8. guard after"
AFTER=$(live_nodes); echo "${AFTER:-<none>}"
[ "$BEFORE" = "$AFTER" ]; check $? "live node containers unchanged (same state and start time)"
for t in parent merge main; do git -C "$REPO" worktree remove --force "$SCR/$t"; done
git -C "$REPO" worktree prune

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
