#!/usr/bin/env bash
# Independent Linux review of postfiatorg/postfiatl1v2 PR #777 ("nav-proof-watch: fail the exit check when
# the USDC issuer has frozen the pfUSDC vault", fixes #774) at its merge base, its head, and its head
# trial-merged onto main.
# Usage: review-run.sh <postfiatl1v2 clone> <scratch dir>
#   <postfiatl1v2 clone>  any clone that has (or can fetch) the pinned commits
#   <scratch dir>         new or empty dir for the trees, the merge and the harness output
# Network: git fetch / ls-remote of the public repo and one unauthenticated GitHub API read of the PR
# state. The PR unittest suite runs on the host python3 (3.10 here) and, if docker and python:3.12-slim
# are present, again in that image with --network none. keccak.py, harness.py (real child processes
# against fake endpoints on 127.0.0.1) and mutants.py are stdlib-only and offline.
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8 PYTHONDONTWRITEBYTECODE=1

BASE=2449b304bb087eac56c1e31291bc5eea5d4d7a68   # merge base of the PR
HEAD=32ba6859ad2a6409b9b1c7bdee79bf939ee5cc98
MAIN=5119754781f4fbdc0f1d84fe2acfde0b76fee4fb   # main when the review was requested (ls-remote)
PR=777
API=https://api.github.com/repos/postfiatorg/postfiatl1v2/pulls/$PR
T=tools/nav-proof-watch
EC=$T/exit_capacity.py
TST=$T/test_nav_proof_watch.py
RM=$T/README.md
IMG=python:3.12-slim
HERE=$(cd "$(dirname "$0")" && pwd)

