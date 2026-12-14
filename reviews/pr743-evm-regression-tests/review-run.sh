#!/usr/bin/env bash
# Review of postfiatorg/postfiatl1v2 PR #743 ("Add EVM contract regression tests") at its head
# against the merge-base, with Foundry 1.7.1 (image pinned by digest) and Solc 0.8.24 (sha256 pinned).
# Usage: review-run.sh <postfiatl1v2 clone> <scratch dir>
#   <postfiatl1v2 clone>  any clone that has (or can fetch) the pinned commits
#   <scratch dir>         new or empty dir for the extracted trees, mutant copies and the solc cache
# Network is used only to fetch the commits, pull the image and download solc. Every forge run is
# offline (--network none, --offline), one memory-capped container at a time, fork tests excluded
# (--no-match-path 'test/*Fork.t.sol'). No live node, wallet, key or RPC is used.
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC

BASE=4c467cf3f81f112b390816a5df51e30e29cbbf78    # merge-base of the PR head with main
HEAD_=8ea858d71a4f1feef5c4238ca9081cd29f48ab35   # PR #743 head
MAIN=554b253c34c69783dbea971bf0b4dcfc229706b9    # postfiatorg/postfiatl1v2 main on 2026-12-14
IMG=ghcr.io/foundry-rs/foundry@sha256:8347b728d5d393dac1c018691b36f506d23b9dcd78341d40ea0fcb11c3a19cdd
SOLC_URL=https://binaries.soliditylang.org/linux-amd64/solc-linux-amd64-v0.8.24+commit.e11b9ed9
SOLC_SHA=fb03a29a517452b9f12bcf459ef37d0a543765bb3bbc911e70a87d6a37c30d5f
SEED=0x743                # fuzz seed of the main base/head runs; reruns use seeds 1, 2, 3
CLAIM=231                 # PR body: "passed all 231 tests"
DELETED=19                # deleted lines in the PR diff
HERE=$(cd "$(dirname "$0")" && pwd)
C=crates/ethereum-contracts

