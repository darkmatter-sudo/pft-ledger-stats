#!/usr/bin/env bash
# shellcheck disable=SC2001 # sed on a captured line is clearer here
# Independent Linux review of postfiatorg/postfiatl1v2 PR #769 ("Report the node's error, not the usage
# text, when a validator doctor command fails", fixes #768).
# Usage: review-run.sh <postfiatl1v2 clone> <scratch dir>
#   <postfiatl1v2 clone>  any clone that has (or can fetch) the pinned head and base
#   <scratch dir>         new or empty dir for the extracted trees and harness output
# Network: git fetch / ls-remote of the public repo and one unauthenticated GitHub API read of the PR
# state. Tests run on the host python3 and, if docker and the python:3.12-slim image are present, again
# in that image with --network none. Everything else is offline, stdlib-only Python; the node is not
# built or run: its usage text is rebuilt from the pinned Rust source (usage_from_source.py).
# The doctor runs `git rev-parse HEAD` / `git status --short` in its tree. The extracted trees are not
# git checkouts (GIT_CEILING_DIRECTORIES stops the search at the scratch dir), so on the host git
# answers "fatal: not a git repository" with exit 128. The slim image has no git at all, so the
# container pass mounts a 3-line git shim that prints that same line and exits 128 (step 2 checks the
# host git gives exactly that).
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8 PYTHONDONTWRITEBYTECODE=1

BASE=2449b304bb087eac56c1e31291bc5eea5d4d7a68
HEAD=58975ad245345ec99c10e81e9ddd6ef785adc8ea
PR=769
API=https://api.github.com/repos/postfiatorg/postfiatl1v2/pulls/$PR
DOC=scripts/testnet-validator-doctor
NEWT=python/tests/test_validator_doctor_command_error.py
OLDT="python/tests/test_validator_doctor_latest_block.py python/tests/test_validator_doctor_node_state.py"
RS=crates/node/src/main_parts/runtime_helpers.rs
IMG=python:3.12-slim
HERE=$(cd "$(dirname "$0")" && pwd)