[ $# -eq 2 ] || { echo "usage: $0 <postfiatl1v2 clone> <scratch dir>" >&2; exit 2; }
for tool in git python3 curl tar diff grep sed sort awk sha256sum cmp; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
REPO=$(cd "$1" && pwd) || exit 2
mkdir -p "$2" && SCR=$(cd "$2" && pwd) || exit 2
[ -z "$(ls -A "$SCR")" ] || { echo "not empty: $SCR" >&2; exit 2; }
export GIT_CEILING_DIRECTORIES=$SCR

fails=0
check() { # <0|1> <text>
  if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi
}
step() { echo; echo "## $*"; }
py() { python3 -I -B "$@"; }
red() { sed "s|$SCR|<scratch>|g; s|$HERE|<bundle>|g; s|$REPO|<l1v2>|g; s|$HOME|<home>|g"; }

echo "pr777 usdc freeze gate review run - $(date -u +%FT%TZ)"
echo "base $BASE"
echo "head $HEAD"
echo "main $MAIN"
echo "host python: $(python3 --version 2>&1) ($(command -v python3))"
echo "git: $(git --version)"

step "1. pins, PR state, PR diff"
git -C "$REPO" fetch -q origin "+refs/heads/main:refs/remotes/origin/main" "+refs/pull/$PR/head:refs/remotes/origin/pr$PR" \
  || echo "fetch failed (using local objects)"
git -C "$REPO" fetch -q origin "$MAIN" 2>/dev/null || true
LS=$(git -C "$REPO" ls-remote origin refs/heads/main "refs/pull/$PR/head")
while read -r line; do echo "ls-remote $line"; done <<<"$LS"
REMOTE_HEAD=$(awk -v r="refs/pull/$PR/head" '$2 == r {print $1}' <<<"$LS")
REMOTE_MAIN=$(awk '$2 == "refs/heads/main" {print $1}' <<<"$LS")
check "$([ "$REMOTE_HEAD" = "$HEAD" ]; echo $?)" "refs/pull/$PR/head = pinned head"
STATE=$(curl -fsS --max-time 20 "$API" 2>/dev/null | py -c '
import json, sys
p = json.load(sys.stdin)
print(p["state"], "merged=" + str(p["merged"]).lower(), "base_ref=" + p["base"]["ref"], "head_sha=" + p["head"]["sha"])' 2>/dev/null)
echo "PR_STATE ${STATE:-unavailable (GitHub API not reachable or rate-limited)}"
for c in "$BASE" "$HEAD" "$MAIN"; do
  check "$([ "$(git -C "$REPO" cat-file -t "$c" 2>/dev/null)" = commit ]; echo $?)" "$c is a commit in the clone"
done
MB=$(git -C "$REPO" merge-base "$MAIN" "$HEAD")
echo "merge-base(main $MAIN, head) = $MB; main is $(git -C "$REPO" rev-list --count "$BASE..$MAIN") commits ahead of it"
check "$([ "$MB" = "$BASE" ]; echo $?)" "merge-base of pinned main and head = pinned base"
if [ "$REMOTE_MAIN" = "$MAIN" ]; then echo "main today = pinned main"; else
  echo "NOTE main moved to $REMOTE_MAIN since the pin; pinned main is an ancestor: $(git -C "$REPO" merge-base --is-ancestor "$MAIN" "$REMOTE_MAIN" 2>/dev/null && echo yes || echo no)"
fi
git -C "$REPO" diff --numstat "$BASE" "$HEAD" | sed 's/^/NUMSTAT /'
check "$([ "$(git -C "$REPO" diff --numstat "$BASE" "$HEAD" | tr '\t' ' ' | tr '\n' ';')" = "3 1 $RM;44 1 $EC;71 2 $TST;" ]; echo $?)" \
  "PR = +3 -1 $RM, +44 -1 $EC, +71 -2 $TST, nothing else"
git -C "$REPO" diff "$BASE" "$HEAD" -- "$EC" | sed 's/^/DIFF /'
CHANGED=$(git -C "$REPO" diff --name-only "$BASE" "$MAIN" -- "$T" | tr '\n' ' ')
check "$([ -z "$CHANGED" ]; echo $?)" "main changed nothing under $T since the merge base (${CHANGED:-none})"

step "2. head merged onto pinned main (scratch clone, fixed identity and dates)"
git clone -q --shared --no-checkout "$REPO" "$SCR/merge" && git -C "$SCR/merge" checkout -q --detach "$MAIN"
MERGE_OUT=$(GIT_AUTHOR_NAME=review GIT_AUTHOR_EMAIL=review@invalid GIT_COMMITTER_NAME=review GIT_COMMITTER_EMAIL=review@invalid \
  GIT_AUTHOR_DATE=2026-12-16T00:00:00Z GIT_COMMITTER_DATE=2026-12-16T00:00:00Z \
  git -C "$SCR/merge" merge --no-ff --no-edit "$HEAD" 2>&1); mrc=$?
red <<<"$MERGE_OUT" | sed 's/^/MERGE /'
check "$mrc" "git merge --no-ff of head into main: clean (exit 0, no conflicts)"
MTREE=$(git -C "$SCR/merge" rev-parse 'HEAD^{tree}')
echo "merged tree $MTREE (local merge commit $(git -C "$SCR/merge" rev-parse HEAD), parents $(git -C "$SCR/merge" log -1 --format=%P HEAD))"
check "$([ "$(git -C "$SCR/merge" diff --name-only "$MAIN" HEAD | tr '\n' ' ')" = "$RM $EC $TST " ]; echo $?)" \
  "merged tree differs from main only in the PR's three files"

step "3. trees, interpreters, file hashes"
for t in base head merged; do
  mkdir -p "$SCR/$t"
  case $t in base) src=$BASE;; head) src=$HEAD;; merged) src=$MTREE;; esac
  git -C "$SCR/merge" archive "$src" "$T" | tar -x -C "$SCR/$t"
done
mkdir -p "$SCR/red"; cp -a "$SCR/base/." "$SCR/red/"; cp "$SCR/head/$TST" "$SCR/red/$TST"
check "$(cmp -s "$SCR/red/$EC" "$SCR/base/$EC"; echo $?)" "red tree = base $T + head $TST"
for t in base head merged; do
  for f in "$EC" "$TST" "$RM"; do echo "SHA256 $t $(sha256sum < "$SCR/$t/$f" | cut -c1-64) $f"; done