[ $# -eq 2 ] || { echo "usage: $0 <postfiatl1v2 clone> <scratch dir>" >&2; exit 2; }
for tool in git docker python3 sha256sum curl grep awk sed sort diff timeout; do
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
forge_() { # <tree dir> <forge args...> : offline, 3 GB / 2 CPU, 1500 s limit, runs as the caller
  local tree=$1; shift
  if [ -n "$(docker ps -q --filter "ancestor=$IMG")" ]; then echo "another forge container is running" >&2; return 125; fi
  timeout 1500 docker run --rm --network none --memory 3g --memory-swap 3g --cpus 2 \
    --user "$(id -u):$(id -g)" -e HOME=/h -v "$SCR/home:/h" -v "$tree:/w" -w "/w/$C" \
    --entrypoint forge "$IMG" "$@"
}
fmt_() { # stdin -> stdout: forge fmt of one Solidity file, offline
  docker run --rm -i --network none --memory 1g --entrypoint forge "$IMG" fmt --raw -
}
suite() { # <tree dir> <json out> <seed> [extra forge args] : full non-fork suite, JSON results
  local tree=$1 out=$2 seed=$3; shift 3
  forge_ "$tree" test --use 0.8.24 --offline --no-match-path 'test/*Fork.t.sol' --fuzz-seed "$seed" --json "$@" \
    >"$out" 2>"$out.err"
}
tests_of() { # <json> : one "<status> <file>::<test>" line per test, sorted
  python3 -I -c 'import json, sys
d = json.load(open(sys.argv[1]))
for f, v in d.items():
    for t, r in v["test_results"].items():
        print(r["status"], f.split(":")[0].split("/")[-1] + "::" + t)' "$1" | sort -k2
}
failing() { # <json> : "<file>::<test> | <reason>" for each non-Success test
  python3 -I -c 'import json, sys
d = json.load(open(sys.argv[1]))
for f, v in d.items():
    for t, r in v["test_results"].items():
        if r["status"] != "Success":
            print(f.split(":")[0].split("/")[-1] + "::" + t, "|", (r.get("reason") or "")[:160])' "$1" | sort
}
mutate() { # <file> <old> <new> : replace a text that must occur exactly once
  python3 -I -c 'import sys
p, old, new = sys.argv[1:4]; s = open(p).read(); n = s.count(old)
if n != 1: sys.exit(f"old text occurs {n} times")
open(p, "w").write(s.replace(old, new))' "$@"
}
live_nodes() { # read-only: name, state, start time of local postfiatd containers (no exec)
  docker ps -a --filter name=postfiatd --format '{{.Names}}' | sort | while read -r c; do
    docker inspect -f '{{.Name}} {{.State.Status}} {{.State.StartedAt}}' "$c"
  done
}

step "1. guard, pins, toolchain"
echo "# live node containers (before): read-only docker inspect"
BEFORE=$(live_nodes); echo "${BEFORE:-<none>}"
git -C "$REPO" fetch -q https://github.com/postfiatorg/postfiatl1v2.git "$MAIN" "pull/743/head" 2>/dev/null || true
echo "merge-base=$BASE head=$HEAD_ main(pinned)=$MAIN"
for c in "$BASE" "$HEAD_" "$MAIN"; do
  git -C "$REPO" cat-file -e "$c^{commit}" 2>/dev/null; check $? "commit $c present"
done
[ "$(git -C "$REPO" merge-base "$HEAD_" "$MAIN")" = "$BASE" ]; check $? "merge-base(head, main) = $BASE"
git -C "$REPO" log --format='PR commit %H %s' "$BASE..$HEAD_"
git -C "$REPO" diff --stat "$BASE" "$HEAD_"
NONTEST=$(git -C "$REPO" diff --name-only "$BASE" "$HEAD_" | grep -cv "^$C/test/.*\.t\.sol$")
echo "changed files outside $C/test/*.t.sol: $NONTEST"
[ "$NONTEST" -eq 0 ]; check $? "PR changes only Solidity test files (no src/ change)"
docker pull -q "$IMG" >/dev/null; check $? "pull $IMG"
mkdir -p "$SCR/home/.svm/0.8.24" && chmod 755 "$SCR/home"
curl -fsS -o "$SCR/home/.svm/0.8.24/solc-0.8.24" "$SOLC_URL"; check $? "download solc 0.8.24"
chmod 755 "$SCR/home/.svm/0.8.24/solc-0.8.24"
echo "$SOLC_SHA  $SCR/home/.svm/0.8.24/solc-0.8.24" | sha256sum -c --quiet; check $? "solc 0.8.24 sha256 = $SOLC_SHA (binaries.soliditylang.org list.json)"
V=$(docker run --rm --network none --entrypoint forge "$IMG" --version | head -1); echo "$V"
[ "$V" = "forge Version: 1.7.1" ]; check $? "forge 1.7.1 in pinned image"
for t in base:$BASE head:$HEAD_; do
  mkdir -p "$SCR/${t%%:*}" && git -C "$REPO" archive "${t#*:}" "$C" programs | tar -x -C "$SCR/${t%%:*}"
  check $? "extract ${t%%:*} (${t#*:}) $C + programs"
done

step "2. full non-fork suite on base and head (seed $SEED)"
for n in base head; do
  suite "$SCR/$n" "$SCR/$n.json" "$SEED"; rc=$?
  tests_of "$SCR/$n.json" >"$SCR/$n.tests"
  total=$(wc -l <"$SCR/$n.tests"); pass=$(grep -c '^Success ' "$SCR/$n.tests")
  suites=$(python3 -I -c 'import json, sys; print(len(json.load(open(sys.argv[1]))))' "$SCR/$n.json")
  echo "SUITE $n rc=$rc suites=$suites tests=$total passed=$pass failed=$((total - pass))"
  [ "$rc" -eq 0 ] && [ "$pass" -eq "$total" ] && [ "$total" -gt 0 ]; check $? "$n: every test passes ($pass/$total)"
done
sed 's/^/TEST base /' "$SCR/base.tests"; sed 's/^/TEST head /' "$SCR/head.tests"
HT=$(wc -l <"$SCR/head.tests"); BT=$(wc -l <"$SCR/base.tests")
echo "COUNT base=$BT head=$HT claim=$CLAIM"
[ "$HT" -eq "$CLAIM" ]; check $? "head test count $HT = PR claim $CLAIM"
awk '{print $2}' "$SCR/base.tests" >"$SCR/base.names"; awk '{print $2}' "$SCR/head.tests" >"$SCR/head.names"
comm -13 "$SCR/base.names" "$SCR/head.names" | sed 's/^/ONLY_HEAD /'
comm -23 "$SCR/base.names" "$SCR/head.names" | sed 's/^/ONLY_BASE /'
ONLY_HEAD=$(comm -13 "$SCR/base.names" "$SCR/head.names" | wc -l)
ONLY_BASE=$(comm -23 "$SCR/base.names" "$SCR/head.names" | wc -l)
echo "SETDIFF only_head=$ONLY_HEAD only_base=$ONLY_BASE common=$(comm -12 "$SCR/base.names" "$SCR/head.names" | wc -l)"
[ "$ONLY_BASE" -eq 0 ]; check $? "no base test removed or renamed on head"
[ $((BT + ONLY_HEAD)) -eq "$HT" ]; check $? "base $BT + only-head $ONLY_HEAD = head $HT"
join -1 2 -2 2 <(sort -k2 "$SCR/base.tests") <(sort -k2 "$SCR/head.tests") | awk '$2 != $3' | sed 's/^/STATUS_DIFF /'
[ -z "$(join -1 2 -2 2 <(sort -k2 "$SCR/base.tests") <(sort -k2 "$SCR/head.tests") | awk '$2 != $3')" ]
check $? "every common test has the same status on base and head"

step "3. reruns x3 on both trees (fuzz seeds 1 2 3): differing or flaky tests"
for n in base head; do
  for s in 1 2 3; do
    suite "$SCR/$n" "$SCR/$n-r$s.json" "$s"; rc=$?
    tests_of "$SCR/$n-r$s.json" >"$SCR/$n-r$s.tests"
    echo "RERUN $n seed=$s rc=$rc tests=$(wc -l <"$SCR/$n-r$s.tests") passed=$(grep -c '^Success ' "$SCR/$n-r$s.tests")"
    diff "$SCR/$n.tests" "$SCR/$n-r$s.tests" | sed 's/^/  diff /'
    cmp -s "$SCR/$n.tests" "$SCR/$n-r$s.tests"; check $? "$n rerun seed $s: same tests, same statuses as seed $SEED"
  done
done
echo "# the $ONLY_HEAD only-head tests in each head rerun"
comm -13 "$SCR/base.names" "$SCR/head.names" | while read -r t; do
  printf 'RERUN_ONLY_HEAD %s' "$t"
  for s in 1 2 3; do printf ' s%s=%s' "$s" "$(awk -v t="$t" '$2 == t {print $1}' "$SCR/head-r$s.tests")"; done; echo
done

step "4. the $DELETED deleted lines"
git -C "$REPO" diff -U0 "$BASE" "$HEAD_" -- "$C/test" | grep -E '^(\+\+\+|@@|-($|[^-]))' | sed 's/^/DEL /'
ND=$(git -C "$REPO" diff -U0 "$BASE" "$HEAD_" -- "$C/test" | grep -cE '^-($|[^-])')
[ "$ND" -eq "$DELETED" ]; check $? "deleted lines = $ND (PR stat $DELETED)"
F=$C/test/ExitExecutorV1.t.sol
for t in base:$BASE head:$HEAD_; do
  git -C "$REPO" show "${t#*:}:$F" | awk '/function test_failed_call_reverts_whole_batch_with_reason/,/^    }$/' \
    >"$SCR/fcr-${t%%:*}.sol"
  echo "ASSERT ${t%%:*} test_failed_call_reverts_whole_batch_with_reason: require=$(grep -c 'require(' "$SCR/fcr-${t%%:*}.sol") expectRevert=$(grep -c 'expectRevert(' "$SCR/fcr-${t%%:*}.sol") lines=$(wc -l <"$SCR/fcr-${t%%:*}.sol")"
  grep -n -E 'require\(|expectRevert\(' "$SCR/fcr-${t%%:*}.sol" | sed "s/^/ASSERT ${t%%:*} L/"
done

step "5. source mutants (mutants.tsv) on head, then on base"
declare -A res; nm=0; killed=0; survived=0; newcov=0
while IFS=$'\t' read -r id beh file old new; do
  case $id in ''|'#'*) continue ;; esac
  nm=$((nm + 1))
  for n in head base; do
    rm -rf "${SCR:?}/m"; cp -a "$SCR/$n" "$SCR/m"
    mutate "$SCR/m/$C/src/$file" "$old" "$new"; ap=$?
    [ "$ap" -eq 0 ]; check $? "$id applied exactly once on $n ($file)"
    if [ "$n" = head ]; then
      git -C "$REPO" diff --no-index -U0 "$SCR/$n/$C/src/$file" "$SCR/m/$C/src/$file" | grep -E '^[-+][^-+]' | sed "s/^/MUTANT $id /"
      # Some upstream src files are not forge-fmt clean as committed, so the check is: apply the mutant to
      # the forge-fmt output of the original file; the result must be unchanged by a second forge fmt.
      fmt_ <"$SCR/$n/$C/src/$file" >"$SCR/fmt0.sol" && cp "$SCR/fmt0.sol" "$SCR/fmt1.sol" &&
        mutate "$SCR/fmt1.sol" "$old" "$new" && fmt_ <"$SCR/fmt1.sol" >"$SCR/fmt2.sol" &&
        cmp -s "$SCR/fmt1.sol" "$SCR/fmt2.sol"
      check $? "$id mutant is forge-fmt stable (applied to the formatted file, unchanged by forge fmt)"
    fi
    suite "$SCR/m" "$SCR/m.json" "$SEED"; rc=$?
    if ! python3 -I -c 'import json, sys; json.load(open(sys.argv[1]))' "$SCR/m.json" 2>/dev/null; then
      echo "MUTANT $id $n rc=$rc no JSON (compile error?)"; sed -n '1,15p' "$SCR/m.json.err"
      check 1 "$id compiles and runs on $n"; res[$n]=ERROR; : >"$SCR/kills-$n"; continue
    fi
    nf=$(failing "$SCR/m.json" | wc -l)
    if [ "$nf" -gt 0 ]; then res[$n]=KILLED; else res[$n]=SURVIVED; fi
    echo "MUTANT $id $n rc=$rc failing=$nf -> ${res[$n]}"
    failing "$SCR/m.json" | sed "s/^/  KILL $id $n /"
    failing "$SCR/m.json" | awk '{print $1}' >"$SCR/kills-$n"
  done
  newkill=0
  [ "${res[head]}" = KILLED ] && newkill=$(grep -cvxF -f "$SCR/base.names" "$SCR/kills-head")
  cov=existing; [ "${res[head]}" = SURVIVED ] && cov=none; [ "${res[head]}" = KILLED ] && [ "${res[base]}" = SURVIVED ] && cov=NEW
  echo "MUTANT_RESULT $id $beh head=${res[head]} base=${res[base]} coverage=$cov kills_by_only_head_tests=$newkill"
  [ "${res[head]}" = KILLED ] && killed=$((killed + 1)); [ "${res[head]}" = SURVIVED ] && survived=$((survived + 1))
  [ "$cov" = NEW ] && newcov=$((newcov + 1))
