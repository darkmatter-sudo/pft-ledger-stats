#!/usr/bin/env bash
# Independent Linux review of postfiatorg/postfiatl1v2 PR #727 ("Write the monitor snapshot and alert when
# the RPC doctor finds a problem", fixes #724) at its base, its head, and its head merged onto main.
# Usage: review-run.sh <postfiatl1v2 clone> <scratch dir>
#   <postfiatl1v2 clone>  any clone that has (or can fetch) the pinned commits
#   <scratch dir>         new or empty dir for the trees, the merge and the harness output
# Network: git fetch / ls-remote of the public repo and one unauthenticated GitHub API read of the PR
# state. Tests run on the host python3 and, if docker and the python:3.12-slim image are present, again
# in that image with --network none. Everything else is offline, stdlib-only Python on 127.0.0.1; no
# node is built or run (the real doctor talks to harness.py's fake RPC servers through stub_sdk.py).
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8 PYTHONDONTWRITEBYTECODE=1

BASE=b8794b5979c5d8aa2c30bcf6d2a15f88e9f10535   # merge base of the PR (its base branch point)
HEAD=b9d77ce167d26d2d89fe32299183dd2a70985e8a
MAIN=2449b304bb087eac56c1e31291bc5eea5d4d7a68   # main when the review was requested
PR=727
API=https://api.github.com/repos/postfiatorg/postfiatl1v2/pulls/$PR
MON=scripts/testnet-monitor-snapshot
DOC=scripts/testnet-rpc-doctor
TST=python/tests/test_monitor_snapshot.py
RB=docs/runbooks/incident-response.md
FILES=("$MON" "$DOC" "$TST" "$RB")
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

echo "pr727 monitor doctor-failure review run - $(date -u +%FT%TZ)"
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
check "$([ "$(git -C "$REPO" diff --numstat "$BASE" "$HEAD" | tr '\t' ' ' | tr '\n' ';')" = "85 0 $TST;10 1 $MON;" ]; echo $?)" \
  "PR = +85 $TST and +10 -1 $MON, nothing else"
git -C "$REPO" diff "$BASE" "$HEAD" -- "$MON" | sed 's/^/DIFF /'
check "$([ "$(git -C "$REPO" diff -U0 "$BASE" "$HEAD" -- "$MON" | grep -c '^@@')" = 1 ] \
  && git -C "$REPO" diff -U0 "$BASE" "$HEAD" -- "$MON" | grep -q '^@@ -898 +898,10 @@ def main('; echo $?)" \
  "monitor diff is one hunk in main() (L898, -1 +10)"
CHANGED=$(git -C "$REPO" diff --name-only "$BASE" "$MAIN" -- "${FILES[@]}" | tr '\n' ' ')
check "$([ -z "$CHANGED" ]; echo $?)" "main changed none of ${FILES[*]} since the merge base (${CHANGED:-none})"

step "2. head merged onto pinned main (scratch clone, fixed identity and dates)"
git clone -q --shared --no-checkout "$REPO" "$SCR/merge" && git -C "$SCR/merge" checkout -q --detach "$MAIN"
MERGE_OUT=$(GIT_AUTHOR_NAME=review GIT_AUTHOR_EMAIL=review@invalid GIT_COMMITTER_NAME=review GIT_COMMITTER_EMAIL=review@invalid \
  GIT_AUTHOR_DATE=2026-12-16T00:00:00Z GIT_COMMITTER_DATE=2026-12-16T00:00:00Z \
  git -C "$SCR/merge" merge --no-ff --no-edit "$HEAD" 2>&1); mrc=$?
red <<<"$MERGE_OUT" | sed 's/^/MERGE /'
check "$mrc" "git merge --no-ff of head into main: clean (exit 0, no conflicts)"
MTREE=$(git -C "$SCR/merge" rev-parse 'HEAD^{tree}')
echo "merged tree $MTREE (merge commit $(git -C "$SCR/merge" rev-parse HEAD), parents $(git -C "$SCR/merge" log -1 --format=%P HEAD))"
git -C "$SCR/merge" diff --numstat "$MAIN" HEAD | sed 's/^/MERGED_VS_MAIN /'
check "$([ "$(git -C "$SCR/merge" diff --name-only "$MAIN" HEAD | tr '\n' ' ')" = "$TST $MON " ]; echo $?)" \
  "merged tree differs from main only in the PR's two files"

