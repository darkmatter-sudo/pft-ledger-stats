#!/usr/bin/env bash
# Review of postfiatorg/postfiatl1v2 PR #693 ("Preserve FastPay account routing on the Wave D proxy")
# on merge-base / PR head / main.
# Usage: review-run.sh <postfiatl1v2 clone> <scratch dir>
#   <postfiatl1v2 clone>  any clone that has (or can fetch) the three pinned commits
#   <scratch dir>         new or empty dir for worktrees, red/green and mutant copies, npm cache
# Network is used only to build the node+python3 test image (Dockerfile.node-py, pinned node digest)
# and for `npm ci` (package-lock.json). Every test runs in that image with --network none and the
# tree mounted read-only; the only servers are mock RPC servers on 127.0.0.1 inside the container.
# No live node, wallet, key, proxy or RPC is used.
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC

BASE=c845b063211e3fe728813d6d34cfa17b9f028632     # merge-base of the PR head with main
HEAD_=ef7ee0f1c2fc91f986300fd580957df70dc1c40e    # PR #693 head
MAIN=117110071ef4c5d02be62879de93528f64d82955     # postfiatorg/postfiatl1v2 main on 2026-12-13
PICK1=0a5b305a269acb48a864017b839162d49ccc380a    # on main: cherry-pick of the PR's first commit
PICK2=a524a9ded97b860b5d3662e4584a045cad1e6785    # on main: cherry-pick of the PR head commit
IMG=pr693-node-py
HERE=$(cd "$(dirname "$0")" && pwd)
TOUCHED=wallet-proxy/test_read_replica_routing.js
ROUTING=wallet-proxy/rpc-routing.js