done <"$HERE/mutants.tsv"
rm -rf "${SCR:?}/m"
echo "MUTANTS total=$nm killed_on_head=$killed survived_on_head=$survived new_coverage=$newcov"
[ "$nm" -ge 10 ]; check $? "at least 10 mutants ($nm)"
[ $((killed + survived)) -eq "$nm" ]; check $? "every mutant classified KILLED or SURVIVED on head"

step "6. throwaway edge tests (tests/PR743Edge*.t.sol, not pushed to the PR) on head"
rm -rf "${SCR:?}/e"; cp -a "$SCR/head" "$SCR/e"
cp "$HERE"/tests/PR743Edge*.t.sol "$SCR/e/$C/test/"
forge_ "$SCR/e" test --use 0.8.24 --offline --match-path 'test/PR743Edge*.t.sol' --match-test '^testEdge' --fuzz-seed "$SEED" \
  --json >"$SCR/e.json" 2>"$SCR/e.json.err"; rc=$?
tests_of "$SCR/e.json" | sed 's/^/EDGE head /'
ne=$(tests_of "$SCR/e.json" | wc -l); pe=$(tests_of "$SCR/e.json" | grep -c '^Success ')
echo "EDGE head rc=$rc tests=$ne passed=$pe"
[ "$ne" -ge 5 ] && [ "$pe" -eq "$ne" ]; check $? "edge tests: $pe/$ne pass on unmutated head (>= 5)"
grep -h '^// KILLS ' "$HERE"/tests/PR743Edge*.t.sol | while read -r _ _ mid etest; do
  echo "$mid $etest"