step "3. trees, interpreters, file hashes"
for t in base head merged; do
  mkdir -p "$SCR/$t"
  case $t in base) src=$BASE;; head) src=$HEAD;; merged) src=$MTREE;; esac
  git -C "$SCR/merge" archive "$src" "${FILES[@]}" | tar -x -C "$SCR/$t"
done
mkdir -p "$SCR/red"; cp -a "$SCR/base/." "$SCR/red/"; cp "$SCR/head/$TST" "$SCR/red/$TST"
check "$(cmp -s "$SCR/red/$MON" "$SCR/base/$MON"; echo $?)" "red tree = base monitor + head $TST"
for t in base head merged; do
  for f in "${FILES[@]}"; do echo "SHA256 $t $(sha256sum < "$SCR/$t/$f" | cut -c1-64) $f"; done
done
for f in "${FILES[@]}"; do
  check "$(cmp -s "$SCR/head/$f" "$SCR/merged/$f"; echo $?)" "$f identical at head and merged"
done
for f in $DOC $RB; do
  check "$(cmp -s "$SCR/base/$f" "$SCR/head/$f"; echo $?)" "$f identical at base and head"
done
DOCKER=no
if command -v docker >/dev/null && docker image inspect "$IMG" >/dev/null 2>&1; then
  DOCKER=yes
  echo "docker image $IMG: $(docker image inspect "$IMG" --format '{{.Id}}') $(docker run --rm --network none "$IMG" python --version 2>&1)"
else
  echo "docker image $IMG not available: the container pass is skipped (host python only)"
fi

step "4. monitor tests: base, head, merged, red (head tests against the base monitor)"
mkdir -p "$SCR/tmp"
suite() { # <tree> <runner host|docker> -> SUITE lines; sets SUITE_RC; unittest stderr in $SCR/<tree>.<runner>.txt
  # (the monitor's own prints go to stdout, kept apart in .out so they never split unittest's lines)
  local t=$1 r=$2
  if [ "$r" = host ]; then
    (cd "$SCR/$t" && TMPDIR="$SCR/tmp" PYTHONPATH=python python3 -B -m unittest -v "$TST") > "$SCR/$t.$r.out" 2> "$SCR/$t.$r.txt"
  else
    docker run --rm --network none --user "$(id -u):$(id -g)" -e PYTHONPATH=python -e PYTHONDONTWRITEBYTECODE=1 \
      -v "$SCR/$t:/w:ro" -w /w "$IMG" python -B -m unittest -v "$TST" > "$SCR/$t.$r.out" 2> "$SCR/$t.$r.txt"
  fi
  SUITE_RC=$?
  red < "$SCR/$t.$r.txt" | sed "s/^/SUITE $t $r | /"
  red < "$SCR/$t.$r.out" | sed "s/^/SUITE_STDOUT $t $r | /"
}
bad() { grep -E '\.\.\. (FAIL|ERROR)$' "$1" | awk '{print $1}' | sort -u | tr '\n' ' ' | sed 's/ $//'; }
NEWT="test_failed_rpc_doctor_report_still_writes_critical_snapshot_and_alert test_rpc_doctor_failure_without_report_still_raises_and_ignores_stale_report"
RED_ERR=test_failed_rpc_doctor_report_still_writes_critical_snapshot_and_alert
RUNNERS=host; [ $DOCKER = yes ] && RUNNERS="host docker"
for r in $RUNNERS; do
  declare -A RC=()
  for t in base head merged red; do suite "$t" "$r"; RC[$t]=$SUITE_RC; done
  for t in base head merged red; do
    echo "TESTS $t $r: $(grep -E '^Ran ' "$SCR/$t.$r.txt") / $(tail -1 "$SCR/$t.$r.txt") / failing=[$(bad "$SCR/$t.$r.txt")]"
  done
  check "$([ "${RC[base]}" = 0 ] && grep -qE '^Ran 15 tests ' "$SCR/base.$r.txt" && tail -1 "$SCR/base.$r.txt" | grep -qx OK; echo $?)" \
    "$r: base: Ran 15, OK"
  for t in head merged; do
    check "$([ "${RC[$t]}" = 0 ] && grep -qE '^Ran 17 tests ' "$SCR/$t.$r.txt" && tail -1 "$SCR/$t.$r.txt" | grep -qx OK; echo $?)" \
      "$r: $t: Ran 17 (15 existing + 2 new), OK"
  done
  for n in $NEWT; do
    check "$(grep -qE "^$n .*\.\.\. ok$" "$SCR/head.$r.txt" && ! grep -qE "^$n " "$SCR/base.$r.txt"; echo $?)" "$r: $n: new at head (absent at base), ok"
  done
  check "$([ "${RC[red]}" != 0 ] && grep -qE '^Ran 17 tests ' "$SCR/red.$r.txt" && tail -1 "$SCR/red.$r.txt" | grep -qx 'FAILED (errors=1)' \
    && [ "$(bad "$SCR/red.$r.txt")" = "$RED_ERR" ] && grep -q '^RuntimeError: command failed (scripts/testnet-rpc-doctor ' "$SCR/red.$r.txt"; echo $?)" \
    "$r: red: Ran 17, FAILED (errors=1) = $RED_ERR raising the base RuntimeError (the bug); the stale-report test passes on base too"