[ $# -eq 2 ] || { echo "usage: $0 <postfiatl1v2 clone> <scratch dir>" >&2; exit 2; }
for tool in git python3 curl tar diff grep sed sort awk sha256sum; do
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
red() { sed "s|$SCR|<scratch>|g; s|$HERE|<bundle>|g; s|$REPO|<l1v2>|g"; }

echo "pr769 doctor command-error review run - $(date -u +%FT%TZ)"
echo "base $BASE"
echo "head $HEAD"
echo "host python: $(python3 --version 2>&1) ($(command -v python3))"

step "1. pins, merge state, PR diff"
git -C "$REPO" fetch -q origin "+refs/heads/main:refs/remotes/origin/main" "+refs/pull/$PR/head:refs/remotes/origin/pr$PR" \
  || echo "fetch failed (using local objects)"
LS=$(git -C "$REPO" ls-remote origin refs/heads/main "refs/pull/$PR/head")
while read -r line; do echo "ls-remote $line"; done <<<"$LS"
REMOTE_HEAD=$(awk -v r="refs/pull/$PR/head" '$2 == r {print $1}' <<<"$LS")
REMOTE_MAIN=$(awk '$2 == "refs/heads/main" {print $1}' <<<"$LS")
check "$([ "$REMOTE_HEAD" = "$HEAD" ]; echo $?)" "refs/pull/$PR/head = pinned head"
STATE=$(curl -fsS --max-time 20 "$API" 2>/dev/null | py -c '
import json, sys
p = json.load(sys.stdin)
print(p["state"], "merged=" + str(p["merged"]).lower(), "merge_commit=" + str(p.get("merge_commit_sha")),
      "base_ref_sha=" + p["base"]["sha"], "head_sha=" + p["head"]["sha"])' 2>/dev/null)
echo "PR_STATE ${STATE:-unavailable (GitHub API not reachable or rate-limited)}"
MB=$(git -C "$REPO" merge-base "$BASE" "$HEAD")
echo "merge-base(base, head) = $MB"
check "$([ "$MB" = "$BASE" ]; echo $?)" "merge-base of head and pinned base = pinned base"
if [ "$REMOTE_MAIN" = "$BASE" ]; then
  echo "main = pinned base"
else
  echo "main moved to $REMOTE_MAIN; is pinned base an ancestor: $(git -C "$REPO" merge-base --is-ancestor "$BASE" "$REMOTE_MAIN" 2>/dev/null && echo yes || echo no)"
fi
case "$STATE" in *merged=true*) echo "NOTE PR is merged; the review stays on the pinned head/base above";; esac
git -C "$REPO" diff --numstat "$BASE" "$HEAD" | sed 's/^/NUMSTAT /'
check "$([ "$(git -C "$REPO" diff --numstat "$BASE" "$HEAD" | tr '\t' ' ' | tr '\n' ';')" = "173 0 $NEWT;8 0 $DOC;" ]; echo $?)" \
  "PR = +173 $NEWT and +8 -0 $DOC, nothing else"
git -C "$REPO" diff "$BASE" "$HEAD" -- "$DOC" | sed 's/^/DIFF /'
HUNKS=$(git -C "$REPO" diff -U0 "$BASE" "$HEAD" -- "$DOC" | grep -c '^@@')
check "$([ "$HUNKS" = 1 ] && git -C "$REPO" diff -U0 "$BASE" "$HEAD" -- "$DOC" | grep -q '^@@ -145,0 +146,8 @@ def run_command('; echo $?)" \
  "doctor diff is one hunk, 8 added lines inside run_command (redact_text and the rest unchanged)"

step "2. trees, interpreters, file hashes"
for t in base head; do
  mkdir -p "$SCR/$t"
  git -C "$REPO" archive "$([ $t = base ] && echo "$BASE" || echo "$HEAD")" "$DOC" python "$RS" | tar -x -C "$SCR/$t"
done
mkdir -p "$SCR/red"; cp -a "$SCR/base/." "$SCR/red/"; cp "$SCR/head/$NEWT" "$SCR/red/$NEWT"
check "$(cmp -s "$SCR/red/$DOC" "$SCR/base/$DOC"; echo $?)" "red tree = base doctor + head $NEWT"
for t in base head; do
  for f in "$DOC" $NEWT $OLDT "$RS"; do
    [ -f "$SCR/$t/$f" ] && echo "SHA256 $t $(sha256sum < "$SCR/$t/$f" | cut -c1-64) $f"
  done
done
for f in $OLDT "$RS"; do
  check "$(cmp -s "$SCR/base/$f" "$SCR/head/$f"; echo $?)" "$f identical at base and head"
done
check "$([ ! -e "$SCR/base/$NEWT" ]; echo $?)" "$NEWT does not exist at base"
GITMSG="fatal: not a git repository (or any of the parent directories): .git"
mkdir -p "$SCR/shim"
printf '#!/bin/sh\necho "%s" >&2\nexit 128\n' "$GITMSG" > "$SCR/shim/git"; chmod 755 "$SCR/shim/git"
sed 's/^/SHIM /' "$SCR/shim/git"
HOSTGIT=$(cd "$SCR/head" && git rev-parse HEAD 2>&1; echo "rc=$?")
echo "host git in the head tree: $(tr '\n' ' ' <<<"$HOSTGIT")"
check "$([ "$HOSTGIT" = "$GITMSG"$'\n'"rc=128" ]; echo $?)" "host git outside a checkout = the shim's answer (same line, exit 128)"
DOCKER=no
if command -v docker >/dev/null && docker image inspect "$IMG" >/dev/null 2>&1; then
  DOCKER=yes
  echo "docker image $IMG: $(docker image inspect "$IMG" --format '{{.Id}}') $(docker run --rm --network none "$IMG" python --version 2>&1)"
else
  echo "docker image $IMG not available: the container pass is skipped (host python only)"
fi

step "3. doctor tests at base, head and red (head tests against the base doctor)"
mkdir -p "$SCR/tmp"
suite() { # <tree> <runner host|docker> <files...> -> SUITE lines; sets SUITE_RC; output in $SCR/<tree>.<runner>.txt
  local t=$1 r=$2; shift 2
  if [ "$r" = host ]; then
    (cd "$SCR/$t" && TMPDIR="$SCR/tmp" PYTHONPATH=python python3 -B -m unittest -v "$@") > "$SCR/$t.$r.txt" 2>&1
  else
    docker run --rm --network none --user "$(id -u):$(id -g)" -e PYTHONPATH=python -e PYTHONDONTWRITEBYTECODE=1 \
      -e PATH=/shim:/usr/local/bin:/usr/bin:/bin -v "$SCR/shim:/shim:ro" -v "$SCR/$t:/w:ro" -w /w "$IMG" python -B -m unittest -v "$@" > "$SCR/$t.$r.txt" 2>&1
  fi
  SUITE_RC=$?
  red < "$SCR/$t.$r.txt" | sed "s/^/SUITE $t $r | /"
}
bad() { grep -E '\.\.\. (FAIL|ERROR)$' "$1" | awk '{print $1}' | sort -u | tr '\n' ' ' | sed 's/ $//'; }
NEWFAIL="test_error_lines_are_still_redacted test_error_text_containing_usage_is_kept test_every_failed_node_command_reports_both_error_lines test_usage_text_after_the_error_is_dropped test_warnings_before_the_error_are_kept"
RUNNERS=host; [ $DOCKER = yes ] && RUNNERS="host docker"
for r in $RUNNERS; do
  # shellcheck disable=SC2086 # OLDT is a list of two paths
  suite base "$r" $OLDT; B=$SUITE_RC
  # shellcheck disable=SC2086
  suite head "$r" "$NEWT" $OLDT; H=$SUITE_RC
  suite red "$r" "$NEWT"; R=$SUITE_RC
  for t in base head red; do
    echo "TESTS $t $r: $(grep -E '^Ran ' "$SCR/$t.$r.txt") / $(tail -1 "$SCR/$t.$r.txt") / failing=[$(bad "$SCR/$t.$r.txt")]"
  done
  check "$([ $B = 0 ] && grep -qE '^Ran 7 tests ' "$SCR/base.$r.txt" && tail -1 "$SCR/base.$r.txt" | grep -qx OK; echo $?)" \
    "$r: base, existing doctor tests: Ran 7, OK"
  check "$([ $H = 0 ] && grep -qE '^Ran 15 tests ' "$SCR/head.$r.txt" && tail -1 "$SCR/head.$r.txt" | grep -qx OK; echo $?)" \
    "$r: head, new + existing doctor tests: Ran 15, OK (green, no regression)"
  check "$([ $R != 0 ] && grep -qE '^Ran 8 tests ' "$SCR/red.$r.txt" && tail -1 "$SCR/red.$r.txt" | grep -qx 'FAILED (failures=11)' \
    && [ "$(bad "$SCR/red.$r.txt")" = "$NEWFAIL" ]; echo $?)" \
    "$r: red, new tests on the base doctor: Ran 8, FAILED (failures=11), exactly the 5 tests the PR names"
  check "$([ "$(grep -cE '^(ERROR):' "$SCR/red.$r.txt")" = 0 ]; echo $?)" "$r: red failures are assertion failures, no ERROR (no crash/import problem)"
done
grep -E '^(FAIL|ERROR): ' "$SCR/red.host.txt" | sort | uniq -c | sed 's/^/RED /'

step "4. the node's real usage text, rebuilt from $RS (usage_from_source.py)"
for t in base head; do py "$HERE/usage_from_source.py" "$SCR/$t" stats | sed "s/^/USAGE $t /"; done
mkdir -p "$SCR/usage"; py "$HERE/usage_from_source.py" "$SCR/head" write "$SCR/usage"
STATS=$(py "$HERE/usage_from_source.py" "$SCR/head" stats)
check "$(py -c '
import json, sys
d = {r["profile"]: r for r in map(json.loads, sys.stdin)}
ok = d["debug"]["lines"] == 418 and all(r["usage_lines"] == 1 and r["error_space_lines"] == 0 and r["error_anywhere"] == 0
                                        and r["contains_newline_usage_newline"] == 0 for r in d.values())
sys.exit(0 if ok else 1)' <<<"$STATS"; echo $?)" \
  "usage block (debug 418 lines, as the PR's --help count; release too): one 'usage:' line, no line starting 'error: ', no 'error:' at all"
