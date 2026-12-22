#!/usr/bin/env bash
# Independent Linux review of postfiatorg/postfiatl1v2 PR #834 ("Run weekday BMNRC readings and defer
# stale market data", goodalexander). Scope as the author asks: the BMNRC operator changes
# (ops/b24-live/bmnrc_reading.py, test_bmnrc_reading.py, bmnrc-nav.{service,timer}, runbook section).
# Usage: review-run.sh <postfiatl1v2 clone> <scratch dir>
#   <postfiatl1v2 clone>  any clone of the public repo (the pinned commits are fetched by SHA)
#   <scratch dir>         new or empty dir on an exec-capable path
# Network: git fetch / ls-remote of the public repo, one unauthenticated GitHub API read of the PR, and in
# step 3 a throwaway image build (local python:3.12-slim + Debian git; the base image is never pulled) and
# `pip install` into a venv. Every test then runs in that image with --network none, as this user, on
# scratch trees. No issuer keys, wallet, RPC node, prover or Docker group access of the service is used.
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N" (N = failed CHECK lines); exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8 PYTHONDONTWRITEBYTECODE=1

HEAD=42692bac5bbada29c08a8c2d665a674346ba54ef   # PR head reviewed
BASE=530c970e23f39815e5979945a93b6f043ffcc31f   # PR base branch ops/nav-r14-issuer-rpc when requested
BASEREF=ops/nav-r14-issuer-rpc
PR=834
API=https://api.github.com/repos/postfiatorg/postfiatl1v2/pulls/$PR
L=ops/b24-live
CRYPTO=cryptography==51.0.1   # imported by bmnrc_reading.py, absent from requirements-test.txt (finding F1)
IMG=python:3.12-slim
TIMG=pr834-review-py:local     # throwaway: $IMG + git, built in step 3, removed at the end
HERE=$(cd "$(dirname "$0")" && pwd)