[ $# -eq 2 ] || { echo "usage: $0 <postfiatl1v2 clone> <scratch dir>" >&2; exit 2; }
for tool in git docker python3 sha256sum grep awk sed sort diff; do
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
run() { # <tree dir> <cmd...> : offline, tree read-only at /src, tests at /adv, 1500 s limit
  local tree=$1; shift
  timeout 1500 docker run --rm --network none --tmpfs /tmp:exec --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -v "$tree:/src:ro" -v "$HERE/tests:/adv:ro" -w /src "$IMG" "$@"
}
live_nodes() { # read-only: name, state, start time of local postfiatd containers (no exec)
  docker ps -a --filter name=postfiatd --format '{{.Names}}' | sort | while read -r c; do
    docker inspect -f '{{.Name}} {{.State.Status}} {{.State.StartedAt}}' "$c"
  done
}
fail_ids() { grep -E '^CASE .* -> FAIL$' "$1" | awk '{print $2}' | sort | tr '\n' ' ' | sed 's/ $//'; }
mutate() { # <file> <old> <new> : replace a text that must occur exactly once
  python3 -I -c 'import sys
p, old, new = sys.argv[1:4]; s = open(p).read(); n = s.count(old)
if n != 1: sys.exit(f"old text occurs {n} times")
open(p, "w").write(s.replace(old, new))' "$@"
}
# Merge-base RED set: exactly the cases whose behaviour PR #693 changes.
RED_EDGES="E01 E02 E03 E04 E05 E11 E12 E13"
SET_LINE="        'account_assets', 'account_bridge_holds', 'account_escrows',"

step "1. guard, pins"
echo "# live node containers (before): read-only docker inspect"
BEFORE=$(live_nodes); echo "${BEFORE:-<none>}"
git -C "$REPO" fetch -q origin main "pull/693/head" 2>/dev/null || git -C "$REPO" fetch -q https://github.com/postfiatorg/postfiatl1v2.git main "pull/693/head" 2>/dev/null || true
echo "merge-base=$BASE head=$HEAD_ main(pinned)=$MAIN"
for c in "$BASE" "$HEAD_" "$MAIN" "$PICK1" "$PICK2"; do
  git -C "$REPO" cat-file -e "$c^{commit}" 2>/dev/null; check $? "commit $c present"
done
[ "$(git -C "$REPO" merge-base "$HEAD_" "$MAIN")" = "$BASE" ]; check $? "merge-base(head, main) = $BASE"
git -C "$REPO" log --format='PR commit %h %an %s' "$BASE..$HEAD_"
git -C "$REPO" diff --stat "$BASE" "$HEAD_"
echo "# PR content already on main: two cherry-picks (merged with PR #713)"
for c in "$PICK1" "$PICK2"; do
  git -C "$REPO" merge-base --is-ancestor "$c" "$MAIN"; check $? "$c is an ancestor of main"
  git -C "$REPO" log -1 --date=iso-strict-local --format='%h %cd %s | %b' "$c" | tr -s '\n' ' '; echo
done
git -C "$REPO" log --merges --ancestry-path --date=iso-strict-local --format='first merge on main carrying them: %h %cd %s' "$PICK2..$MAIN" | tail -1
git -C "$REPO" diff --quiet "$HEAD_" "$MAIN" -- "$TOUCHED"; check $? "$TOUCHED identical on head and main"
for t in base:$BASE head:$HEAD_ main:$MAIN; do
  git -C "$REPO" worktree add -q --detach "$SCR/${t%%:*}" "${t#*:}" || exit 2
done

step "2. claim table (claims.sh)"
"$HERE/claims.sh" "$SCR/base" "$SCR/head" "$SCR/main" | tee "$SCR/claims.out"
check "${PIPESTATUS[0]}" "claims.sh ran"
grep -q '^CLAIMS rows=17 base_present=12 head_present=16 main_present=16$' "$SCR/claims.out"
check $? "claims: base lacks the 4 PR lines and has the old set line; head and main have all but the old set line"
for t in base head main; do
  q="$SCR/$t/crates/node/src/lifecycle_queries.rs"
  n=$(grep -nF 'let limit = bounded_read_query_limit(options.limit, "account_assets")?;' "$q" | cut -d: -f1)
  sed -n "$((n + 3))p" "$q" | grep -qF 'let ledger = read_fastpay_ledger(&store)?;'
  check $? "$t: account_assets reads read_fastpay_ledger at lifecycle_queries.rs:$((n + 3))"
  awk '/const REPLICA_READ_METHODS = new Set\(\[/{f=1} f{print} f&&/\]\);/{exit}' "$SCR/$t/$ROUTING" \
    | grep -oE "'[a-z_]+'" | tr -d "'" | sort > "$SCR/set-$t.txt"
  echo "$t REPLICA_READ_METHODS ($(wc -l < "$SCR/set-$t.txt")): $(tr '\n' ' ' < "$SCR/set-$t.txt")"
done
echo "# set diff base -> head (< removed, > added):"
setdiff=$(diff "$SCR/set-base.txt" "$SCR/set-head.txt" | grep -E '^[<>]'); echo "$setdiff"
[ "$setdiff" = "< account" ]
check $? "set change base -> head is exactly: account removed"
diff -q "$SCR/set-head.txt" "$SCR/set-main.txt" >/dev/null; check $? "set identical on head and main"
! grep -qx owned_objects "$SCR/set-base.txt"; check $? "owned_objects was not a replica method on the merge-base either"

step "3. dependencies (network): test image, npm ci per tree"
cat "$HERE/Dockerfile.node-py"
docker build -q -t "$IMG" -f "$HERE/Dockerfile.node-py" "$HERE" >/dev/null 2>&1; check $? "docker build $IMG"
docker run --rm "$IMG" sh -c 'echo "node $(node --version) python $(python3 --version 2>&1)"'
mkdir -p "$SCR/npm-cache"
for t in base head main; do
  sha256sum "$SCR/$t/wallet-proxy/package-lock.json" | sed "s#$SCR/##"
  docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp -e npm_config_cache=/npmcache \
    -v "$SCR/npm-cache:/npmcache" -v "$SCR/$t/wallet-proxy:/wp" -w /wp "$IMG" \
    npm ci --ignore-scripts --no-audit --no-fund --loglevel=error >/dev/null 2>&1
  check $? "$t: npm ci"
done

step "4. touched test and full wallet-proxy suite per tree (offline)"
sha256sum "$HERE"/tests/* | sed "s#$HERE/##"
for t in base head main; do
  run "$SCR/$t" node "$TOUCHED" > "$SCR/touched-$t.out" 2>&1; rc=$?
  echo "TOUCHED $t exit=$rc lines=$(wc -l < "$SCR/touched-$t.out")"; sed "s#^#$t touched: #" "$SCR/touched-$t.out" | tail -3
  check "$rc" "$t: $TOUCHED exit 0"
  run "$SCR/$t" sh /adv/suite.sh > "$SCR/suite-$t.out" 2>&1; rc=$?
  sed "s#^#$t #" "$SCR/suite-$t.out"
  echo "SUITECOUNT $t $(tail -1 "$SCR/suite-$t.out") exit=$rc"
  [ "$rc" -eq 0 ] && tail -1 "$SCR/suite-$t.out" | grep -qE '^SUITE files=[0-9]+ pass=[0-9]+ fail=0$'
  check $? "$t: full wallet-proxy suite, every test file exit 0"
done
for t in base head main; do
  for f in "$SCR/$t"/wallet-proxy/test_*.js; do echo "${f##*/}"; done | LC_ALL=C sort > "$SCR/files-$t.txt"
done
echo "# test files base -> main (< only base, > only main):"; diff "$SCR/files-base.txt" "$SCR/files-main.txt"
diff -q "$SCR/files-base.txt" "$SCR/files-head.txt" >/dev/null; check $? "base and head run the same test files"

