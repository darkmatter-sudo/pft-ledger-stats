#!/usr/bin/env bash
# Independent Linux review of postfiatorg/postfiatl1v2 PR #796 (DRavlic, "Take the proxy's chain height from a
# quorum of validators"): the wallet proxy keeps the last tip height of each fleet validator and picks the next
# proposer from the highest height a BFT quorum reached within PROPOSER_TIP_TTL_MS (one fresh report may lead by
# 1 block). Files: wallet-proxy/rpc-routing.js, new wallet-proxy/test_proposer_quorum.js,
# wallet-proxy/test_proposer_routing.js, docs/specs/payment-latency-v1.md.
# Usage: review-run.sh <postfiatl1v2 clone> <scratch dir>
#   <postfiatl1v2 clone>  any clone of postfiatorg/postfiatl1v2 (missing pinned commits are fetched)
#   <scratch dir>         new or empty dir; a private clone + worktrees are made there (the clone given as
#                         $1 is never modified)
# Node runs only in throwaway node:20.20.2-bookworm containers (--rm, --network none, memory-capped). Only the
# one `npm ci` of step 2 uses the network. Live postfiatd containers are not touched. Trees: base = merge base;
# head = PR head; merged = head trial-merged onto MAIN in the scratch clone (never pushed); red = base + the PR's
# new test file only. Every inserted file is removed in the last step (recorded on its own).
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N" (N counts failed CHECK lines, not failing tests;
# per-tree failures that are expected and asserted by exact match are listed in EXPECT_FAIL_<tree>).
set -uo pipefail
export TZ=UTC

BASE=f588f93ad0083a71f5216204fa72af8e2b058bc7   # merge base of the PR (card pin)
HEAD_=6f29f8f4debdabd1070aea0444a3ff56d9a6658e  # PR #796 head (card pin)
MAIN=${PR796_MAIN:-3fe5f55011e4af5ad185bbe72455d6824f6982ce}  # postfiatl1v2 main when the task was requested
IMG=node:20.20.2-bookworm
MEM=${MEM:-1536m}; CPUS=${CPUS:-2}
HERE=$(cd "$(dirname "$0")" && pwd)
W=wallet-proxy
ROUTING=$W/rpc-routing.js
NEWTEST=test_proposer_quorum.js
EDGE=review_pr796_edge.js
LOOPBACK2_FILES="test_fastpay_fence_status_budget.js test_p0_crash_and_resource_caps.js test_partitioned_admission.js test_proposer_routing.js"
# reproducible per-file failures expected per tree (see README "Findings")
EXPECT_FAIL_base=${EXPECT_FAIL_base-}
EXPECT_FAIL_head=${EXPECT_FAIL_head-}
EXPECT_FAIL_merged=${EXPECT_FAIL_merged-}
EDGE_IDS="e01 e02 e03 e04 e05 e06 e07 e08 e09 e10 e11 e12 e13 e14"
EDGE_HEAD_FAIL=${EDGE_HEAD_FAIL-e05}                 # finding F1 (duplicate fleet endpoint counted twice)
EDGE_BASE_FAIL=${EDGE_BASE_FAIL-e02 e04 e05 e07 e12 e13}  # base has no quorum (single latest tip)
MUTANT_TESTS="$NEWTEST test_proposer_routing.js"
EQUIVALENT_MUTANTS=${EQUIVALENT_MUTANTS-M05}         # cannot change the choice (README "Mutants")
# wall-clock assertions that fail on a loaded host (seen in the PR #795 review on this host); step 3 per-file retries
TIMING_FLAKES=${TIMING_FLAKES-test_fastpay_certificate_finality.js test_fastpay_committee_quorum.js test_fastpay_hot_path.js test_fastpay_instant_push.js test_navswap_adapter.js test_read_replica_routing.js test_rpc_connection_lifecycle.js test_wallet_upstream_concurrency.js}
OFFICIAL_TRIES=${OFFICIAL_TRIES:-6}
FLAKE_RETRIES=${FLAKE_RETRIES:-3}
CLASSIFY_RUNS=${CLASSIFY_RUNS:-5}
CLASSIFY_EXTRA=${CLASSIFY_EXTRA-}   # dry runs only: extra files pushed through step 4 (empty in recorded runs; printed)