done
check "$(diff -r "$SCR/head/$T" "$SCR/merged/$T" >/dev/null; echo $?)" "$T identical at head and merged"
DOCKER=no
if command -v docker >/dev/null && docker image inspect "$IMG" >/dev/null 2>&1; then
  DOCKER=yes
  echo "docker image $IMG: $(docker image inspect "$IMG" --format '{{.Id}}') $(docker run --rm --network none "$IMG" python --version 2>&1)"
else
  echo "docker image $IMG not available: the 3.12 pass is skipped (host python only)"
fi
PYV=$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')

step "4. PR unittest suite: base, head, merged, red (head tests against the base tool)"
suite() { # <tree> <runner host|docker>; unittest stderr in $SCR/<tree>.<runner>.txt; sets SUITE_RC
  local t=$1 r=$2
  if [ "$r" = host ]; then
    (cd "$SCR/$t/$T" && python3 -B -m unittest -v test_nav_proof_watch) > "$SCR/$t.$r.out" 2> "$SCR/$t.$r.txt"
  else
    docker run --rm --network none --user "$(id -u):$(id -g)" -e PYTHONDONTWRITEBYTECODE=1 \
      -v "$SCR/$t:/w:ro" -w "/w/$T" "$IMG" python -B -m unittest -v test_nav_proof_watch > "$SCR/$t.$r.out" 2> "$SCR/$t.$r.txt"
  fi
  SUITE_RC=$?
  red < "$SCR/$t.$r.txt" | sed "s/^/SUITE $t $r | /"
}
bad() { grep -E '^(FAIL|ERROR): ' "$1" | awk '{print $2}' | sort -u | tr '\n' ' ' | sed 's/ $//'; }
NEWT="test_blacklisted_vault_fails_issuer_freeze_gate test_paused_usdc_token_fails_issuer_freeze_gate test_unreadable_freeze_answer_exits_4 test_unfrozen_vault_passes_issuer_freeze_gate"
RED_BAD="test_blacklisted_vault_fails_issuer_freeze_gate test_paused_usdc_token_fails_issuer_freeze_gate test_selectors_match_cast_derivation test_unfrozen_vault_passes_issuer_freeze_gate test_unreadable_freeze_answer_exits_4"
RUNNERS=host; [ $DOCKER = yes ] && RUNNERS="host docker"
for r in $RUNNERS; do
  lbl="$r(py$([ "$r" = host ] && echo "$PYV" || echo 3.12))"
  declare -A RC=()
  for t in base head merged red; do suite "$t" "$r"; RC[$t]=$SUITE_RC; done
  for t in base head merged red; do
    echo "TESTS $t $lbl: $(grep -E '^Ran ' "$SCR/$t.$r.txt") / $(tail -1 "$SCR/$t.$r.txt") / rc=${RC[$t]} / failing=[$(bad "$SCR/$t.$r.txt")]"
  done
  check "$([ "${RC[base]}" = 0 ] && grep -qE '^Ran 30 tests ' "$SCR/base.$r.txt" && tail -1 "$SCR/base.$r.txt" | grep -qx OK; echo $?)" \
    "$lbl: base: Ran 30, OK"
  for t in head merged; do
    check "$([ "${RC[$t]}" = 0 ] && grep -qE '^Ran 34 tests ' "$SCR/$t.$r.txt" && tail -1 "$SCR/$t.$r.txt" | grep -qx OK; echo $?)" \
      "$lbl: $t: Ran 34 (30 existing + 4 new), OK"
  done
  for n in $NEWT; do
    check "$(grep -qE "^$n .*\.\.\. ok$" "$SCR/head.$r.txt" && ! grep -qE "^$n " "$SCR/base.$r.txt"; echo $?)" "$lbl: $n: new at head (absent at base), ok"
  done
  check "$([ "${RC[red]}" != 0 ] && grep -qE '^Ran 34 tests ' "$SCR/red.$r.txt" && tail -1 "$SCR/red.$r.txt" | grep -qx 'FAILED (failures=6, errors=2)' \
    && [ "$(bad "$SCR/red.$r.txt")" = "$RED_BAD" ]; echo $?)" \
    "$lbl: red: Ran 34, FAILED (failures=6, errors=2) = exactly the 4 new tests + the extended selector test"
  check "$([ "$(grep -cE "^FAIL: test_unreadable_freeze_answer_exits_4 " "$SCR/red.$r.txt")" = 4 ]; echo $?)" \
    "$lbl: red: test_unreadable_freeze_answer_exits_4 fails in all 4 subtests (base exits 0 on every unreadable answer)"
  check "$(grep -q "ValueError: selector not pre-derived for isBlacklisted(address)" "$SCR/red.$r.txt" \
    && grep -q "KeyError: 'usdc_issuer_freeze'" "$SCR/red.$r.txt"; echo $?)" \
    "$lbl: red errors = base selector() refusing isBlacklisted(address) and the missing usdc_issuer_freeze gate"
