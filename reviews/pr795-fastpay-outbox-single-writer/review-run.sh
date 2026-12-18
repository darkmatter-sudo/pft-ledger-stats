#!/usr/bin/env bash
# Independent Linux review of postfiatorg/postfiatl1v2 PR #795 (DRavlic, "Let only one process write a
# FastPay outbox file"): exclusive <outbox>.lock with pid/host/token, heartbeat, stale takeover, lock check
# before every write (wallet-proxy/fastpay-certificate-outbox.js, wallet-proxy/server.js, test changes).
# Usage: review-run.sh <postfiatl1v2 clone> <scratch dir>
#   <postfiatl1v2 clone>  any clone of postfiatorg/postfiatl1v2 (missing pinned commits are fetched)
#   <scratch dir>         new or empty dir; a private clone + worktrees are made there (the clone given as
#                         $1 is never modified)
# Node runs only in throwaway node:20.20.2-bookworm containers (the CI's Node version; --rm, --network
# none, memory-capped). Only the one `npm ci` of step 2 uses the network. Live postfiatd containers are
# not touched. Trees: base = merge base; head = PR head; merged = head trial-merged onto MAIN in the scratch
# clone (never pushed); red = base + the PR's new test file only; headfix = head + the 1-line review fix
# for test_fastpay_certificate_outbox.js (step 5). Every inserted file is removed in the last step.
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC

BASE=dcbd7e583e02e30a4a2ac3398044efe25e03f71e   # merge base of the PR
HEAD_=37a555078f1e5e664009e05a18520510f5caf7c1  # PR #795 head (card pin)
MAIN=${PR795_MAIN:-a19845d0dd6a717cf1179371b13ccce65f52eb0d}  # postfiatl1v2 main when the task was requested
IMG=node:20.20.2-bookworm
MEM=${MEM:-1536m}; CPUS=${CPUS:-2}
HERE=$(cd "$(dirname "$0")" && pwd)
W=wallet-proxy
OUTBOX=$W/fastpay-certificate-outbox.js
NEWTEST=test_fastpay_outbox_single_writer.js
EDGE=review_pr795_edge.js
# reproducible per-file failures expected per tree (see README "Findings")
EXPECT_FAIL_base=${EXPECT_FAIL_base-}
EXPECT_FAIL_head=${EXPECT_FAIL_head-test_fastpay_certificate_outbox.js}
EXPECT_FAIL_merged=${EXPECT_FAIL_merged-test_fastpay_certificate_outbox.js}
EXPECT_FAIL_headfix=${EXPECT_FAIL_headfix-}
EDGE_IDS="e01 e02 e03 e04 e05 e06 e07 e08 e09 e10 e11 e12 e13 e14 e15 e16 e17 e18 e19 e20"
EDGE_BASE_PASS=${EDGE_BASE_PASS-}   # edge cases expected to pass on base (no lock there)
MUTANT_TESTS="$NEWTEST test_fastpay_wal.js test_fastpay_durable.js"
# wall-clock assertions that fail on a loaded 4-CPU host (README "Timing flakes", logs/03): the 6 files flake-classify.sh
# lists (>= 1 BASE failure in the per-file stress), test_rpc_connection_lifecycle.js (base failure inside run_tests.js A/B)
# and test_wallet_upstream_concurrency.js (not touched by the PR; 4200 ms burst budget, base reached 4031 ms).
# run_tests.js attempts that stop on one of these are logged and retried
TIMING_FLAKES=${TIMING_FLAKES-test_fastpay_certificate_finality.js test_fastpay_committee_quorum.js test_fastpay_hot_path.js test_fastpay_instant_push.js test_navswap_adapter.js test_read_replica_routing.js test_rpc_connection_lifecycle.js test_wallet_upstream_concurrency.js}
OFFICIAL_TRIES=${OFFICIAL_TRIES:-6}   # run_tests.js attempts (a full run stopped on a timing file in 10 of 16 A/B runs)
FLAKE_RETRIES=${FLAKE_RETRIES:-3}     # per-file retries for TIMING_FLAKES files in suite(); other files are retried once