step "5. red/green: head's $TOUCHED against the merge-base routing"
rg="$SCR/rg-base"; mkdir -p "$rg" && cp -a "$SCR/base/wallet-proxy" "$rg/"
cp "$SCR/head/$TOUCHED" "$rg/$TOUCHED"
echo "# tree: merge-base $BASE with only $TOUCHED from head $HEAD_"
run "$rg" node "$TOUCHED" > "$SCR/red.out" 2>&1; rc=$?
grep -nE 'AssertionError|^ +at .*test_read_replica_routing\.js:[0-9]+' "$SCR/red.out" | head -4 | sed 's#^#RED #'
echo "RED exit=$rc"
[ "$rc" -ne 0 ] && grep -qE 'test_read_replica_routing\.js:162' "$SCR/red.out"
check $? "RED: head test fails on merge-base routing at L162 (direct account target is a replica)"
sed -n '161,162p' "$SCR/head/$TOUCHED" | sed 's#^#head L161-162: #'
run "$SCR/head" node "$TOUCHED" > "$SCR/green.out" 2>&1; rc=$?
echo "GREEN exit=$rc output_lines=$(wc -l < "$SCR/green.out")"; sed 's#^#GREEN #' "$SCR/green.out" | tail -3
check "$rc" "GREEN: same test on head exit 0"
grep -nF 'assert.strictEqual(replica0.requests.length + replica1.requests.length, before);' "$SCR/head/$TOUCHED" | sed 's#^#head replica-count check L#'
grep -nF 'replicaCountBeforeWrites' "$SCR/head/$TOUCHED" | sed 's#^#head unchanged replica-count-before-writes L#'
grep -nF 'replicaCountBeforeWrites' "$SCR/base/$TOUCHED" | sed 's#^#base unchanged replica-count-before-writes L#'
diff <(grep -A20 'const replicaCountBeforeWrites' "$SCR/base/$TOUCHED") <(grep -A20 'const replicaCountBeforeWrites' "$SCR/head/$TOUCHED") >/dev/null
check $? "replica-count-before-writes block (21 lines) unchanged base -> head"
rm -rf "$rg"

step "6. mutants on head (scratch copies): put account / owned_objects back on replicas"
for m in "M1|'account'" "M2|'owned_objects'"; do
  name=${m%%|*}; added=${m#*|}
  mut="$SCR/mut-$name"; mkdir -p "$mut" && cp -a "$SCR/head/wallet-proxy" "$mut/"
  mutate "$mut/$ROUTING" "$SET_LINE" "        $added, ${SET_LINE#        }"
  check $? "$name applied to scratch copy"
  diff -u "$SCR/head/$ROUTING" "$mut/$ROUTING" | grep -E '^[-+] '
  run "$mut" node "$TOUCHED" > "$SCR/mut-$name-own.out" 2>&1; own=$?
  run "$mut" node /adv/routing_edges.js /src/wallet-proxy > "$SCR/mut-$name-edges.out" 2>&1; rc=$?
  line=$(grep -oE 'test_read_replica_routing\.js:[0-9]+' "$SCR/mut-$name-own.out" | head -1)
  echo "MUTANT $name own test exit=$own at ${line:-?}; edges exit=$rc FAIL [$(fail_ids "$SCR/mut-$name-edges.out")]"
  [ "$own" -ne 0 ]; check $? "$name killed by the PR's own test ($line)"
  [ "$rc" -ge 1 ] && [ "$rc" -le 99 ]; check $? "$name killed by the out-of-tree edge cases"
  rm -rf "$mut"
done

step "7. out-of-tree edge cases on merge-base (RED where the PR changes behaviour), head and main"
for t in base head main; do
  run "$SCR/$t" node /adv/routing_edges.js /src/wallet-proxy > "$SCR/edges-$t.out" 2>&1; rc=$?
  sed "s#^#$t #" "$SCR/edges-$t.out"
  echo "EDGESRUN $t exit=$rc"
  grep -q '^CASE CTRL1 .* -> PASS$' "$SCR/edges-$t.out" && grep -q '^CASE CTRL2 .* -> PASS$' "$SCR/edges-$t.out"
  check $? "$t: controls CTRL1 + CTRL2 PASS"
  if [ "$t" = base ]; then
    got=$(fail_ids "$SCR/edges-$t.out"); echo "base FAIL set: [$got] expected [$RED_EDGES]"
    [ "$got" = "$RED_EDGES" ] && [ "$rc" -eq 8 ]; check $? "base RED: fails exactly the 8 cases PR #693 changes (assertions, exit 8)"
  else
    grep -q '^EDGES total=18 failed=0$' "$SCR/edges-$t.out" && [ "$rc" -eq 0 ]; check $? "$t GREEN: 18/18"
  fi
done

step "8. guard after"
for t in head main; do
  git -C "$SCR/$t" diff --quiet HEAD && [ -z "$(git -C "$SCR/$t" status --porcelain --untracked-files=no)" ]
  check $? "$t worktree clean after the run"
done
AFTER=$(live_nodes); echo "${AFTER:-<none>}"
[ "$BEFORE" = "$AFTER" ]; check $? "live node containers unchanged (same state and start time)"
for t in base head main; do git -C "$REPO" worktree remove --force "$SCR/$t"; done
git -C "$REPO" worktree prune

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