done

step "5. selectors: stdlib Keccak-256 (keccak.py) against published vectors, then the PR's constants"
py "$HERE/keccak.py"; check $? "$PYV: keccak.py KECCAK fails=0"
if [ $DOCKER = yes ]; then
  docker run --rm --network none --user "$(id -u):$(id -g)" -v "$HERE:/b:ro" "$IMG" python -I -B /b/keccak.py | sed 's/^/py3.12 /'
  check "${PIPESTATUS[0]}" "3.12: keccak.py KECCAK fails=0"
fi
git -C "$REPO" show "$HEAD:$EC" | grep -n '' | sed -n '90,101p;112,114p' | sed "s|^|LINE head $EC:|"

step "6. real-child-process harness at base, head and merged (harness.py)"
py "$HERE/harness.py" wants > "$SCR/wants.jsonl"
NCASES=$(wc -l < "$SCR/wants.jsonl")
check "$([ "$NCASES" -ge 40 ]; echo $?)" "at least 40 cases ($NCASES)"
for t in base head merged; do
  py "$HERE/harness.py" run "$SCR/$t" > "$SCR/$t.cases.jsonl" 2> "$SCR/$t.cases.err"; rc=$?
  check "$([ $rc = 0 ] && [ ! -s "$SCR/$t.cases.err" ] && [ "$(wc -l < "$SCR/$t.cases.jsonl")" = "$NCASES" ]; echo $?)" \
    "$PYV: harness ran at $t ($(wc -l < "$SCR/$t.cases.jsonl") cases, empty stderr)"
done
py "$HERE/harness.py" compare "$SCR/wants.jsonl" "$SCR/base.cases.jsonl" "$SCR/head.cases.jsonl" "$SCR/merged.cases.jsonl"; rc=$?
check "$rc" "$PYV: compare: base, head and merged equal their written wants (merged = head wants)"
if [ $DOCKER = yes ]; then
  docker run --rm --network none --user "$(id -u):$(id -g)" -v "$HERE:/b:ro" -v "$SCR/head:/t:ro" "$IMG" \
    python -I -B /b/harness.py run /t > "$SCR/head312.cases.jsonl" 2> "$SCR/head312.cases.err"; rc=$?
  check "$([ $rc = 0 ] && [ ! -s "$SCR/head312.cases.err" ]; echo $?)" "3.12: harness ran at head ($(wc -l < "$SCR/head312.cases.jsonl") cases)"
  check "$(cmp -s <(py -c 'import json,sys; [print(json.loads(l)["id"], json.loads(l)["label"]) for l in open(sys.argv[1])]' "$SCR/head.cases.jsonl") \
                  <(py -c 'import json,sys; [print(json.loads(l)["id"], json.loads(l)["label"]) for l in open(sys.argv[1])]' "$SCR/head312.cases.jsonl"); echo $?)" \
    "3.12: all $NCASES head labels identical to the $PYV run"