done

step "5. real-child-process harness at base, head and merged (harness.py, compare.py)"
for t in base head merged; do
  py "$HERE/harness.py" "$SCR/$t" "$SCR/h-$t" run > "$SCR/$t.cases.jsonl" 2> "$SCR/$t.cases.err"; rc=$?
  check "$([ $rc = 0 ] && [ ! -s "$SCR/$t.cases.err" ]; echo $?)" "harness ran at $t ($(wc -l < "$SCR/$t.cases.jsonl") cases, empty stderr)"
done
py "$HERE/harness.py" "$SCR/head" "$SCR/x" wants > "$SCR/wants.jsonl"
NCASES=$(wc -l < "$SCR/wants.jsonl")
check "$([ "$NCASES" -ge 40 ]; echo $?)" "at least 40 cases ($NCASES)"
py "$HERE/compare.py" "$SCR/wants.jsonl" "$SCR/base.cases.jsonl" "$SCR/head.cases.jsonl" "$SCR/merged.cases.jsonl"; rc=$?
check "$rc" "compare.py fails=0 (base, head and merged equal their written wants; every spooled alert meets the contract)"
for t in base head merged; do echo "sha256 $t.cases.jsonl $(sha256sum < "$SCR/$t.cases.jsonl" | cut -c1-64)"; done
echo "# one full head record (the PR's case: real doctor, one endpoint where nothing listens)"
grep '"id": "r02-healthy-closed"' "$SCR/head.cases.jsonl" | red | sed 's/^/RECORD head /'
grep '"id": "r10-healthy-emptyreply"' "$SCR/head.cases.jsonl" | red | sed 's/^/RECORD head /'