git -C "$REPO" show "$BASE:crates/node/src/main_parts/cli_dispatch.rs" | grep -n '' | sed -n '516,527p' | sed 's/^/SRC cli_dispatch.rs:/'
check "$(git -C "$REPO" show "$BASE:crates/node/src/main_parts/cli_dispatch.rs" | sed -n '520,526p' | tr -d ' \n' \
  | grep -qF '}else{eprintln!("error:{error}");print_usage();}ifletErr(close_error)=close_result{eprintln!("error:{close_error}");}'; echo $?)" \
  "cli_dispatch.rs L520-L526 at base: error line, print_usage(), then the optional close error (the order the PR relies on)"

step "5. real-child-process harness at base and head (harness.py, compare.py)"
for t in base head; do
  py "$HERE/harness.py" "$SCR/$t" "$SCR/usage" "$SCR/pay-$t" run > "$SCR/$t.cases.jsonl" 2> "$SCR/$t.cases.err"; rc=$?
  check "$([ $rc = 0 ] && [ ! -s "$SCR/$t.cases.err" ]; echo $?)" "harness ran at $t ($(wc -l < "$SCR/$t.cases.jsonl") cases, empty stderr)"
done
py "$HERE/harness.py" "$SCR/head" "$SCR/usage" "$SCR/x" wants > "$SCR/wants.jsonl"
NCASES=$(wc -l < "$SCR/wants.jsonl")
check "$([ "$NCASES" -ge 60 ]; echo $?)" "at least 60 stdout/stderr shapes ($NCASES)"
py "$HERE/compare.py" "$SCR/wants.jsonl" "$SCR/base.cases.jsonl" "$SCR/head.cases.jsonl"; rc=$?
check "$rc" "compare.py fails=0 (every base and head result equals its written want)"
py -c '
import json, sys
for line in open(sys.argv[1], encoding="utf-8"):
    w = json.loads(line)
    if w["note"] or w["kind"] == "other":
        print("NOTE", w["id"], w["kind"], "-", w["note"] or "quoted usage: line in the error text, no node usage block after it")