[ $# -eq 2 ] || { echo "usage: $0 <postfiatl1v2 clone> <scratch dir>" >&2; exit 2; }
for tool in git docker python3 sha256sum grep awk sed sort wc; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
REPO=$(cd "$1" && pwd) || exit 2
mkdir -p "$2" && SCR=$(cd "$2" && pwd) || exit 2
[ -z "$(ls -A "$SCR")" ] || { echo "scratch dir not empty" >&2; exit 2; }
SRC=$SCR/src; OUT=$SCR/out; T=$SCR/trees
mkdir -p "$OUT" "$T"

fails=0
check() { # <0|1> <text>
  if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi
}
step() { echo; echo "## $*  ($(date -u +%FT%TZ))"; }
node_c() { # <tree dir> <args...> : run in the pinned image, offline, tree at /src (cwd = repo root, like run_tests.js)
  local dir=$1; shift
  docker run --rm --network none --cpus "$CPUS" --memory "$MEM" --memory-swap "$MEM" --pids-limit 512 \
    --user "$(id -u):$(id -g)" -e HOME=/tmp -e CI=true -v "$dir:/src" -w /src "$IMG" "$@"
}
firstfail() { # <file> : first assertion/error line of a failed test output
  grep -E -m 2 'AssertionError|Error:|actual:|expected:|message:' "$1" | sed 's/^ */  | /' | cut -c1-220
}
suite() { # <tree> : every wallet-proxy/test_*.js on its own (as run_tests.js does), failures retried
  local tree=$1 dir=$T/$1 f rc rc2 r tries n=0 bad="" ; local log=$OUT/suite-$tree
  mkdir -p "$log"
  for f in $(cd "$dir/$W" && find . -maxdepth 1 -name 'test_*.js' -printf '%f\n' | LC_ALL=C sort); do
    n=$((n + 1))
    node_c "$dir" timeout 120 node "$W/$f" >"$log/$f.out" 2>&1; rc=$?
    if [ $rc -ne 0 ]; then
      echo "$f" >>"$OUT/firstfail-$tree"
      tries=1; [[ " $TIMING_FLAKES " == *" $f "* ]] && tries=$FLAKE_RETRIES
      for r in $(seq 1 "$tries"); do
        node_c "$dir" timeout 120 node "$W/$f" >"$log/$f.retry$r.out" 2>&1; rc2=$?
        [ $rc2 -eq 0 ] && break
      done
      echo "SUITE $tree rc=$rc retry_rc=$rc2 retries=$r $f"
      firstfail "$log/$f.out"
      if [ $rc2 -ne 0 ]; then bad="$bad $f"; else echo "SUITE $tree FLAKE $f (failed, passed on retry $r)"; fi
    else
      echo "SUITE $tree rc=0 $f"
    fi
  done
  touch "$OUT/firstfail-$tree"
  bad=$(echo "$bad" | xargs -n1 2>/dev/null | sort | xargs)
  local nbad; nbad=$(echo "$bad" | wc -w)
  echo "SUITE_TOTAL $tree files=$n pass=$((n - nbad)) fail=$nbad failing=[${bad}]"
  local want_var=EXPECT_FAIL_$tree; local want; want=$(echo "${!want_var}" | xargs -n1 2>/dev/null | sort | xargs)
  [ "$bad" = "$want" ]; check $? "$tree: reproducible per-file failures = [${want}] (got [${bad}])"
  for f in $LOOPBACK2_FILES; do
    [ -f "$dir/$W/$f" ] || continue
    [[ " $bad " != *" $f "* ]]; check $? "$tree: 127.0.0.2 file $f passes on Linux"
  done
}

official() { # <tree> : wallet-proxy/run_tests.js (stops at the first failing file), up to $OFFICIAL_TRIES attempts.
  # Every attempt prints rc, the failing file and its first error line. A stop on a file the PR does not change is
  # retried (rule, not a hand list: those files are identical in base and head) and that file goes through step 4.
  # A stop on a PR-changed file ends the loop (FAIL).
  local tree=$1 i rc ff msg
  for i in $(seq 1 "$OFFICIAL_TRIES"); do
    node_c "$T/$tree" node "$W/run_tests.js" >"$OUT/run-tests-$tree-$i.out" 2>&1; rc=$?
    ff=$(grep -o -m1 '[a-z_0-9]*\.js failed with status [0-9]*' "$OUT/run-tests-$tree-$i.out" | cut -d' ' -f1)
    msg=$(grep -E -m1 'AssertionError|^Error|ECONNRESET' "$OUT/run-tests-$tree-$i.out" | cut -c1-200)
    [ $rc -ne 0 ] && grep -E -m3 '^ *at main .*test_|^[0-9]+ !== [0-9]+|actual:|expected:' "$OUT/run-tests-$tree-$i.out" | sed "s/^ */OFFICIAL $tree try $i | /" | cut -c1-220
    echo "OFFICIAL $tree try $i rc=$rc pass_lines=$(grep -c '^PASS test_' "$OUT/run-tests-$tree-$i.out") failing=[${ff}] ${msg:+:: $msg}"
    grep -m1 'regression suite passed' "$OUT/run-tests-$tree-$i.out" | sed "s/^/OFFICIAL $tree /"
    [ $rc -eq 0 ] && return 0
    if [ -n "$ff" ] && [ -z "$(git -C "$SRC" diff --name-only "$BASE" "$HEAD_" -- "$W/$ff")" ]; then
      echo "$ff" >>"$OUT/firstfail-$tree"   # classified in step 4 like a per-file first-try failure
      echo "OFFICIAL $tree RETRY try $i stopped on $ff, a file the PR does not change (classified in step 4); retrying"
    else
      return 1
    fi
  done
  return 1
}

step "1. pins, diff, versions"
for c in "$BASE" "$HEAD_" "$MAIN"; do
  git -C "$REPO" cat-file -e "$c^{commit}" 2>/dev/null ||
    git -C "$REPO" fetch -q origin "$c" "pull/796/head" 2>/dev/null || git -C "$REPO" fetch -q origin
done
git clone -q --no-local "$REPO" "$SRC" 2>/dev/null || git clone -q "$REPO" "$SRC"
for c in "$BASE" "$HEAD_" "$MAIN"; do git -C "$SRC" cat-file -e "$c^{commit}" 2>/dev/null || git -C "$SRC" fetch -q "$REPO" "$c"; done
echo "base   $BASE"; echo "head   $HEAD_"; echo "main   $MAIN (trial merge target)"
mb=$(git -C "$SRC" merge-base "$MAIN" "$HEAD_")
echo "merge-base(main, head) = $mb"
[ "$mb" = "$BASE" ]; check $? "merge base of head and main = $BASE"
nowhead=$(git ls-remote https://github.com/postfiatorg/postfiatl1v2.git refs/pull/796/head | awk '{print $1}')
echo "PR head now: ${nowhead:-unknown}; moved since the card: $([ "$nowhead" = "$HEAD_" ] && echo no || echo "yes")"
nowmain=$(git ls-remote https://github.com/postfiatorg/postfiatl1v2.git refs/heads/main | awk '{print $1}')
echo "main now: ${nowmain:-unknown}"
if [ -n "$nowmain" ] && [ "$nowmain" != "$MAIN" ]; then
  git -C "$SRC" cat-file -e "$nowmain^{commit}" 2>/dev/null || git -C "$SRC" fetch -q https://github.com/postfiatorg/postfiatl1v2.git main 2>/dev/null
  echo "main moved $MAIN -> $nowmain; $W files changed in between: $(git -C "$SRC" diff --name-only "$MAIN" "$nowmain" -- $W 2>/dev/null | wc -l)"
fi
echo "PR commits (UTC):"
TZ=UTC git -C "$SRC" log --reverse --date=iso-strict-local --format='  %H %ad %an %s' "$BASE..$HEAD_"
git -C "$SRC" diff --stat "$BASE" "$HEAD_" | sed 's/^/  /'
nf=$(git -C "$SRC" diff --name-only "$BASE" "$HEAD_" | wc -l)
[ "$nf" -eq 4 ]; check $? "PR diff touches 4 files (got $nf)"
docker image inspect "$IMG" >/dev/null 2>&1 || { echo "image $IMG missing (pull it first)"; exit 2; }
echo "image $IMG digest $(docker image inspect "$IMG" --format '{{index .RepoDigests 0}}') id $(docker image inspect "$IMG" --format '{{.Id}}')"
echo "node $(docker run --rm --network none "$IMG" node -v) npm $(docker run --rm --network none "$IMG" npm -v)"
echo "limits: --memory $MEM --memory-swap $MEM --cpus $CPUS --pids-limit 512 --network none (tests)"
echo "loopback inside the test container: $(docker run --rm --network none "$IMG" node -e "const n=require('net');const s=n.createServer().listen(0,'127.0.0.2',()=>{console.log('bind 127.0.0.2 ok port',s.address().port>0);s.close()}).on('error',e=>console.log('bind 127.0.0.2 error',e.code))")"
echo "review scripts: $(cd "$HERE" && sha256sum review-run.sh mutants.py "tests/$EDGE" | awk '{printf "%s %s; ", $2, $1}')"

step "2. trees and dependencies"
git -C "$SRC" worktree add -q --detach "$T/base" "$BASE"
git -C "$SRC" worktree add -q --detach "$T/head" "$HEAD_"
git -C "$SRC" worktree add -q --detach "$T/red" "$BASE"
git -C "$SRC" worktree add -q --detach "$T/merged" "$MAIN"
git -C "$T/merged" -c user.name=review -c user.email=review@invalid merge -q --no-ff --no-edit "$HEAD_"; rc=$?
check $rc "trial merge of head onto main $MAIN is clean"
echo "merged tree = $(git -C "$T/merged" rev-parse HEAD) (local only, parents: $(git -C "$T/merged" log -1 --format=%P))"
git -C "$T/red" show "$HEAD_:$W/$NEWTEST" >"$T/red/$W/$NEWTEST"
echo "red tree = base + $W/$NEWTEST from head; status:"; git -C "$T/red" status --porcelain | sed 's/^/  /'
locks=$(for t in base head merged red; do git -C "$T/$t" rev-parse "HEAD:$W/package-lock.json"; done | sort -u | wc -l)
[ "$locks" -eq 1 ]; check $? "wallet-proxy/package-lock.json identical in base/head/merged/red ($(git -C "$T/head" rev-parse "HEAD:$W/package-lock.json"))"
mkdir -p "$OUT/deps"; cp "$T/head/$W/package.json" "$T/head/$W/package-lock.json" "$OUT/deps/"
docker run --rm --network bridge --memory "$MEM" --user "$(id -u):$(id -g)" -e HOME=/tmp -v "$OUT/deps:/d" -w /d "$IMG" \
  npm ci --ignore-scripts --no-audit --no-fund >"$OUT/npm-ci.out" 2>&1; rc=$?
tail -3 "$OUT/npm-ci.out" | sed 's/^/  npm | /'
check $rc "npm ci --ignore-scripts (the only networked step)"
for t in base head red merged; do
  cp -a "$OUT/deps/node_modules" "$T/$t/$W/"
  git -C "$T/$t" check-ignore -q "$W/node_modules"; check $? "$t: $W/node_modules is git-ignored"
done

step "3. full wallet-proxy suite per file, then node run_tests.js, at base, head, trial merge"
for t in base head merged; do
  suite "$t"
  official "$t"; check $? "node $W/run_tests.js at $t rc=0 (timing flakes retried, max $OFFICIAL_TRIES tries)"
done

step "4. single-tree failures: every file with a first-try failure on any tree, $CLASSIFY_RUNS runs alone on base, head and merged"
for t in base head merged; do echo "first-try failures $t: [$(xargs <"$OUT/firstfail-$t")]"; done
echo "CLASSIFY_EXTRA=[$CLASSIFY_EXTRA]"
single=$( { cat "$OUT/firstfail-base" "$OUT/firstfail-head" "$OUT/firstfail-merged"; echo "$CLASSIFY_EXTRA" | xargs -n1; } | awk NF | sort -u | xargs)
echo "files to classify: [$single]"
declare -A cls
for f in $single; do
  for t in base head merged; do
    [ -f "$T/$t/$W/$f" ] || { echo "CLASSIFY $f $t absent"; cls[$t]=na; continue; }
    k=0
    for i in $(seq 1 "$CLASSIFY_RUNS"); do
      node_c "$T/$t" timeout 120 node "$W/$f" >"$OUT/classify-$t-$f-$i.out" 2>&1 || { k=$((k + 1)); firstfail "$OUT/classify-$t-$f-$i.out" | head -1; }
    done
    echo "CLASSIFY $f $t failed $k/$CLASSIFY_RUNS"
    cls[$t]=$k
  done
  touched=$(git -C "$SRC" diff --name-only "$BASE" "$HEAD_" -- "$W/$f" | wc -l)
  if [ "${cls[head]}" != na ] && [ "${cls[head]}" -gt 0 ] && [ "${cls[base]}" != na ] && [ "${cls[base]}" -eq 0 ] && [ "$touched" -eq 1 ]; then
    v="PR-caused (file changed by the PR, fails only at head)"
  elif [ "$touched" -eq 0 ]; then
    v="pre-existing/timing (file not changed by the PR)"
  else
    v="changed by the PR, no head-only failure in $CLASSIFY_RUNS runs -> timing"
  fi
  echo "CLASSIFY_RESULT $f base=${cls[base]}/$CLASSIFY_RUNS head=${cls[head]}/$CLASSIFY_RUNS merged=${cls[merged]}/$CLASSIFY_RUNS touched_by_pr=$touched -> $v"
  [[ "$v" != PR-caused* ]]; check $? "$f: not a PR-caused failure"
  cls=()
done

step "5. red/green: the PR's $NEWTEST"
for t in red head merged; do
  node_c "$T/$t" timeout 120 node "$W/$NEWTEST" >"$OUT/rg-$t.out" 2>&1; rc=$?
  echo "REDGREEN $t rc=$rc pass_lines=$(grep -c '^PASS ' "$OUT/rg-$t.out")"
  grep -E '^PASS |AssertionError|actual:|expected:|operator:' "$OUT/rg-$t.out" | sed "s/^/  $t | /"
  if [ "$t" = red ]; then [ $rc -ne 0 ] && grep -q 'AssertionError' "$OUT/rg-$t.out"; check $? "red (base + PR test only) fails on an assertion (rc=$rc)"
  else [ $rc -eq 0 ] && [ "$(grep -c '^PASS ' "$OUT/rg-$t.out")" -eq 6 ]; check $? "$t passes (rc=$rc, 6 PASS lines)"; fi
done

step "6. review-only edge cases at head and base ($EDGE)"
for t in head base; do
  cp "$HERE/tests/$EDGE" "$T/$t/$W/$EDGE"
  echo "inserted: $t $(git -C "$T/$t" status --porcelain | tr '\n' ' ')"
  node_c "$T/$t" timeout 300 node "$W/$EDGE" >"$OUT/edge-$t.out" 2>&1; rc=$?
  sed "s/^/EDGE $t /" "$OUT/edge-$t.out" | grep -E '^EDGE [a-z]+ (CASE|EDGE_SUMMARY)'
  echo "EDGE $t exit=$rc"
  got=$(sed -n -E 's/^CASE (e[0-9]+) (PASS|FAIL) .*/\1 \2/p' "$OUT/edge-$t.out")
  [ "$(echo "$got" | awk 'NF' | wc -l)" -eq "$(echo "$EDGE_IDS" | wc -w)" ]; check $? "$t: all $(echo "$EDGE_IDS" | wc -w) edge cases reported"
  failed=$(echo "$got" | awk '$2=="FAIL"{print $1}' | xargs)
  want_var=EDGE_$(echo "$t" | tr '[:lower:]' '[:upper:]')_FAIL
  [ "$failed" = "${!want_var}" ]; check $? "$t: failing edge cases = [${!want_var}] (got [$failed])"
done

step "7. mutants of $ROUTING at head (each applied alone, then restored)"
orig=$(git -C "$T/head" rev-parse "HEAD:$ROUTING")
for m in $(python3 -I "$HERE/mutants.py" list | awk '{print $1}'); do
  python3 -I "$HERE/mutants.py" apply "$m" "$T/head/$ROUTING"; rc=$?
  check $rc "$m applied exactly once"
  git -C "$T/head" diff --stat -- "$ROUTING" | sed "s/^/MUTANT $m stat /"
  killers=""
  for tf in $MUTANT_TESTS; do
    node_c "$T/head" timeout 120 node "$W/$tf" >"$OUT/$m-$tf.out" 2>&1; rc=$?
    echo "MUTANT $m test $tf rc=$rc"
    [ $rc -ne 0 ] && firstfail "$OUT/$m-$tf.out" | sed "s/^/MUTANT $m kill $tf/"
    [ $rc -ne 0 ] && killers="$killers $tf"
  done
  node_c "$T/head" timeout 300 node "$W/$EDGE" >"$OUT/$m-edge.out" 2>&1
  ek=$(sed -n -E 's/^CASE (e[0-9]+) FAIL .*/\1/p' "$OUT/$m-edge.out" | { if [ -n "$EDGE_HEAD_FAIL" ]; then grep -v -x -F "$(echo "$EDGE_HEAD_FAIL" | tr ' ' '\n')"; else cat; fi; } | xargs)
  for e in $ek; do grep -E "^CASE $e FAIL" "$OUT/$m-edge.out" | sed "s/^/MUTANT $m edge /" | cut -c1-260; done
  st=$([ -n "$killers$ek" ] && echo KILLED || echo SURVIVED)
  echo "MUTANT_RESULT $m $st pr_tests=[$(echo "$killers" | xargs)] edge=[$ek]"
  if [[ " $EQUIVALENT_MUTANTS " == *" $m "* ]]; then [ "$st" = SURVIVED ]; check $? "$m survives (equivalent, README)"
  else [ "$st" = KILLED ]; check $? "$m killed"; fi
  git -C "$T/head" checkout -q -- "$ROUTING"
  [ "$(git -C "$T/head" hash-object "$ROUTING")" = "$orig" ]; check $? "$m restored (blob $orig)"
done

step "8. revert: remove every inserted review file, worktrees back to their commits"
for t in head base; do echo "before: $t $(git -C "$T/$t" status --porcelain | tr '\n' ' ')"; rm -f "$T/$t/$W/$EDGE"; done
echo "before: red $(git -C "$T/red" status --porcelain | tr '\n' ' ')"; rm -f "$T/red/$W/$NEWTEST"
for t in base head red; do
  s=$(git -C "$T/$t" status --porcelain); d=$(git -C "$T/$t" diff HEAD | wc -l)
  echo "after:  $t status_lines=$(echo -n "$s" | grep -c .) diff_lines=$d HEAD=$(git -C "$T/$t" rev-parse HEAD)"
  [ -z "$s" ] && [ "$d" -eq 0 ]; check $? "$t clean after revert"
done
s=$(git -C "$T/merged" status --porcelain); check "$([ -z "$s" ] && echo 0 || echo 1)" "merged clean (trial merge commit is local only, never pushed)"

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
