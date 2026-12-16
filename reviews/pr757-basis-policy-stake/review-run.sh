#!/usr/bin/env bash
# Independent Linux review of postfiatorg/postfiatl1v2 PR #757 ("basis_policy: count a Solana stake account
# once, at its balance", kwandoletcher).
# Usage: review-run.sh <postfiatl1v2 clone> <scratch dir>
#   <postfiatl1v2 clone>  any clone that has (or can fetch) the pinned head, base and main
#   <scratch dir>         new or empty dir for the extracted trees and harness output
# Network: git fetch / ls-remote of the public repo and one unauthenticated GitHub API read of the PR state.
# The two Solana mainnet reads are NOT repeated here: solana-reads.sh made them once and saved the raw
# responses in solana/; step 4 recomputes from those files. Tests run on the host python3 (3.10 on the
# recording host) and, if docker and the python:3.12-slim image are present, again in that image with
# --network none. Everything else is offline, stdlib-only Python; no node is built or run.
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8 PYTHONDONTWRITEBYTECODE=1

BASE=63184dc808215fb108003bd3d9ef7b85c7ad0b47
HEAD=8c9bc2715afef59bde0275a6829edc62eede07cd
MAIN=2449b304bb087eac56c1e31291bc5eea5d4d7a68
PR=757
API=https://api.github.com/repos/postfiatorg/postfiatl1v2/pulls/$PR
BP=python/postfiat_rpc/basis_policy.py
SOLPY=python/postfiat_rpc/solana.py
NEWT=python/tests/test_basis_policy.py
NAVT=python/tests/test_navcoin.py
READER=tools/nav-reserve-proof/contracts/solana-stake-reader/src/lib.rs
IMG=python:3.12-slim
HERE=$(cd "$(dirname "$0")" && pwd)