fi
for t in base head merged; do echo "sha256 $t.cases.jsonl $(sha256sum < "$SCR/$t.cases.jsonl" | cut -c1-64)"; done
echo "# head records with exit code, verdict line and stderr (every case)"
red < "$SCR/head.cases.jsonl" | sed 's/^/CASE head /'
echo "# base records (labels only)"
py -c 'import json,sys; [print(json.loads(l)["id"], json.loads(l)["label"]) for l in open(sys.argv[1])]' "$SCR/base.cases.jsonl" | sed 's/^/CASE base /'

step "7. mutants of the PR's gate (mutants.py): PR tests vs this harness"
py "$HERE/mutants.py" check "$SCR/head/$EC"; check $? "mutant self-test: each old text once at its head line, mutated file compiles"
py "$HERE/mutants.py" list | sed 's/^/MUTANT /'
killed=0; total=0; harness_only=""
for id in $(py "$HERE/mutants.py" list | cut -f1); do
  M="$SCR/mut-$id"; mkdir -p "$M"; cp -a "$SCR/head/." "$M/"
  py "$HERE/mutants.py" apply "$M/$EC" "$id" || { check 1 "$id applied"; continue; }
  diff -u "$SCR/head/$EC" "$M/$EC" | tail -n +3 | sed "s/^/MUTDIFF $id /"
  (cd "$M/$T" && python3 -B -m unittest -v test_nav_proof_watch) > "$M.suite.out" 2> "$M.suite.txt"; trc=$?
  py "$HERE/harness.py" run "$M" > "$M.cases.jsonl" 2> "$M.cases.err"
  pr=$(bad "$M.suite.txt" | tr ' ' ',')
  hx=$(py -c '
import json, sys
a = [json.loads(l) for l in open(sys.argv[1], encoding="utf-8")]
b = {r["id"]: r for r in map(json.loads, open(sys.argv[2], encoding="utf-8"))}
d = [r["id"] for r in a if b.get(r["id"], {}).get("label") != r["label"]]
print(len(d), ",".join(d) or "-")' "$SCR/head.cases.jsonl" "$M.cases.jsonl")
  hn=${hx%% *}; hids=${hx#* }
  echo "MUTANT_PRTESTS $id $(grep -E '^Ran ' "$M.suite.txt") / $(tail -1 "$M.suite.txt") / failing=[$pr]"
  echo "MUTANT_CASES $id differ_from_head=$hn/$NCASES [$hids]"
  py -c '
import json, sys
a = {r["id"]: r["label"] for r in map(json.loads, open(sys.argv[1], encoding="utf-8"))}
n = 0
for r in map(json.loads, open(sys.argv[2], encoding="utf-8")):
    cid, lab = r["id"], r["label"]
    if a.get(cid) != lab and n < 2:
        n += 1
        print("MUTANT_EXAMPLE %s %s head: %s | mutant: %s" % (sys.argv[3], cid, a.get(cid), lab))' \
    "$SCR/head.cases.jsonl" "$M.cases.jsonl" "$id"
  total=$((total + 1))
  by=none
  if [ "$trc" != 0 ] && [ "$hn" != 0 ]; then by=both; elif [ "$trc" != 0 ]; then by="pr-tests-only"; elif [ "$hn" != 0 ]; then by="harness-only"; fi
  echo "MUTANT_RESULT $id pr_tests=$([ "$trc" != 0 ] && echo "KILLED" || echo SURVIVED) harness=$([ "$hn" != 0 ] && echo "KILLED($hn/$NCASES)" || echo SURVIVED) killed_by=$by"
  [ $by != none ] && killed=$((killed + 1))
  [ $by = harness-only ] && harness_only="$harness_only $id"
done
echo "MUTANTS killed=$killed of $total; killed only by this harness (PR test gaps):${harness_only:- none}"
check "$([ "$killed" = "$total" ] && [ "$total" -ge 6 ]; echo $?)" "every mutant killed (at least 6)"

step "8. cleanup"
rm -rf "$SCR"/base "$SCR"/head "$SCR"/merged "$SCR"/red "$SCR"/merge "$SCR"/mut-*
echo "scratch trees removed"
echo
echo "RESULT fails=$fails"
[ "$fails" = 0 ]