' "$SCR/wants.jsonl"
echo "sha256 head.cases.jsonl $(sha256sum < "$SCR/head.cases.jsonl" | cut -c1-64)"
echo "sha256 base.cases.jsonl $(sha256sum < "$SCR/base.cases.jsonl" | cut -c1-64)"

step "6. mutants of run_command (mutants.py): PR doctor tests vs this harness"
py "$HERE/tests/test_mutants.py" "$SCR/head" 2>&1 | sed 's/^/SELFTEST /'
check "${PIPESTATUS[0]}" "mutant self-test: each old text once in head, mutated file compiles"
py "$HERE/mutants.py" list | sed 's/^/MUTANT /'
EQUIV=$(py -c 'import runpy, sys; print(" ".join(runpy.run_path(sys.argv[1])["EQUIVALENT"]))' "$HERE/mutants.py")
killed=0; nonequiv=0; harness_only=""
for id in $(py "$HERE/mutants.py" list | cut -f1); do
  M="$SCR/mut-$id"; mkdir -p "$M"; cp -a "$SCR/head/." "$M/"
  py "$HERE/mutants.py" apply "$M/$DOC" "$id" || { check 1 "$id applied"; continue; }
  # shellcheck disable=SC2086
  (cd "$M" && TMPDIR="$SCR/tmp" PYTHONPATH=python python3 -B -m unittest -v "$NEWT" $OLDT) > "$M.suite.txt" 2>&1; trc=$?
  py "$HERE/harness.py" "$M" "$SCR/usage" "$M.pay" run > "$M.cases.jsonl" 2> "$M.cases.err"
  pr=$(bad "$M.suite.txt" | tr ' ' ',')
  hx=$(py -c '
import json, sys
a = [json.loads(l) for l in open(sys.argv[1], encoding="utf-8")]
b = {r["id"]: r for r in map(json.loads, open(sys.argv[2], encoding="utf-8"))}
d = [r["id"] for r in a if b.get(r["id"], {}).get("result") != r["result"]]
print(len(d), ",".join(d[:4]) + (",..." if len(d) > 4 else ""))' "$SCR/head.cases.jsonl" "$M.cases.jsonl")
  hn=${hx%% *}; hids=${hx#* }
  if [ "$trc" != 0 ]; then prs="KILLED($pr)"; else prs=SURVIVED; fi
  if [ "$hn" != 0 ]; then hs="KILLED($hn/$NCASES cases differ from head: $hids)"; else hs=SURVIVED; fi
  by=none
  # shellcheck disable=SC2100 # by= takes a word, not arithmetic
  if [ "$trc" != 0 ]; then by=pr-tests; elif [ "$hn" != 0 ]; then by=harness-only; fi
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

step "7. the PR's 'Not in this PR' list, checked at the pinned base (and unchanged at head)"
claim() { # <file> <line> <fixed string expected on that line>
  local got; got=$(git -C "$REPO" show "$BASE:$1" | sed -n "$2p")
  echo "LINE base $1:$2: $(sed 's/^ *//' <<<"$got")"
  check "$([[ "$got" == *"$3"* ]] && [ "$(git -C "$REPO" show "$BASE:$1" | sha256sum)" = "$(git -C "$REPO" show "$HEAD:$1" | sha256sum)" ]; echo $?)" \
    "$1:$2 holds '$3' (file unchanged at head)"
}
claim scripts/block-byte-account-local 34 'result.stderr.strip()[-2000:]'
claim scripts/one-validator-off-local-check 48 'result.stderr.strip()[-2000:]'
claim scripts/native_campaign_driver.py 120 'completed.stderr[-500:]'
claim ops/b23/submit_transfer.py 53 'run.stderr[-500:]'
claim ops/b23/submit_asset_op.py 56 '(signed_run.stderr or "")[-600:]'
claim ops/b23/offer_op.py 53 '(signed_run.stderr or "")[-600:]'
echo "# the two side claims"
got=$(git -C "$REPO" show "$HEAD:$DOC" | sed -n 322p); echo "LINE head $DOC:322: $(sed 's/^ *//' <<<"$got")"
check "$([[ "$got" == *'(completed.stderr or completed.stdout).strip()[-500:]'* ]] \
  && git -C "$REPO" show "$HEAD:$DOC" | sed -n 312p | grep -qF '["journalctl"'; echo $?)" \
  "$DOC:322 (head numbering; base L314) is the journalctl reason [-500:], not a node command"
got=$(git -C "$REPO" show "$BASE:ops/release6/historical-transfer.py" | sed -n 19p); echo "LINE base ops/release6/historical-transfer.py:19: $(sed 's/^ *//' <<<"$got")"
check "$([[ "$got" == *"split('usage:')[0]"* ]]; echo $?)" "ops/release6/historical-transfer.py:19 already cuts at usage:"
echo "# not in the PR's list: another postfiat-node command whose stderr tail is shown"
got=$(git -C "$REPO" show "$BASE:ops/sol-live/exit_review.py" | sed -n 587p); echo "LINE base ops/sol-live/exit_review.py:587: $(sed 's/^ *//' <<<"$got")"
git -C "$REPO" show "$BASE:ops/sol-live/exit_review.py" | grep -n '' | sed -n '574,575p' | sed 's/^/LINE base ops\/sol-live\/exit_review.py:/'
check "$([[ "$got" == *"(result.stderr or '').strip()[-300:]"* ]] \
  && git -C "$REPO" show "$BASE:ops/sol-live/exit_review.py" | sed -n 574p | grep -qF '"governance-authorization-sign"' \
  && git -C "$REPO" show "$BASE:crates/node/src/main_parts/cli_dispatch_parts/group_03.rs" | sed -n 2697p | grep -qF '"governance-authorization-sign" =>'; echo $?)" \
  "ops/sol-live/exit_review.py:587 shows the last 300 chars of 'postfiat-node governance-authorization-sign' stderr (a 7th site)"

step "8. cleanup"
rm -rf "$SCR"/base "$SCR"/head "$SCR"/red "$SCR"/mut-* "$SCR"/pay-* "$SCR"/tmp "$SCR"/shim
echo "scratch trees removed"
echo
echo "RESULT fails=$fails"
[ "$fails" = 0 ]