step "6. mutants of the PR hunk and the rule it relies on (mutants.py): PR tests vs this harness"
py "$HERE/tests/test_mutants.py" "$SCR/head" 2>&1 | sed 's/^/SELFTEST /'
check "${PIPESTATUS[0]}" "mutant self-test: each old text once in head, mutated file compiles"
py "$HERE/mutants.py" list | sed 's/^/MUTANT /'
EQUIV=$(py -c 'import runpy, sys; print(" ".join(runpy.run_path(sys.argv[1])["EQUIVALENT"]))' "$HERE/mutants.py")
killed=0; nonequiv=0; harness_only=""
for id in $(py "$HERE/mutants.py" list | cut -f1); do
  M="$SCR/mut-$id"; mkdir -p "$M"; cp -a "$SCR/head/." "$M/"
  py "$HERE/mutants.py" apply "$M/$MON" "$id" || { check 1 "$id applied"; continue; }
  diff -u "$SCR/head/$MON" "$M/$MON" | tail -n +3 | sed "s/^/MUTDIFF $id /"
  (cd "$M" && TMPDIR="$SCR/tmp" PYTHONPATH=python python3 -B -m unittest -v "$TST") > "$M.suite.out" 2> "$M.suite.txt"; trc=$?
  py "$HERE/harness.py" "$M" "$M.h" run > "$M.cases.jsonl" 2> "$M.cases.err"
  pr=$(bad "$M.suite.txt" | tr ' ' ',')
  hx=$(py -c '
import json, sys
a = [json.loads(l) for l in open(sys.argv[1], encoding="utf-8")]
b = {r["id"]: r for r in map(json.loads, open(sys.argv[2], encoding="utf-8"))}
d = [r["id"] + ":" + b[r["id"]]["label"] for r in a if b.get(r["id"], {}).get("label") != r["label"]]
print(len(d), ";".join(d) or "-")' "$SCR/head.cases.jsonl" "$M.cases.jsonl")
  hn=${hx%% *}; hids=${hx#* }
  echo "MUTANT_PRTESTS $id $(grep -E '^Ran ' "$M.suite.txt") / $(tail -1 "$M.suite.txt") / failing=[$pr]"
  echo "MUTANT_CASES $id differ_from_head=$hn $hids"
  if [ "$trc" != 0 ]; then prs="KILLED($pr)"; else prs=SURVIVED; fi
  if [ "$hn" != 0 ]; then hs="KILLED($hn/$NCASES)"; else hs=SURVIVED; fi
  by=none
  if [ "$trc" != 0 ]; then by="pr-tests"; elif [ "$hn" != 0 ]; then by="harness-only"; fi
  echo "MUTANT_RESULT $id pr_tests=$prs harness=$hs killed_by=$by"
  if [[ " $EQUIV " == *" $id "* ]]; then
    check "$([ $by = none ]; echo $?)" "$id (declared equivalent) survives the PR tests and all $NCASES cases"
  else
    nonequiv=$((nonequiv + 1))
    [ $by != none ] && killed=$((killed + 1))
    [ $by = harness-only ] && harness_only="$harness_only $id"
  fi
done
echo "MUTANTS non-equivalent killed=$killed of $nonequiv; killed only by this harness (PR test gaps):${harness_only:- none}"
check "$([ "$killed" = "$nonequiv" ] && [ "$killed" -ge 5 ]; echo $?)" "every non-equivalent mutant killed (at least 5)"

step "7. envelope contract: $RB vs $MON at the pinned head"
git -C "$REPO" show "$HEAD:$RB" | grep -n '' | sed -n '6,15p;25p;32p;35,39p' | sed "s|^|LINE head $RB:|"
git -C "$REPO" show "$HEAD:$MON" | grep -n '' | sed -n '183,189p;227,246p;570,571p;956,957p' | sed "s|^|LINE head $MON:|"
POL=$(git -C "$REPO" show "$HEAD:$MON" | sed -n '227,246p')
check "$(git -C "$REPO" show "$HEAD:$RB" | sed -n 14p | grep -qx '| critical | SEV-1 | 5 min | 10 min | 30 min |' \
  && grep -q '"severity": "SEV-1"' <<<"$POL" && grep -q '"acknowledge_within_minutes": 5,' <<<"$POL" \
  && grep -q '"incident_commander_within_minutes": 10,' <<<"$POL" && grep -q '"public_update_within_minutes": 30,' <<<"$POL"; echo $?)" \
  "$RB:14 critical row = $MON:228-236 (SEV-1, 5/10/30 min)"
check "$(git -C "$REPO" show "$HEAD:$RB" | sed -n 15p | grep -qx '| warning | SEV-2 | 15 min | 30 min | 120 min |' \
  && grep -q '"severity": "SEV-2"' <<<"$POL" && grep -q '"acknowledge_within_minutes": 15,' <<<"$POL" \
  && grep -q '"public_update_within_minutes": 120,' <<<"$POL"; echo $?)" \
  "$RB:15 warning row = $MON:237-245 (SEV-2, 15/30/120 min)"
check "$(git -C "$REPO" show "$HEAD:$RB" | sed -n 9p | grep -q 'postfiat.monitor-alert.v1' \
  && git -C "$REPO" show "$HEAD:$MON" | sed -n 184p | grep -q '"schema": "postfiat.monitor-alert.v1"'; echo $?)" \
  "$RB:9 schema postfiat.monitor-alert.v1 = $MON:184"
echo "# the doctor exit the PR relies on (quoted in the PR text as L794-L797 at $BASE)"
git -C "$REPO" show "$BASE:$DOC" | grep -n '' | sed -n '794,797p' | sed "s|^|LINE base $DOC:|"
check "$(git -C "$REPO" show "$BASE:$DOC" | sed -n 797p | grep -qx '    return 0 if report\["doctor_ok"\] else 1'; echo $?)" \
  "$DOC:797 at base: return 0 if report[\"doctor_ok\"] else 1 (report written at L795 first)"

step "8. cleanup"
rm -rf "$SCR"/base "$SCR"/head "$SCR"/merged "$SCR"/red "$SCR"/merge "$SCR"/mut-* "$SCR"/h-* "$SCR"/x "$SCR"/tmp
echo "scratch trees removed"
echo
echo "RESULT fails=$fails"
[ "$fails" = 0 ]
