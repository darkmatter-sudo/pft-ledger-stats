#!/usr/bin/env bash
# Independent Linux review of postfiatorg/postfiatl1v2 PR #821 ("Measure monitor clock skew against
# each request, not the read order", bradsbots, fixes #805).
# Usage: review-run.sh <postfiatl1v2 clone> <scratch dir>
#   <postfiatl1v2 clone>  any clone that has (or can fetch) the pinned head, base and main
#   <scratch dir>         new or empty dir (under an exec-capable path) for trees, venv and output
# Network: git fetch / ls-remote of the public repo, one unauthenticated GitHub API read of the PR
# state, and in step 4 a throwaway image build (python:3.12-slim + Debian's git, so tests that call
# git work as in CI) and `pip install --require-hashes -r requirements-test.txt` into a venv. Tests run
# in that image with --network none, as this user (host /etc/passwd + /etc/group mounted read-only),
# in real git clones of base and head; the image is removed at the end of step 5. The harness runs on
# the host python3 and talks only to 127.0.0.1. No Rust build, no node, no devnet.
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N" (N = failed CHECK lines); exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8 PYTHONDONTWRITEBYTECODE=1

BASE=3fe5f55011e4af5ad185bbe72455d6824f6982ce   # merge base of head and main
HEAD=8b52107960c17a6c8a68f13436e113d117f3c3db   # PR head reviewed
MAIN=9636b309e1fab4521185a3aabf412557e8fbe246   # main for the trial merge
PR=821
API=https://api.github.com/repos/postfiatorg/postfiatl1v2/pulls/$PR
MON=scripts/testnet-monitor-snapshot
DOC=scripts/testnet-rpc-doctor
NEWT=python/tests/test_monitor_clock_skew.py
IMG=python:3.12-slim
TIMG=pr821-review-py:local   # throwaway: $IMG + git, built in step 4, removed in step 5
HERE=$(cd "$(dirname "$0")" && pwd)