done >"$SCR/edge-kills"
while read -r mid etest; do
  line=$(grep -P "^$mid\t" "$HERE/mutants.tsv") || { check 1 "edge target $mid defined"; continue; }
  IFS=$'\t' read -r _ _ file old new <<<"$line"
  rm -rf "${SCR:?}/em"; cp -a "$SCR/e" "$SCR/em"
  mutate "$SCR/em/$C/src/$file" "$old" "$new" || { check 1 "$mid applied for edge $etest"; continue; }
  forge_ "$SCR/em" test --use 0.8.24 --offline --match-path 'test/PR743Edge*.t.sol' --match-test "^$etest" \
    --fuzz-seed "$SEED" --json >"$SCR/em.json" 2>"$SCR/em.json.err"
  st=$(tests_of "$SCR/em.json" | awk '{print $1}' | head -1)
  echo "EDGE_MUTANT $etest under $mid -> ${st:-none}"; failing "$SCR/em.json" | sed "s/^/  KILL $mid edge /"
  [ "$st" = Failure ]; check $? "edge $etest kills $mid"
done <"$SCR/edge-kills"
rm -rf "${SCR:?}/em" "${SCR:?}/e"

step "7. cleanup and guard"
rm -rf "${SCR:?}/base" "${SCR:?}/head" "${SCR:?}/home"
left=$(docker ps -aq --filter "ancestor=$IMG" | wc -l); echo "forge containers left: $left"
[ "$left" -eq 0 ]; check $? "no forge container left"
[ -z "$(find "$SCR" -mindepth 1 -type d)" ]; check $? "scratch build directories removed"
AFTER=$(live_nodes); echo "${AFTER:-<none>}"
[ "$BEFORE" = "$AFTER" ]; check $? "live node containers unchanged (name, state, start time)"
echo; echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