[ $# -eq 2 ] || { echo "usage: $0 <postfiatl1v2 clone> <scratch dir>" >&2; exit 2; }
for tool in git python3 curl tar grep sed sort awk cmp sha256sum; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
REPO=$(cd "$1" && pwd) || exit 2
mkdir -p "$2" && SCR=$(cd "$2" && pwd) || exit 2
[ -z "$(ls -A "$SCR")" ] || { echo "not empty: $SCR" >&2; exit 2; }

fails=0
check() { # <0|1> <text>
  if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi
}
step() { echo; echo "## $*"; }
py() { python3 -I -B "$@"; }
red() { sed "s|$SCR|<scratch>|g; s|$HERE|<bundle>|g; s|$REPO|<l1v2>|g"; }
lines() { # <rev> <file> <from> <to> -> numbered source lines
  git -C "$REPO" show "$1:$2" | grep -n '' | sed -n "$3,$4p" | sed "s|^|LINE $(cut -c1-8 <<<"$1") $2:|"
}

echo "pr757 basis_policy stake review run - $(date -u +%FT%TZ)"
echo "base $BASE"
echo "head $HEAD"
echo "main $MAIN"
echo "host python: $(python3 --version 2>&1) ($(command -v python3))"

step "1. pins, PR diff, trial merge into main"
git -C "$REPO" fetch -q origin "+refs/heads/main:refs/remotes/origin/main" "+refs/pull/$PR/head:refs/remotes/origin/pr$PR" \
  || echo "fetch failed (using local objects)"
LS=$(git -C "$REPO" ls-remote origin refs/heads/main "refs/pull/$PR/head")
while read -r line; do echo "ls-remote $line"; done <<<"$LS"
REMOTE_HEAD=$(awk -v r="refs/pull/$PR/head" '$2 == r {print $1}' <<<"$LS")
REMOTE_MAIN=$(awk '$2 == "refs/heads/main" {print $1}' <<<"$LS")
check "$([ "$REMOTE_HEAD" = "$HEAD" ]; echo $?)" "refs/pull/$PR/head = pinned head"
if [ "$REMOTE_MAIN" = "$MAIN" ]; then echo "main = pinned main"
else echo "NOTE main moved to $REMOTE_MAIN; the review stays on pinned main $MAIN"; fi
STATE=$(curl -fsS --max-time 20 "$API" 2>/dev/null | py -c '
import json, sys
p = json.load(sys.stdin)
print(p["state"], "merged=" + str(p["merged"]).lower(), "base_ref_sha=" + p["base"]["sha"], "head_sha=" + p["head"]["sha"])' 2>/dev/null)
echo "PR_STATE ${STATE:-unavailable (GitHub API not reachable or rate-limited)}"
MB=$(git -C "$REPO" merge-base "$BASE" "$HEAD")
echo "merge-base(base, head) = $MB"
check "$([ "$MB" = "$BASE" ]; echo $?)" "merge-base of head and pinned base = pinned base (one commit on top)"
check "$(git -C "$REPO" merge-base --is-ancestor "$BASE" "$MAIN"; echo $?)" "pinned base is an ancestor of pinned main"
git -C "$REPO" diff --numstat "$BASE" "$HEAD" | sed 's/^/NUMSTAT /'
check "$([ "$(git -C "$REPO" diff --numstat "$BASE" "$HEAD" | tr '\t' ' ' | tr '\n' ';')" = "19 4 $BP;100 0 $NEWT;4 2 $NAVT;" ]; echo $?)" \
  "PR = +19 -4 $BP, +100 $NEWT (new), +4 -2 $NAVT, nothing else"
for f in "$BP" "$SOLPY" "$NAVT" "$READER"; do
  check "$(git -C "$REPO" diff --quiet "$BASE" "$MAIN" -- "$f"; echo $?)" "$f identical at base and main (main's 68 other changed files do not touch it)"
done
check "$([ -z "$(git -C "$REPO" ls-tree "$MAIN" -- "$NEWT")" ]; echo $?)" "$NEWT does not exist on main"
WT="$SCR/merge-wt"
git -C "$REPO" worktree add -q --detach "$WT" "$MAIN" || { echo "worktree add failed"; exit 1; }
MOUT=$(cd "$WT" && GIT_AUTHOR_NAME=review GIT_AUTHOR_EMAIL=review@example.invalid GIT_COMMITTER_NAME=review \
  GIT_COMMITTER_EMAIL=review@example.invalid GIT_AUTHOR_DATE=2026-12-16T00:00:00Z GIT_COMMITTER_DATE=2026-12-16T00:00:00Z \
  git merge --no-ff --no-edit -q "$HEAD" 2>&1); mrc=$?
echo "trial merge rc=$mrc ${MOUT:+output: $MOUT}"
MTREE=$(git -C "$WT" rev-parse 'HEAD^{tree}')
echo "trial merge commit $(git -C "$WT" rev-parse HEAD) tree $MTREE (parents $(git -C "$WT" rev-parse HEAD^1 | cut -c1-8) $(git -C "$WT" rev-parse HEAD^2 | cut -c1-8))"
check "$([ $mrc = 0 ] && [ -z "$(git -C "$WT" status --porcelain)" ]; echo $?)" "head merges into pinned main cleanly (no conflict)"
git -C "$WT" diff --numstat "$MAIN" HEAD | sed 's/^/MERGE_NUMSTAT /'
check "$([ "$(git -C "$WT" diff --name-only "$MAIN" HEAD | tr '\n' ' ')" = "$BP $NEWT $NAVT " ]; echo $?)" \
  "merge - main = the same 3 files"

step "2. trees, interpreters, file hashes"
for t in base head merge; do mkdir -p "$SCR/$t"; done
git -C "$REPO" archive "$BASE" python | tar -x -C "$SCR/base"
git -C "$REPO" archive "$HEAD" python | tar -x -C "$SCR/head"
git -C "$WT" archive HEAD python | tar -x -C "$SCR/merge"
mkdir -p "$SCR/red"; cp -a "$SCR/base/." "$SCR/red/"; cp "$SCR/head/$NEWT" "$SCR/red/$NEWT"; cp "$SCR/head/$NAVT" "$SCR/red/$NAVT"
check "$(cmp -s "$SCR/red/$BP" "$SCR/base/$BP"; echo $?)" "red tree = base code + head's $NEWT and $NAVT"
for f in "$BP" "$SOLPY" "$NEWT" "$NAVT" "$READER"; do
  for rev in "$BASE" "$HEAD" "$MAIN"; do
    if git -C "$REPO" cat-file -e "$rev:$f" 2>/dev/null; then
      echo "SHA256 $(cut -c1-8 <<<"$rev") $(git -C "$REPO" show "$rev:$f" | sha256sum | cut -c1-64) $f"
    else echo "SHA256 $(cut -c1-8 <<<"$rev") (absent) $f"; fi
  done
  [ -f "$WT/$f" ] && echo "SHA256 merge    $(sha256sum < "$WT/$f" | cut -c1-64) $f"
done
for f in "$BP" "$NEWT" "$NAVT"; do
  check "$(cmp -s "$SCR/head/$f" "$SCR/merge/$f"; echo $?)" "$f identical at head and in the trial merge"
done
DOCKER=no
if command -v docker >/dev/null && docker image inspect "$IMG" >/dev/null 2>&1; then
  DOCKER=yes
  echo "docker image $IMG: $(docker image inspect "$IMG" --format '{{.Id}}') $(docker run --rm --network none "$IMG" python --version 2>&1)"
else
  echo "docker image $IMG not available: the 3.12 pass is skipped (host python only)"
fi
check "$(python3 -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3, 10) else 1)'; echo $?)" "host python is 3.10 (the card's first interpreter)"
check "$([ $DOCKER = yes ]; echo $?)" "python:3.12-slim available for the second interpreter"

step "3. PR tests: test_basis_policy (5) and test_navcoin.test_basis_policy_nav_and_invariants on base, red, head, merge"
NAVCMD='import tests.test_navcoin as t; t.test_basis_policy_nav_and_invariants(); print("navcoin basis test: passed")'
run_in() { # <tree> <runner> <out> <python args...>
  local t=$1 r=$2 o=$3; shift 3
  if [ "$r" = host ]; then
    (cd "$SCR/$t" && PYTHONPATH=python python3 -B "$@") > "$o" 2>&1
  else
    docker run --rm --network none --user "$(id -u):$(id -g)" -e PYTHONPATH=python -e PYTHONDONTWRITEBYTECODE=1 \
      -v "$SCR/$t:/w:ro" -w /w "$IMG" python -B "$@" > "$o" 2>&1
  fi
}
bad() { grep -E '\.\.\. (FAIL|ERROR)$' "$1" | awk '{print $1}' | sort -u | tr '\n' ' ' | sed 's/ $//'; }
RUNNERS=host; [ $DOCKER = yes ] && RUNNERS="host docker"
for r in $RUNNERS; do
  for t in base red head merge; do
    o="$SCR/$t.$r"
    if [ -f "$SCR/$t/$NEWT" ]; then
      run_in "$t" "$r" "$o.unit.txt" -m unittest -v tests.test_basis_policy; urc=$?
      red < "$o.unit.txt" | sed "s/^/SUITE $t $r | /"
      echo "EXIT $t $r test_basis_policy rc=$urc $(grep -E '^Ran ' "$o.unit.txt") / $(tail -1 "$o.unit.txt") / failing=[$(bad "$o.unit.txt")]"
      eval "U_${t}_${r}=$urc"
    else
      echo "EXIT $t $r test_basis_policy: absent at this tree"; eval "U_${t}_${r}=absent"
    fi
    run_in "$t" "$r" "$o.nav.txt" -c "$NAVCMD"; nrc=$?
    red < "$o.nav.txt" | tail -4 | sed "s/^/NAV $t $r | /"
    echo "EXIT $t $r navcoin basis test rc=$nrc"
    eval "N_${t}_${r}=$nrc"
  done
  eval "ub=\$U_base_$r uh=\$U_head_$r um=\$U_merge_$r ur=\$U_red_$r nb=\$N_base_$r nr=\$N_red_$r nh=\$N_head_$r nm=\$N_merge_$r"
  # shellcheck disable=SC2154 # set by the eval above
  check "$([ "$ub" = absent ] && [ "$nb" = 0 ]; echo $?)" "$r: base has no test_basis_policy; its own navcoin basis test passes (rc=$nb)"
  # shellcheck disable=SC2154
  check "$([ "$uh" = 0 ] && grep -qE '^Ran 5 tests ' "$SCR/head.$r.unit.txt" && tail -1 "$SCR/head.$r.unit.txt" | grep -qx OK && [ "$nh" = 0 ]; echo $?)" \
    "$r: head: Ran 5, OK; navcoin basis test passes"
  # shellcheck disable=SC2154
  check "$([ "$um" = 0 ] && grep -qE '^Ran 5 tests ' "$SCR/merge.$r.unit.txt" && tail -1 "$SCR/merge.$r.unit.txt" | grep -qx OK && [ "$nm" = 0 ]; echo $?)" \
    "$r: head+main trial merge: Ran 5, OK; navcoin basis test passes"
  # shellcheck disable=SC2154
  check "$([ "$ur" != 0 ] && grep -qE '^Ran 5 tests ' "$SCR/red.$r.unit.txt" && tail -1 "$SCR/red.$r.unit.txt" | grep -qx 'FAILED (failures=4)' \
    && [ "$(bad "$SCR/red.$r.unit.txt")" = "test_delegation_above_balance_is_refused test_double_size_short_fails_the_band test_mainnet_stake_account test_one_to_one_hedge_passes" ] \
    && grep -q '^test_plain_wallet_is_unchanged .* ok$' "$SCR/red.$r.unit.txt"; echo $?)" \
    "$r: red (head tests on base code): FAILED (failures=4), exactly the 4 the PR names; plain-wallet test passes"
  # shellcheck disable=SC2154
  check "$([ "$nr" != 0 ] && grep -q '^AssertionError' "$SCR/red.$r.nav.txt"; echo $?)" \
    "$r: red: head's corrected navcoin fixture fails on the base code with AssertionError (rc=$nr)"
done
grep -E '^(FAIL|ERROR): ' "$SCR/red.host.unit.txt" | sed 's/^/RED /'
grep -nE '^(AssertionError|  File .*test_navcoin)' "$SCR/red.host.nav.txt" | red | sed 's/^/RED navcoin /'

step "4. the PR's mainnet account, recomputed offline from the two saved finalized reads"
for f in getBalance.json getAccountInfo.json reads.txt; do echo "SOLANA_FILE $(sha256sum < "$HERE/solana/$f" | cut -c1-64) solana/$f"; done
check "$([ "$(grep -c 'http=200' "$HERE/solana/reads.txt")" = 2 ] && grep -qx 'READS 2 fails=0' "$HERE/solana/reads.txt"; echo $?)" \
  "solana/reads.txt: exactly two reads, both HTTP 200"
py "$HERE/solana_check.py" "$HERE/solana" "$SCR/base" "$SCR/head" | red; src=${PIPESTATUS[0]}
check "$src" "solana_check.py SOLANA fails=0 (rc=$src)"

step "5. synthetic observations through evaluate() at base, head and merge (harness.py, compare.py)"
py "$HERE/harness.py" wants "$HERE/solana" > "$SCR/wants.jsonl"
for t in base head merge; do
  py "$HERE/harness.py" run "$SCR/$t" "$HERE/solana" > "$SCR/$t.cases.jsonl" 2> "$SCR/$t.cases.err"; rc=$?
  check "$([ $rc = 0 ] && [ ! -s "$SCR/$t.cases.err" ]; echo $?)" "harness ran at $t ($(wc -l < "$SCR/$t.cases.jsonl") cases, rc=$rc, empty stderr)"
done
NCASES=$(wc -l < "$SCR/wants.jsonl")
check "$([ "$NCASES" -ge 40 ]; echo $?)" "at least 40 synthetic observation sets ($NCASES)"
py "$HERE/compare.py" "$SCR/wants.jsonl" "$SCR/base.cases.jsonl" "$SCR/head.cases.jsonl"; rc=$?
check "$rc" "compare.py mismatches=0: every base and head outcome equals the model (rc=$rc)"
check "$(cmp -s "$SCR/head.cases.jsonl" "$SCR/merge.cases.jsonl"; echo $?)" "trial-merge results byte-identical to head"
echo "sha256 base.cases.jsonl $(sha256sum < "$SCR/base.cases.jsonl" | cut -c1-64)"
echo "sha256 head.cases.jsonl $(sha256sum < "$SCR/head.cases.jsonl" | cut -c1-64)"

step "6. both refusal rules and the policy identity, with file:line"
lines "$HEAD" "$BP" 76 91
lines "$HEAD" "$BP" 106 106
lines "$BASE" "$BP" 88 91
lines "$HEAD" "$READER" 115 118
check "$(git -C "$REPO" show "$HEAD:$BP" | sed -n '86p' | grep -qx '    if delegated > balance:' \
  && git -C "$REPO" show "$HEAD:$BP" | sed -n '87p' | grep -qx '        raise ValueError(' \
  && git -C "$REPO" show "$HEAD:$BP" | sed -n '91p' | grep -qx '    return balance'; echo $?)" \
  "rule 1 (PR): $BP:86-91 at head refuses delegated > balance with ValueError, else values the account at balance"
check "$(git -C "$REPO" show "$HEAD:$READER" | sed -n '116,117p' | tr -d ' \n' | grep -qxF 'ifparsed.delegated_lamports>lamports{returnErr(ProgramError::InvalidAccountData);'; echo $?)" \
  "rule 2 (reader): $READER:116-117 refuses delegated_lamports > lamports with InvalidAccountData (same strict >)"
check "$(grep -c '^CASE c0[123] equal .*head: lamports=.*\[MATCH\]' < <(py "$HERE/compare.py" "$SCR/wants.jsonl" "$SCR/base.cases.jsonl" "$SCR/head.cases.jsonl") | grep -qx 3; echo $?)" \
  "boundary delegation == balance is accepted at head (cases c01-c03), as the reader's strict > accepts it"
py "$HERE/policyhash.py" "$SCR/base" "$SCR/head"; rc=$?
check "$rc" "policyhash.py POLICYHASH fails=0: descriptor/hash code identical, same digests, equal to independent SHA3-384 (rc=$rc)"

step "7. mutants of _account_lamports / the sum (mutants.py): PR tests vs this harness"
py "$HERE/mutants.py" list | sed 's/^/MUTANT /'
killed=0; total=0; harness_only=""; pr_only=""
for id in $(py "$HERE/mutants.py" list | cut -f1); do
  M="$SCR/mut-$id"; mkdir -p "$M"; cp -a "$SCR/head/." "$M/"
  py "$HERE/mutants.py" apply "$M/$BP" "$id" || { check 1 "$id applied"; continue; }
  py -m py_compile "$M/$BP" 2>/dev/null || { check 1 "$id compiles"; continue; }
  total=$((total + 1))
  (cd "$M" && PYTHONPATH=python python3 -B -m unittest -v tests.test_basis_policy) > "$M.unit.txt" 2>&1; urc=$?
  (cd "$M" && PYTHONPATH=python python3 -B -c "$NAVCMD") > "$M.nav.txt" 2>&1; nrc=$?
  py "$HERE/harness.py" run "$M" "$HERE/solana" > "$M.cases.jsonl" 2> "$M.cases.err"
  hx=$(py -c '
import json, sys
a = [json.loads(l) for l in open(sys.argv[1], encoding="utf-8")]
b = {r["id"]: r for r in map(json.loads, open(sys.argv[2], encoding="utf-8"))}
d = [r["id"] for r in a if b.get(r["id"], {}).get("result") != r["result"]]
print(len(d), ",".join(d))' "$SCR/head.cases.jsonl" "$M.cases.jsonl")
  hn=${hx%% *}; hids=${hx#* }
  pr="unit_rc=$urc failing=[$(bad "$M.unit.txt" | tr ' ' ',')] navcoin_rc=$nrc"
  if [ "$urc" != 0 ] || [ "$nrc" != 0 ]; then prk=yes; else prk=no; fi
  if [ "$hn" != 0 ]; then hk=yes; else hk=no; fi
  by=none
  # shellcheck disable=SC2100 # by= takes a word, not arithmetic
  if [ $prk = yes ] && [ $hk = yes ]; then by=both; elif [ $prk = yes ]; then by=pr-tests-only; elif [ $hk = yes ]; then by=harness-only; fi
  echo "MUTANT_RESULT $id pr_tests=$([ $prk = yes ] && echo KILLED || echo SURVIVED)($pr) harness=$([ $hk = yes ] && echo KILLED || echo SURVIVED)($hn/$NCASES cases differ from head: ${hids:--}) killed_by=$by"
  [ $by != none ] && killed=$((killed + 1))
  [ $by = harness-only ] && harness_only="$harness_only $id"
  [ $by = pr-tests-only ] && pr_only="$pr_only $id"
done
echo "MUTANTS killed=$killed of $total; killed only by this harness (PR test gaps):${harness_only:- none}; only by the PR tests:${pr_only:- none}"
check "$([ "$killed" = "$total" ] && [ "$total" -ge 6 ]; echo $?)" "every mutant killed (at least 6)"

step "8. cleanup"
git -C "$REPO" worktree remove --force "$WT" && echo "trial-merge worktree removed"
rm -rf "$SCR"/base "$SCR"/head "$SCR"/merge "$SCR"/red "$SCR"/mut-*
echo "scratch trees removed"
echo
echo "RESULT fails=$fails"
[ "$fails" = 0 ]