[ $# -eq 2 ] || { echo "usage: $0 <postfiatl1v2 clone> <scratch dir>" >&2; exit 2; }
for tool in git python3 curl tar diff grep sed sort awk sha256sum docker; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
docker image inspect "$IMG" >/dev/null 2>&1 || { echo "missing docker image: $IMG" >&2; exit 2; }
REPO=$(cd "$1" && pwd) || exit 2
mkdir -p "$2" && SCR=$(cd "$2" && pwd) || exit 2
[ -z "$(ls -A "$SCR")" ] || { echo "not empty: $SCR" >&2; exit 2; }
chmod 755 "$SCR"
trap 'docker rmi -f "$TIMG" >/dev/null 2>&1' EXIT

fails=0
check() { # <0|1> <text>
  if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi
}
step() { echo; echo "## $*"; }
py() { python3 -I -B "$@"; }
red() { sed "s|$SCR|<scratch>|g; s|$HERE|<bundle>|g; s|$REPO|<l1v2>|g"; }
box() { # <tree dir> <cmd...>: run in the test image, no network, as this user
  docker run --rm --network none --memory 2g --user "$(id -u):$(id -g)" -v /etc/passwd:/etc/passwd:ro \
    -v /etc/group:/etc/group:ro -e HOME=/tmp -e PYTHONPATH=python -e PYTHONDONTWRITEBYTECODE=1 \
    -v "$SCR:/s" -w "/s/$1" "$TIMG" "${@:2}"
}

echo "pr821 monitor clock-skew review run - $(date -u +%FT%TZ)"
echo "base $BASE"
echo "head $HEAD"
echo "main $MAIN"
echo "bundle files: $(cd "$HERE" && sha256sum review-run.sh harness.py replay_doctor.py stub_sdk.py compare.py | awk '{printf "%s=%s ", $2, substr($1, 1, 16)}')"
echo "host python: $(python3 --version 2>&1)"

step "1. pins, PR state, diff, drift of the touched files"
git -C "$REPO" fetch -q origin "+refs/heads/main:refs/remotes/origin/main" "+refs/pull/$PR/head:refs/remotes/origin/pr$PR" \
  || echo "fetch failed (using local objects)"
LS=$(git -C "$REPO" ls-remote origin refs/heads/main "refs/pull/$PR/head")
while read -r line; do echo "ls-remote $line"; done <<<"$LS"
REMOTE_HEAD=$(awk -v r="refs/pull/$PR/head" '$2 == r {print $1}' <<<"$LS")
REMOTE_MAIN=$(awk '$2 == "refs/heads/main" {print $1}' <<<"$LS")
check "$([ "$REMOTE_HEAD" = "$HEAD" ]; echo $?)" "refs/pull/$PR/head = pinned head (PR head unchanged)"
check "$([ "$REMOTE_MAIN" = "$MAIN" ]; echo $?)" "refs/heads/main = pinned main (main unchanged)"
for c in "$BASE" "$HEAD" "$MAIN"; do echo "commit $(git -C "$REPO" cat-file -t "$c") $c"; done
STATE=$(curl -fsS --max-time 20 "$API" 2>/dev/null | py -c '
import json, sys
p = json.load(sys.stdin)
print(p["state"], "merged=" + str(p["merged"]).lower(), "draft=" + str(p["draft"]).lower(),
      "head_sha=" + p["head"]["sha"], "base_ref=" + p["base"]["ref"], "user=" + p["user"]["login"])' 2>/dev/null)
echo "PR_STATE ${STATE:-unavailable (GitHub API not reachable or rate-limited)}"
MB=$(git -C "$REPO" merge-base "$HEAD" "$MAIN")
echo "merge-base(head, main) = $MB"
check "$([ "$MB" = "$BASE" ]; echo $?)" "merge-base(head, main) = pinned base"
echo "main is $(git -C "$REPO" rev-list --count "$BASE..$MAIN") commits ahead of the base; head is $(git -C "$REPO" rev-list --count "$BASE..$HEAD") ahead"
TZ=UTC git -C "$REPO" log --date=iso-strict-local --format='PR_COMMIT %H %an %cd %s' "$BASE..$HEAD"
git -C "$REPO" diff --numstat "$BASE" "$HEAD" | sed 's/^/NUMSTAT /'
check "$([ "$(git -C "$REPO" diff --numstat "$BASE" "$HEAD" | tr '\t' ' ' | tr '\n' ';')" = "123 0 $NEWT;24 1 $MON;2 0 $DOC;" ]; echo $?)" \
  "PR = +123 $NEWT, +24 -1 $MON, +2 $DOC, nothing else"
git -C "$REPO" diff "$BASE" "$HEAD" -- "$MON" "$DOC" | sed 's/^/DIFF /'
DRIFT=$(git -C "$REPO" diff --name-only "$BASE" "$MAIN" -- "$MON" "$DOC" "$NEWT")
echo "DRIFT base..main in the 3 touched files: [${DRIFT}]"
check "$([ -z "$DRIFT" ]; echo $?)" "main changed none of the 3 touched files since the base"
git -C "$REPO" log --format='LAST_CHANGE %h %s' -1 "$MAIN" -- "$MON"
git -C "$REPO" log --format='LAST_CHANGE %h %s' -1 "$MAIN" -- "$DOC"

step "2. trial merge of the head onto main (scratch clone, not pushed)"
git clone -q --shared --no-checkout "$REPO" "$SCR/merge" && git -C "$SCR/merge" checkout -q --detach "$MAIN"
MERGE_OUT=$(cd "$SCR/merge" && GIT_AUTHOR_DATE=2026-12-20T00:00:00Z GIT_COMMITTER_DATE=2026-12-20T00:00:00Z \
  git -c user.name=review -c user.email=review@invalid merge --no-ff --no-edit "$HEAD" 2>&1); mrc=$?
red <<<"$MERGE_OUT" | sed 's/^/MERGE /'
echo "merge exit=$mrc"
check "$mrc" "git merge --no-ff $HEAD onto $MAIN: clean (exit 0)"
MTREE=$(git -C "$SCR/merge" rev-parse 'HEAD^{tree}')
echo "merged tree $MTREE (parents $(git -C "$SCR/merge" rev-parse HEAD^1) $(git -C "$SCR/merge" rev-parse HEAD^2))"
git -C "$SCR/merge" diff --name-status "$MAIN" HEAD | sed 's/^/MERGED_VS_MAIN /'
check "$([ "$(git -C "$SCR/merge" diff --name-only "$MAIN" HEAD | tr '\n' ' ')" = "$NEWT $MON $DOC " ]; echo $?)" \
  "merged tree differs from main only in the PR's 3 files"
for f in "$MON" "$DOC" "$NEWT"; do
  check "$([ "$(git -C "$SCR/merge" rev-parse "HEAD:$f")" = "$(git -C "$REPO" rev-parse "$HEAD:$f")" ]; echo $?)" \
    "$f identical in the merged tree and at head (blob $(git -C "$REPO" rev-parse "$HEAD:$f" | cut -c1-12))"
done

step "3. trees: base, head (git clones), merged, red (base + head test file), legacy (head snapshot + base doctor)"
for t in base head; do
  c=$([ $t = base ] && echo "$BASE" || echo "$HEAD")
  git clone -q --no-checkout "$REPO" "$SCR/$t" && git -C "$SCR/$t" checkout -q --detach "$c"
  echo "clone $t HEAD=$(git -C "$SCR/$t" rev-parse HEAD) status_lines=$(git -C "$SCR/$t" status --short | wc -l)"
  check "$([ "$(git -C "$SCR/$t" rev-parse HEAD)" = "$c" ] && [ -z "$(git -C "$SCR/$t" status --short)" ]; echo $?)" "$t clone at $c, clean"
done
mkdir -p "$SCR/merged" && git -C "$SCR/merge" archive HEAD | tar -x -C "$SCR/merged"
mkdir -p "$SCR/red" && git -C "$REPO" archive "$BASE" python scripts | tar -x -C "$SCR/red"
cp "$SCR/head/$NEWT" "$SCR/red/$NEWT"
mkdir -p "$SCR/legacy/scripts"
cp "$SCR/head/$MON" "$SCR/legacy/$MON"; cp "$SCR/base/$DOC" "$SCR/legacy/$DOC"
rm -rf "$SCR/merge"
chmod -R a+rX "$SCR"
for t in base head merged red legacy; do
  for f in "$MON" "$DOC" "$NEWT"; do
    [ -f "$SCR/$t/$f" ] && echo "SHA256 $t $(sha256sum < "$SCR/$t/$f" | cut -c1-64) $f"
  done
done
check "$([ ! -e "$SCR/base/$NEWT" ]; echo $?)" "$NEWT does not exist at base"
check "$(cmp -s "$SCR/red/$MON" "$SCR/base/$MON" && cmp -s "$SCR/red/$DOC" "$SCR/base/$DOC" && cmp -s "$SCR/red/$NEWT" "$SCR/head/$NEWT"; echo $?)" \
  "red = base scripts + the head test file"
check "$(cmp -s "$SCR/legacy/$MON" "$SCR/head/$MON" && cmp -s "$SCR/legacy/$DOC" "$SCR/base/$DOC"; echo $?)" \
  "legacy = head snapshot + base doctor (the base doctor writes no requested_unix_ms)"
check "$( ! grep -q requested_unix_ms "$SCR/base/$DOC" && [ "$(grep -c requested_unix_ms "$SCR/head/$DOC")" = 2 ]; echo $?)" \
  "requested_unix_ms: absent from the base doctor, 2 lines in the head doctor"

step "4. repo runner (CI: PYTHONPATH=python python -m pytest python/tests) in $IMG + git, --network none"
echo "image $IMG $(docker image inspect "$IMG" --format '{{.Id}}')"
check "$( ! docker image inspect "$TIMG" >/dev/null 2>&1; echo $?)" "no leftover $TIMG before the build"
mkdir -p "$SCR/img"
printf 'FROM %s\nRUN apt-get update -qq && apt-get install -y -qq --no-install-recommends git >/dev/null && rm -rf /var/lib/apt/lists/*\n' "$IMG" > "$SCR/img/Dockerfile"
sed 's/^/DOCKERFILE /' "$SCR/img/Dockerfile"
docker build -q -t "$TIMG" "$SCR/img" > "$SCR/build.txt" 2>&1; rc=$?
red < "$SCR/build.txt" | tail -3 | sed 's/^/BUILD /'
check "$rc" "throwaway image $TIMG built"
echo "image $TIMG $(docker image inspect "$TIMG" --format '{{.Id}}') $(docker run --rm --network none "$TIMG" git --version)"
echo "\$ python -m venv <scratch>/venv && pip install --require-hashes -r head/requirements-test.txt   (network)"
cmp -s "$SCR/base/requirements-test.txt" "$SCR/head/requirements-test.txt"; check $? "requirements-test.txt identical at base and head"
docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp -v "$SCR:/s" "$TIMG" sh -c \
  'python -m venv /s/venv && /s/venv/bin/pip install -q --disable-pip-version-check --require-hashes -r /s/head/requirements-test.txt' \
  > "$SCR/pip.txt" 2>&1; rc=$?
red < "$SCR/pip.txt" | sed 's/^/PIP /'
check "$rc" "venv + hash-locked test requirements installed"
box head /s/venv/bin/python -c 'import sys, pytest; print("VERSIONS python", sys.version.split()[0], "pytest", pytest.__version__)'
for t in base head; do
  echo "\$ cd $t && PYTHONPATH=python python -m pytest -q -p no:cacheprovider -rfE python/tests"
  box "$t" timeout 1500 /s/venv/bin/python -m pytest -q -p no:cacheprovider -rfE python/tests > "$SCR/$t.suite.txt" 2>&1
  echo "SUITE $t exit=$? $(tail -1 "$SCR/$t.suite.txt")"
  grep -E '^(FAILED|ERROR) ' "$SCR/$t.suite.txt" | red | sed "s/^/SUITE_BAD $t /"
done
sets() { grep -E '^(FAILED|ERROR) ' "$1" | awk '{print $2}' | sort -u; }
count() { tail -1 "$1" | grep -oE "[0-9]+ $2" | awk '{print $1}'; }
BP=$(count "$SCR/base.suite.txt" passed); HP=$(count "$SCR/head.suite.txt" passed)
echo "SUITE_COUNTS base passed=${BP:-?} head passed=${HP:-?}"
check "$([ -n "$BP" ] && [ "$BP" -gt 1000 ]; echo $?)" "base suite ran (passed=${BP:-none} > 1000, not an empty run)"
check "$(diff <(sets "$SCR/base.suite.txt") <(sets "$SCR/head.suite.txt") >/dev/null; echo $?)" \
  "head fails exactly the tests base fails ($(sets "$SCR/base.suite.txt" | wc -l) each): no regression"
check "$([ -n "$HP" ] && [ $((HP - BP)) -eq 4 ]; echo $?)" "head passes base's passing tests + 4 (the new file): $BP -> $HP"
HBAD=$(grep -E '^(FAILED|ERROR) ' "$SCR/head.suite.txt")
check "$( ! grep -q test_monitor_clock_skew <<<"$HBAD"; echo $?)" \
  "no test of $NEWT fails at head in the full suite"

step "5. the PR's four tests: head, merged (green) and red (on the base snapshot/doctor)"
declare -A NEWRC
for t in head merged red; do
  echo "\$ cd $t && PYTHONPATH=python python -m pytest -v -p no:cacheprovider $NEWT"
  box "$t" /s/venv/bin/python -m pytest -v -p no:cacheprovider "$NEWT" > "$SCR/$t.new.txt" 2>&1; rc=$?
  grep -E '::test_| passed| failed' "$SCR/$t.new.txt" | red | sed "s/^/NEW $t /"
  echo "NEW $t exit=$rc"
  NEWRC[$t]=$rc
done
for t in head merged; do
  check "$([ "${NEWRC[$t]}" = 0 ] && grep -qE '^=+ 4 passed in' <<<"$(tail -1 "$SCR/$t.new.txt")"; echo $?)" "$t: 4 passed"
done
REDF=$(grep -E '^FAILED ' "$SCR/red.new.txt" | awk '{print $2}' | sed 's/.*:://' | sort | tr '\n' ' ')
echo "RED failing: $REDF"
check "$([ "${NEWRC[red]}" = 1 ] && grep -qE '^=+ 3 failed, 1 passed in' <<<"$(tail -1 "$SCR/red.new.txt")" \
  && [ "$REDF" = "test_clock_six_seconds_ahead_is_critical_when_read_time_hides_it test_endpoint_without_metrics_does_not_bring_back_read_time test_six_validators_on_one_clock_read_in_turn_have_no_skew " ]; echo $?)" \
  "red: 3 failed (the 3 behaviour tests), 1 passed (the guard test, passes on base by design)"
echo "# red assertion lines (pytest -v short tracebacks)"
grep -nE '^E +|^(FAILED) |test_monitor_clock_skew.py:[0-9]+: AssertionError' "$SCR/red.new.txt" | red | sed 's/^/RED_ASSERT /'
check "$([ "$(grep -cE '^E +AssertionError' "$SCR/red.new.txt")" = 3 ]; echo $?)" "red: each failure is an AssertionError (no import/collection error)"
docker rmi -f "$TIMG" >/dev/null 2>&1
check "$( ! docker image inspect "$TIMG" >/dev/null 2>&1; echo $?)" "throwaway image $TIMG removed"

step "6. six-endpoint harness: real doctor + real snapshot (live) and replayed reports (replay)"
py "$HERE/harness.py" "$SCR/head" "$SCR/x" wants > "$SCR/wants.jsonl"
NL=$(grep -c '"kind": "live"' "$SCR/wants.jsonl"); NR=$(grep -c '"kind": "replay"' "$SCR/wants.jsonl")
echo "cases: live=$NL replay=$NR"
for t in base head merged legacy; do
  kinds=live,replay; [ $t = legacy ] && kinds=live
  echo "\$ PR821_KINDS=$kinds harness.py <scratch>/$t <scratch>/hw-$t run"
  PR821_KINDS=$kinds py "$HERE/harness.py" "$SCR/$t" "$SCR/hw-$t" run > "$SCR/$t.cases.jsonl" 2> "$SCR/$t.cases.err"; rc=$?
  n=$(wc -l < "$SCR/$t.cases.jsonl")
  want=$((NL + NR)); [ $t = legacy ] && want=$NL
  check "$([ $rc = 0 ] && [ ! -s "$SCR/$t.cases.err" ] && [ "$n" = "$want" ]; echo $?)" "harness ran on $t: $n cases, exit 0, empty stderr"
  red < "$SCR/$t.cases.err" | head -5 | sed "s/^/HARNESS_ERR $t /"
done
echo "# per-case raw rows (head): label = <clock class>|<rule matched>; rows = per-endpoint observed/requested/latency/offset"
py -c '
import json, sys
for line in open(sys.argv[1], encoding="utf-8"):
    r = json.loads(line)
    print("ROW head %s %s skew=%s true=%s observed_spread=%s offset_spread=%s exit=%s secs=%s" % (
        r["id"], r["label"], r["skew_ms"], r["true_skew_ms"], r["observed_spread"], r["offset_spread"], r["exit"], r["secs"]))
    for e in r["rows"]:
        print("ROW head %s   %s ok=%s observed=%s requested=%s latency_ms=%s offset=%s" % (
            r["id"], e["label"], e["call_ok"], e["observed"], e["requested"], e["latency_ms"], e["offset"]))
' "$SCR/head.cases.jsonl"
echo "# base value of every case (read-order rule)"
py -c '
import json, sys
for line in open(sys.argv[1], encoding="utf-8"):
    r = json.loads(line)
    print("ROW base %s %s skew=%s observed_spread=%s offset_spread=%s exit=%s" % (
        r["id"], r["label"], r["skew_ms"], r["observed_spread"], r["offset_spread"], r["exit"]))
' "$SCR/base.cases.jsonl"
py "$HERE/compare.py" "$SCR/wants.jsonl" "$SCR/base.cases.jsonl" "$SCR/head.cases.jsonl" "$SCR/merged.cases.jsonl" "$SCR/legacy.cases.jsonl"
check $? "compare.py: every base/head/merged/legacy result equals its written want (fails=0)"
for t in base head merged legacy; do echo "sha256 $t.cases.jsonl $(sha256sum < "$SCR/$t.cases.jsonl" | cut -c1-64)"; done

step "7. cleanup"
rm -rf "${SCR:?}/base" "${SCR:?}/head" "${SCR:?}/merged" "${SCR:?}/red" "${SCR:?}/legacy" "${SCR:?}/venv" "${SCR:?}"/hw-*
echo "scratch trees removed"
echo
echo "RESULT fails=$fails"
[ "$fails" = 0 ]