[ $# -eq 2 ] || { echo "usage: $0 <postfiatl1v2 clone> <scratch dir>" >&2; exit 2; }
for tool in git docker python3 sha256sum grep awk sed sort wc cmp; do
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
suite() { # <tree> : every wallet-proxy/test_*.js on its own (as run_tests.js does), failures retried once
  # (up to $FLAKE_RETRIES times for $TIMING_FLAKES files)
  local tree=$1 dir=$T/$1 f rc rc2 r tries n=0 bad="" ; local log=$OUT/suite-$tree
  mkdir -p "$log"
  for f in $(cd "$dir/$W" && find . -maxdepth 1 -name 'test_*.js' -printf '%f\n' | LC_ALL=C sort); do
    n=$((n + 1))
    node_c "$dir" timeout 120 node "$W/$f" >"$log/$f.out" 2>&1; rc=$?
    if [ $rc -ne 0 ]; then
      tries=1; [[ " $TIMING_FLAKES " == *" $f "* ]] && tries=$FLAKE_RETRIES
      for r in $(seq 1 "$tries"); do
        node_c "$dir" timeout 120 node "$W/$f" >"$log/$f.retry$r.out" 2>&1; rc2=$?
        [ $rc2 -eq 0 ] && break
      done
      echo "SUITE $tree rc=$rc retry_rc=$rc2 retries=$r $f"
      sed -n '1,400p' "$log/$f.out" | grep -E -m 3 'Error|held by|assert' | sed "s/^/  | /"
      if [ $rc2 -ne 0 ]; then bad="$bad $f"; else echo "SUITE $tree FLAKE $f (failed, passed on retry $r)"; fi
    else
      echo "SUITE $tree rc=0 $f"
    fi
  done
  bad=$(echo "$bad" | xargs -n1 2>/dev/null | sort | xargs)
  local nbad; nbad=$(echo "$bad" | wc -w)
  echo "SUITE_TOTAL $tree files=$n pass=$((n - nbad)) fail=$nbad failing=[${bad}]"
  local want_var=EXPECT_FAIL_$tree; local want; want=$(echo "${!want_var}" | xargs -n1 2>/dev/null | sort | xargs)
  [ "$bad" = "$want" ]; check $? "$tree: reproducible per-file failures = [${want}] (got [${bad}])"
}

official() { # <tree> <expect: pass|lockstop> : wallet-proxy/run_tests.js (stops at the first failing file), up to
  # $OFFICIAL_TRIES attempts. Every attempt prints its rc, the failing file and its assertion/error line. An attempt that
  # stops on a file in $TIMING_FLAKES (wall-clock budgets, see README "Timing flakes") is a FLAKE and retried;
  # any other stop ends the loop. Returns 0 when an attempt meets <expect>.
  local tree=$1 want=$2 i rc ff msg
  for i in $(seq 1 "$OFFICIAL_TRIES"); do
    node_c "$T/$tree" node "$W/run_tests.js" >"$OUT/npm-test-$tree-$i.out" 2>&1; rc=$?
    ff=$(grep -o -m1 '[a-z_0-9]*\.js failed with status [0-9]*' "$OUT/npm-test-$tree-$i.out" | cut -d' ' -f1)
    msg=$(grep -E -m1 'AssertionError|held by another writer|^Error' "$OUT/npm-test-$tree-$i.out" | cut -c1-200)
    echo "OFFICIAL $tree try $i rc=$rc pass_lines=$(grep -c '^PASS ' "$OUT/npm-test-$tree-$i.out") failing=[${ff}] ${msg:+:: $msg}"
    if [ "$want" = pass ] && [ $rc -eq 0 ]; then return 0; fi
    if [ "$want" = lockstop ] && [ $rc -ne 0 ] && grep -q 'held by another writer' "$OUT/npm-test-$tree-$i.out"; then return 0; fi
    if [ $rc -ne 0 ] && [ -n "$ff" ] && [[ " $TIMING_FLAKES " == *" $ff "* ]]; then
      echo "OFFICIAL $tree FLAKE try $i stopped on timing test $ff (TIMING_FLAKES list); retrying"
    else
      return 1
    fi
  done
  return 1
}

step "1. pins, diff, versions"
for c in "$BASE" "$HEAD_" "$MAIN"; do
  git -C "$REPO" cat-file -e "$c^{commit}" 2>/dev/null ||
    git -C "$REPO" fetch -q origin "$c" "pull/795/head" 2>/dev/null || git -C "$REPO" fetch -q origin
done
git clone -q --no-local "$REPO" "$SRC" 2>/dev/null || git clone -q "$REPO" "$SRC"
for c in "$BASE" "$HEAD_" "$MAIN"; do git -C "$SRC" cat-file -e "$c^{commit}" 2>/dev/null || git -C "$SRC" fetch -q "$REPO" "$c"; done
echo "base   $BASE"; echo "head   $HEAD_"; echo "main   $MAIN (trial merge target)"
mb=$(git -C "$SRC" merge-base "$MAIN" "$HEAD_")
echo "merge-base(main, head) = $mb"
[ "$mb" = "$BASE" ]; check $? "merge base of head and main = $BASE"
echo "remote now: $(git ls-remote "https://github.com/postfiatorg/postfiatl1v2.git" refs/pull/795/head refs/heads/main 2>&1 | tr '\n' ' ')"
nowhead=$(git ls-remote https://github.com/postfiatorg/postfiatl1v2.git refs/pull/795/head | awk '{print $1}')
echo "PR head moved since the card: $([ "$nowhead" = "$HEAD_" ] && echo no || echo "yes -> $nowhead")"
nowmain=$(git ls-remote https://github.com/postfiatorg/postfiatl1v2.git refs/heads/main | awk '{print $1}')
if [ -n "$nowmain" ] && [ "$nowmain" != "$MAIN" ]; then
  git -C "$SRC" cat-file -e "$nowmain^{commit}" 2>/dev/null || git -C "$SRC" fetch -q https://github.com/postfiatorg/postfiatl1v2.git main 2>/dev/null
  echo "main moved $MAIN -> $nowmain; wallet-proxy files changed in between: $(git -C "$SRC" diff --name-only "$MAIN" "$nowmain" -- $W | wc -l)"
fi
echo "PR commits (UTC):"
git -C "$SRC" log --reverse --date=iso-strict-local --format='  %H %ad %an %s' "$BASE..$HEAD_"
git -C "$SRC" diff --stat "$BASE" "$HEAD_" | sed 's/^/  /'
nf=$(git -C "$SRC" diff --name-only "$BASE" "$HEAD_" | wc -l)
[ "$nf" -eq 13 ]; check $? "PR diff touches 13 files (got $nf)"
docker image inspect "$IMG" >/dev/null 2>&1 || { echo "image $IMG missing (pull it first)"; exit 2; }
echo "image $IMG digest $(docker image inspect "$IMG" --format '{{index .RepoDigests 0}}') id $(docker image inspect "$IMG" --format '{{.Id}}')"
echo "node $(docker run --rm --network none "$IMG" node -v) npm $(docker run --rm --network none "$IMG" npm -v) python3 $(docker run --rm --network none "$IMG" python3 -c 'import platform;print(platform.python_version())') $(docker run --rm --network none "$IMG" openssl version | cut -d' ' -f1-2)"
echo "limits: --memory $MEM --memory-swap $MEM --cpus $CPUS --pids-limit 512 --network none (tests)"

step "2. trees and dependencies"
git -C "$SRC" worktree add -q --detach "$T/base" "$BASE"
git -C "$SRC" worktree add -q --detach "$T/head" "$HEAD_"
git -C "$SRC" worktree add -q --detach "$T/headfix" "$HEAD_"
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
for t in base head headfix red merged; do
  cp -a "$OUT/deps/node_modules" "$T/$t/$W/"
  git -C "$T/$t" check-ignore -q "$W/node_modules"; check $? "$t: $W/node_modules is git-ignored"
done
echo "deps: $(cd "$OUT/deps/node_modules" && for p in @noble/post-quantum ws; do printf '%s@%s ' "$p" "$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["version"])' "$p/package.json")"; done)"

step "3. full wallet-proxy suite per file at base, head, trial merge"
for t in base head merged; do suite "$t"; done
echo "official runner at head (stops at the first failing file):"
official head lockstop; check $? "node run_tests.js at head stops on 'held by another writer' (timing flakes retried, max $OFFICIAL_TRIES tries)"
f=$T/head/$W/test_fastpay_certificate_outbox.js
echo "cause (head $W/test_fastpay_certificate_outbox.js L149-L161):"
awk 'NR>=149 && NR<=161 {printf "  L%d: %s\n", NR, $0}' "$f"

step "4. red/green: the PR's $NEWTEST"
for t in red head merged; do
  node_c "$T/$t" timeout 120 node "$W/$NEWTEST" >"$OUT/rg-$t.out" 2>&1; rc=$?
  echo "REDGREEN $t rc=$rc"
  grep -E -m 4 'PASS|AssertionError|Error|message' "$OUT/rg-$t.out" | sed 's/^/  | /'
  if [ "$t" = red ]; then [ $rc -ne 0 ]; check $? "red (base + PR test only) fails (rc=$rc)"
  else [ $rc -eq 0 ] && grep -q '^PASS single_writer_lock' "$OUT/rg-$t.out"; check $? "$t passes (rc=$rc, PASS line)"; fi
done

step "5. review fix for the head failure: close the writer before reopening (headfix tree)"
python3 -I - "$T/headfix/$W/test_fastpay_certificate_outbox.js" <<'PY'
import sys
p = sys.argv[1]
s = open(p, encoding="utf-8").read()
old = "  assert.ok(fs.statSync(full).size <= 16 * 1024 * 1024);\n  const reopened"
assert s.count(old) == 1, "anchor"
open(p, "w", encoding="utf-8").write(s.replace(old, "  assert.ok(fs.statSync(full).size <= 16 * 1024 * 1024);\n  box.close();\n  const reopened", 1))
PY
git -C "$T/headfix" diff -U1 | sed 's/^/  /'
[ "$(git -C "$T/headfix" diff --numstat | awk '{print $1"+"$2"-"$3}')" = "1+0-$W/test_fastpay_certificate_outbox.js" ]
check $? "headfix differs from head by exactly 1 added line"
suite headfix
official headfix pass; check $? "node run_tests.js at headfix rc=0 (timing flakes retried, max $OFFICIAL_TRIES tries)"

step "6. review-only edge cases at head and base ($EDGE)"
for t in head base; do
  cp "$HERE/tests/$EDGE" "$T/$t/$W/$EDGE"
  node_c "$T/$t" timeout 300 node "$W/$EDGE" >"$OUT/edge-$t.out" 2>&1; rc=$?
  sed "s/^/EDGE $t /" "$OUT/edge-$t.out" | grep -E '^EDGE [a-z]+ (CASE|EDGE_SUMMARY)'
  got=$(sed -n -E 's/^CASE (e[0-9]+) (PASS|FAIL) .*/\1 \2/p' "$OUT/edge-$t.out")
  [ "$(echo "$got" | awk 'NF' | wc -l)" -eq "$(echo "$EDGE_IDS" | wc -w)" ]; check $? "$t: all $(echo "$EDGE_IDS" | wc -w) edge cases reported"
  if [ "$t" = head ]; then
    [ $rc -eq 0 ]; check $? "head: every edge case passes (rc=$rc)"
  else
    pass=$(echo "$got" | awk '$2=="PASS"{print $1}' | xargs)
    [ "$pass" = "$EDGE_BASE_PASS" ]; check $? "base: edge cases passing = [$EDGE_BASE_PASS] (got [$pass]; base has no lock)"
  fi
done

step "7. two containers, one volume, same hostname, both node as PID 1 (x01) vs different hostnames (x02)"
mkdir -p "$OUT/x"; chmod 777 "$OUT/x"
xrun() { # <id> <hostname of B>
  local id=$1 hb=$2 d=$OUT/x/$1; mkdir -p "$d"; chmod 777 "$d"
  docker run -d --rm --name "pr795-$id-a" --network none --memory 512m --user "$(id -u):$(id -g)" --hostname pr795-a \
    -v "$T/head:/src:ro" -v "$d:/data" -w /src "$IMG" node "$W/$EDGE" child /data/o.json false >/dev/null
  local _; for _ in $(seq 1 100); do docker logs "pr795-$id-a" 2>/dev/null | grep -q OK && break; sleep 0.2; done
  echo "XC $id A (hostname pr795-a, pid 1): $(docker logs "pr795-$id-a" 2>&1 | head -1); lock: $(cat "$d/o.json.lock")"
  docker run --rm --network none --memory 512m --user "$(id -u):$(id -g)" --hostname "$hb" -v "$T/head:/src:ro" -v "$d:/data" -w /src "$IMG" \
    node -e "const {FastpayCertificateOutbox:O}=require('./$OUTBOX');try{const b=new O('/data/o.json');b.enqueue({method:'owned_apply_v3',certificate_id:'b',request:{method:'owned_apply_v3',params:{cert_json:'{}'}}});console.log('B pid',process.pid,'host',require('os').hostname(),'OPENED+WROTE lock',require('fs').readFileSync('/data/o.json.lock','utf8').trim());setTimeout(()=>{b.close();},12000)}catch(e){console.log('B pid',process.pid,'host',require('os').hostname(),'REFUSED',e.message.split(' (')[0])}" \
    >"$OUT/x/$id-b.out" 2>&1
  echo "XC $id B (hostname $hb, pid 1): $(cat "$OUT/x/$id-b.out")"
  echo "XC $id A stderr after B (A's 10 s heartbeat): $(docker logs "pr795-$id-a" 2>&1 | sed -n '2,$p' | tr '\n' ' ')"
  docker rm -f "pr795-$id-a" >/dev/null 2>&1
}
xrun x01 pr795-a
grep -q 'OPENED+WROTE' "$OUT/x/x01-b.out"; check $? "x01 observed: same hostname + same pid 1 -> B takes over A's live lock (documented, see README)"
xrun x02 pr795-b
grep -q 'REFUSED' "$OUT/x/x02-b.out"; check $? "x02: different hostname -> B refused while A is live"

step "8. mutants of $OUTBOX at head (each applied alone, then restored)"
orig=$(git -C "$T/head" rev-parse "HEAD:$OUTBOX")
for m in $(python3 -I "$HERE/mutants.py" list | awk '{print $1}'); do
  python3 -I "$HERE/mutants.py" apply "$m" "$T/head/$OUTBOX"; rc=$?
  check $rc "$m applied exactly once"
  killers=""
  for tf in $MUTANT_TESTS; do
    node_c "$T/head" timeout 120 node "$W/$tf" >"$OUT/$m-$tf.out" 2>&1; rc=$?
    echo "MUTANT $m test $tf rc=$rc$( [ $rc -ne 0 ] && grep -E -m1 'message:|Error:' "$OUT/$m-$tf.out" | sed 's/^ */ :: /')"
    [ $rc -ne 0 ] && killers="$killers $tf"
  done
  node_c "$T/head" timeout 300 node "$W/$EDGE" >"$OUT/$m-edge.out" 2>&1
  ek=$(sed -n -E 's/^CASE (e[0-9]+) FAIL .*/\1/p' "$OUT/$m-edge.out" | xargs)
  grep -E '^CASE e[0-9]+ FAIL' "$OUT/$m-edge.out" | sed "s/^/MUTANT $m edge /" | cut -c1-260
  st=$([ -n "$killers$ek" ] && echo KILLED || echo SURVIVED)
  echo "MUTANT_RESULT $m $st pr_tests=[$(echo "$killers" | xargs)] edge=[$ek]"
  git -C "$T/head" checkout -q -- "$OUTBOX"
  [ "$(git -C "$T/head" hash-object "$OUTBOX")" = "$orig" ]; check $? "$m restored (blob $orig)"
done

step "9. revert: remove every inserted review file, worktrees back to their commits"
for t in head base; do echo "before: $t $(git -C "$T/$t" status --porcelain | tr '\n' ' ')"; rm -f "$T/$t/$W/$EDGE"; done
echo "before: headfix $(git -C "$T/headfix" status --porcelain | tr '\n' ' ')"; git -C "$T/headfix" checkout -q -- .
echo "before: red $(git -C "$T/red" status --porcelain | tr '\n' ' ')"; rm -f "$T/red/$W/$NEWTEST"
for t in base head headfix red; do
  s=$(git -C "$T/$t" status --porcelain); d=$(git -C "$T/$t" diff HEAD | wc -l)
  echo "after:  $t status_lines=$(echo -n "$s" | grep -c .) diff_lines=$d HEAD=$(git -C "$T/$t" rev-parse HEAD)"
  [ -z "$s" ] && [ "$d" -eq 0 ]; check $? "$t clean after revert"
done
s=$(git -C "$T/merged" status --porcelain); check "$([ -z "$s" ] && echo 0 || echo 1)" "merged clean (trial merge commit is local only, never pushed)"

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