[ $# -eq 2 ] || { echo "usage: $0 <postfiatl1v2 clone> <scratch dir>" >&2; exit 2; }
for tool in git python3 curl grep sed sort awk sha256sum docker systemd-analyze mktemp; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
docker image inspect "$IMG" >/dev/null 2>&1 || { echo "missing local docker image: $IMG" >&2; exit 2; }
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
red() { sed "s|$SCR|<scratch>|g; s|$HERE|<bundle>|g; s|$REPO|<l1v2>|g; s|$HOME|<home>|g"; }
box() { # <tree dir> <cmd...>: run in the test image, no network, as this user, bundle at /b
  docker run --rm --network none --memory 2g --user "$(id -u):$(id -g)" -v /etc/passwd:/etc/passwd:ro \
    -v /etc/group:/etc/group:ro -e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 -e TZ=UTC \
    -e PYTHONPATH="/s/$1/$L:/b" -v "$SCR:/s" -v "$HERE:/b:ro" -w "/s/$1" "$TIMG" "${@:2}"
}
summary() { grep -E '^[0-9]+ (passed|failed)|^=+ .*(passed|failed|error).* =+$' "$1" | tail -1 | sed 's/^=* //; s/ =*$//'; }

echo "pr834 bmnrc schedule review run - $(date -u +%FT%TZ)"
echo "head $HEAD"
echo "base $BASE ($BASEREF)"
echo "bundle files: $(cd "$HERE" && sha256sum review-run.sh timer_week.py test_pr834_edges.py | awk '{printf "%s=%s ", $2, substr($1, 1, 16)}')"
echo "host: $(. /etc/os-release && echo "$PRETTY_NAME"), $(systemd-analyze --version | head -1), python $(python3 -c 'import platform; print(platform.python_version())'), docker $(docker version --format '{{.Server.Version}}' 2>/dev/null)"

step "1. pins and PR state"
git -C "$REPO" fetch -q origin "$HEAD" "$BASE" 2>/dev/null || echo "fetch by SHA failed (using local objects)"
LS=$(git -C "$REPO" ls-remote origin "refs/pull/$PR/head" "refs/heads/$BASEREF" refs/heads/main)
while read -r line; do echo "ls-remote $line"; done <<<"$LS"
check "$([ "$(awk -v r="refs/pull/$PR/head" '$2 == r {print $1}' <<<"$LS")" = "$HEAD" ]; echo $?)" "refs/pull/$PR/head = pinned head (PR unchanged)"
NOWBASE=$(awk -v r="refs/heads/$BASEREF" '$2 == r {print $1}' <<<"$LS")
echo "base branch now: ${NOWBASE:-gone} ($([ "$NOWBASE" = "$BASE" ] && echo "= pinned base" || echo "moved or deleted since the pin; the review uses the pinned base"))"
for c in "$HEAD" "$BASE"; do check "$([ "$(git -C "$REPO" cat-file -t "$c" 2>/dev/null)" = commit ]; echo $?)" "commit $c present"; done
STATE=$(curl -fsS --max-time 20 "$API" 2>/dev/null | python3 -I -c '
import json, sys
p = json.load(sys.stdin)
print(p["state"], "merged=" + str(p["merged"]).lower(), "draft=" + str(p["draft"]).lower(),
      "head_sha=" + p["head"]["sha"], "base_ref=" + p["base"]["ref"], "user=" + p["user"]["login"])' 2>/dev/null)
echo "PR_STATE ${STATE:-unavailable (GitHub API not reachable or rate-limited)}"
echo "\$ git diff --stat base head -- <the five BMNRC files>"
git -C "$REPO" diff --stat "$BASE" "$HEAD" -- $L/bmnrc_reading.py $L/test_bmnrc_reading.py $L/bmnrc-nav.service \
  $L/bmnrc-nav.timer docs/runbooks/b24-schwab-nav-reading.md
git -C "$REPO" log --format='PR_COMMIT %h %s' "$BASE..$HEAD"

step "2. trees: head, and base-reader (head with bmnrc_reading.py from the base)"
for t in head basereader; do
  git -C "$REPO" archive --format=tar --prefix="$t/" "$HEAD" | tar -x -C "$SCR" || { echo "archive failed"; exit 1; }
done
git -C "$REPO" show "$BASE:$L/bmnrc_reading.py" > "$SCR/basereader/$L/bmnrc_reading.py"
check "$(cmp -s "$SCR/head/$L/test_bmnrc_reading.py" "$SCR/basereader/$L/test_bmnrc_reading.py"; echo $?)" "basereader keeps the head test file"
check "$(git -C "$REPO" show "$BASE:$L/bmnrc_reading.py" | cmp -s - "$SCR/basereader/$L/bmnrc_reading.py"; echo $?)" "basereader bmnrc_reading.py = base blob"
echo "basereader reader sha256 $(sha256sum < "$SCR/basereader/$L/bmnrc_reading.py" | cut -c1-16), head reader $(sha256sum < "$SCR/head/$L/bmnrc_reading.py" | cut -c1-16)"

step "3. throwaway python image + venv; tool versions"
mkdir "$SCR/img"
IMGREF=$(docker image inspect "$IMG" --format '{{index .RepoDigests 0}}')
printf 'FROM %s\nRUN apt-get -o Acquire::http::Timeout=30 -o Acquire::Retries=3 update -qq && apt-get install -y -qq --no-install-recommends git >/dev/null && rm -rf /var/lib/apt/lists/*\n' "$IMGREF" > "$SCR/img/Dockerfile"
echo "image base: $IMGREF (local $IMG, id $(docker image inspect "$IMG" --format '{{.Id}}' | cut -c8-19); FROM pinned by digest)"
timeout 600 docker build -q --pull=false -t "$TIMG" "$SCR/img" > "$SCR/build.txt" 2>&1; rc=$?
check "$rc" "throwaway image built ($IMG + git)"
vbox() { timeout "$1" docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp -v "$SCR:/s" -w /s "$TIMG" sh -c "$2"; }
echo "\$ python -m venv venv && pip install --require-hashes -r head/requirements-test.txt   (network)"
vbox 900 'python -m venv /s/venv && /s/venv/bin/pip install -q --disable-pip-version-check --require-hashes -r /s/head/requirements-test.txt' > "$SCR/pip1.txt" 2>&1; rc=$?
red < "$SCR/pip1.txt" | sed 's/^/PIP /'
check "$rc" "hash-locked requirements-test.txt installed"
echo "\$ (F1 probe) the PR's pytest command with only requirements-test.txt installed"
box head /s/venv/bin/python -m pytest -q -p no:cacheprovider $L/test_bmnrc_reading.py > "$SCR/f1.txt" 2>&1; rc=$?
grep -E "ModuleNotFoundError|^[0-9]+ |error" "$SCR/f1.txt" | red | sed 's/^/F1 /' | head -4
check "$([ $rc -ne 0 ] && grep -q "No module named 'cryptography'" "$SCR/f1.txt"; echo $?)" "F1 reproduced: collection fails, cryptography not in requirements-test.txt (rc $rc)"
echo "\$ pip install $CRYPTO   (network; not hash-locked, version pinned)"
vbox 600 "/s/venv/bin/pip install -q --disable-pip-version-check $CRYPTO" > "$SCR/pip2.txt" 2>&1; rc=$?
red < "$SCR/pip2.txt" | sed 's/^/PIP /'
check "$rc" "$CRYPTO installed"
box head /s/venv/bin/python -c 'import sys, pytest, cryptography; print("VERSIONS python", sys.version.split()[0], "pytest", pytest.__version__, "cryptography", cryptography.__version__)'

step "4. the PR's own checks at head"
echo "\$ python -m pytest -p no:cacheprovider -q $L/{test_bmnrc_reading,test_nav_issuer,test_r14_limits,test_daily}.py"
box head /s/venv/bin/python -m pytest -p no:cacheprovider -q $L/test_bmnrc_reading.py $L/test_nav_issuer.py \
  $L/test_r14_limits.py $L/test_daily.py > "$SCR/own.txt" 2>&1; rc=$?
red < "$SCR/own.txt" | grep -vE '^\s*$' | tail -6 | sed 's/^/OWN /'
S=$(summary "$SCR/own.txt"); echo "OWN_SUMMARY $S (PR text: 62 tests and 13 subtests passed)"
check "$([ $rc = 0 ] && ! grep -qE '[0-9]+ (failed|error)' <<<"$S"; echo $?)" "PR pytest command exit 0, no failures ($S)"
echo "test functions per file at head: $(for f in test_bmnrc_reading test_nav_issuer test_r14_limits test_daily; do printf '%s=%s ' $f "$(grep -cE '^\s+def test_' "$SCR/head/$L/$f.py")"; done)"
N2=$(for f in test_bmnrc_reading test_nav_issuer test_r14_limits test_daily; do git -C "$REPO" show "2be65f6:$L/$f.py" | grep -cE '^\s+def test_'; done | awk '{s += $1} END {print s}')
echo "test functions in the same files: head $(for f in test_bmnrc_reading test_nav_issuer test_r14_limits test_daily; do grep -cE '^\s+def test_' "$SCR/head/$L/$f.py"; done | awk '{s += $1} END {print s}'), PR commit 2be65f6 (before the base merge 42692ba) $N2"
XR=$(mktemp -d "$SCR/xdg.XXXXXX")
echo "\$ XDG_RUNTIME_DIR=<tmp> systemd-analyze --user verify $L/bmnrc-nav.timer $L/bmnrc-nav.service"
(cd "$SCR/head" && XDG_RUNTIME_DIR=$XR systemd-analyze --user verify $L/bmnrc-nav.timer $L/bmnrc-nav.service) > "$SCR/verify.txt" 2>&1; rc=$?
red < "$SCR/verify.txt" | sed 's/^/VERIFY /'
check "$rc" "systemd-analyze --user verify both units exit $rc, $(wc -l < "$SCR/verify.txt") output lines"
rm -rf "$XR"

step "5. red/green: the PR's test_bmnrc_reading.py on the base reader and on head"
for t in basereader head; do
  box "$t" /s/venv/bin/python -m pytest -p no:cacheprovider -q -rA $L/test_bmnrc_reading.py > "$SCR/rg-$t.txt" 2>&1
  grep -E '^(PASSED|FAILED|ERROR) ' "$SCR/rg-$t.txt" | sed "s|^|RG $t |; s| $L/test_bmnrc_reading.py::| |"
  echo "RG $t summary: $(summary "$SCR/rg-$t.txt")"
done
grep -E '^FAILED .*(AttributeError|- )' "$SCR/rg-basereader.txt" | sed 's/^FAILED [^ ]*::/RG basereader reason /' | cut -c1-160
NT=$(grep -cE '^\s+def test_' "$SCR/head/$L/test_bmnrc_reading.py")
for name in $(grep -oE '^\s+def (test_[a-z0-9_]+)' "$SCR/head/$L/test_bmnrc_reading.py" | awk '{print $2}'); do
  check "$(grep -qE "^FAILED $L/test_bmnrc_reading.py::ScheduledReading::$name( |$)" "$SCR/rg-basereader.txt" \
    && grep -qE "^PASSED $L/test_bmnrc_reading.py::ScheduledReading::$name$" "$SCR/rg-head.txt"; echo $?)" "red at base, green at head: $name"
done
echo "# $NT tests in test_bmnrc_reading.py"

step "6. timer schedule: every tick of one UTC week (systemd-analyze calendar), units vs runbook"
python3 -I "$HERE/timer_week.py" "$SCR/head/$L/bmnrc-nav.timer" > "$SCR/cal.txt" 2>&1; rc=$?
sed 's/^CHECK /CAL /' "$SCR/cal.txt"
check "$rc" "calendar: Mon-Fri 01:05..23:55 UTC every 5 min, 0 weekend ticks, TZ-independent ($(grep -c '^CHECK ok' "$SCR/cal.txt") ok, $(grep -c '^CHECK FAIL' "$SCR/cal.txt") FAIL)"
sed 's/^OnCalendar=Mon..Fri/OnCalendar=Mon..Sun/; s|01:05/5:00|01:00/5:00|' "$SCR/head/$L/bmnrc-nav.timer" > "$SCR/mutant.timer"
python3 -I "$HERE/timer_week.py" "$SCR/mutant.timer" > "$SCR/cal-mutant.txt" 2>&1; rc=$?
grep '^CHECK FAIL' "$SCR/cal-mutant.txt" | sed 's/^/CAL_MUTANT /'
check "$([ $rc -ge 7 ]; echo $?)" "negative control: mutant timer (Mon..Sun, 01:00) fails the calendar checks ($rc failed)"
RB="$SCR/head/docs/runbooks/b24-schwab-nav-reading.md"
grep -nE 'five minutes|01:05|23:55|Persistent|catch|missed|successful day|deferral' "$RB" | sed 's/^/RUNBOOK L/'
grep -nE '^(Persistent|AccuracySec|RandomizedDelaySec|OnCalendar)=' "$SCR/head/$L/bmnrc-nav.timer" | sed 's/^/TIMER L/'
grep -nE '^(Type|ExecStartPre|ExecStart|TimeoutStartSec|KillMode)=' "$SCR/head/$L/bmnrc-nav.service" | sed 's/^/SERVICE L/'
check "$(grep -q 'every five minutes from' "$RB" && grep -q '01:05 through 23:55 UTC Monday through Friday' "$RB"; echo $?)" "runbook states 01:05 through 23:55 UTC Mon-Fri every five minutes (matches the calendar)"
check "$(grep -qx 'Persistent=false' "$SCR/head/$L/bmnrc-nav.timer"; echo $?)" "timer Persistent=false: ticks missed while the host is off are not replayed"
echo "NOTE runbook mentions Persistent / missed ticks: $(grep -ciE 'persistent|missed|catch.?up' "$RB") lines"

step "7. adversarial edge cases (scratch test file, not pushed upstream)"
box head /s/venv/bin/python -c '
import inspect, test_pr834_edges as e
for n, f in sorted(inspect.getmembers(e.Edges, inspect.isfunction)):
    if n.startswith("test_edge_"):
        print("EDGE", n, "::", " ".join(inspect.getdoc(f).split()))' 2>&1 | red
box head /s/venv/bin/python -m pytest -p no:cacheprovider -q -rA /b/test_pr834_edges.py -k test_edge > "$SCR/edge.txt" 2>&1; rc=$?
grep -E '^(PASSED|FAILED|ERROR) |^Felix|^BMNRC' "$SCR/edge.txt" | sed 's|[./]*b/test_pr834_edges.py::Edges::||; s/^/EDGE_RUN /'
echo "EDGE summary: $(summary "$SCR/edge.txt")"
NE=$(grep -cE '^\s+def test_edge_' "$HERE/test_pr834_edges.py")
check "$([ $rc = 0 ] && [ "$(grep -cE '^PASSED .*test_edge_' "$SCR/edge.txt")" = "$NE" ]; echo $?)" "all $NE edge tests behave as each docstring's 'Observed' states"
echo "\$ (negative control) edges 01, 02, 08 against the base reader (no scheduled mode, no last-success day)"
box basereader /s/venv/bin/python -m pytest -p no:cacheprovider -q -rA /b/test_pr834_edges.py -k 'test_edge_01 or test_edge_02 or test_edge_08' > "$SCR/edge-neg.txt" 2>&1; rc=$?
echo "EDGE_NEG summary: $(summary "$SCR/edge-neg.txt")"
grep -E '^(PASSED|FAILED) ' "$SCR/edge-neg.txt" | sed 's|[./]*b/test_pr834_edges.py::Edges::||; s/^/EDGE_NEG /' | cut -c1-160
check "$([ $rc -ne 0 ] && [ "$(grep -cE '^FAILED .*test_edge_0(1|2|8)' "$SCR/edge-neg.txt")" = 3 ]; echo $?)" "negative control: edges 01, 02 and 08 fail on the base reader (rc $rc)"

step "8. cleanup"
docker rmi -f "$TIMG" >/dev/null 2>&1
check "$(docker image inspect "$TIMG" >/dev/null 2>&1; [ $? -ne 0 ]; echo $?)" "throwaway image removed"
rm -rf "${SCR:?}/head" "${SCR:?}/basereader" "${SCR:?}/venv" "${SCR:?}/img"
echo
echo "RESULT fails=$fails"
[ "$fails" = 0 ]
