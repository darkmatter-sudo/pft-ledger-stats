#!/usr/bin/env bash
# Independent Linux review of postfiatorg/postfiatl1v2 PR #840 ("Leave public payment memos out of the
# RPC report sensitive scan", kemevo, fixes #839).
# Usage: review-run.sh <postfiatl1v2 clone> <scratch dir>
#   <postfiatl1v2 clone>  any clone that has (or can fetch) the pinned head, base and merge base
#   <scratch dir>         new or empty dir (under an exec-capable path) for trees, venv and output
# Network: git fetch / ls-remote of the public repo, one unauthenticated GitHub API read of the PR
# state, and in step 4 a throwaway image build (python:3.12-slim + Debian's git, as in pr821) and
# `pip install --require-hashes -r requirements-test.txt` into a venv. Every test and harness step runs
# in that image with --network none, as this user, on scratch copies of the trees; the image is removed
# at the end. No node, wallet, Rust build or devnet is used.
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N" (N = failed CHECK lines); exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8 PYTHONDONTWRITEBYTECODE=1

BASE=85c307b1784b60bd532f203ed9c4a4119484ce99   # card base = main when the review was requested
HEAD=08ba092d2cf41be7350267fd09e9fdd2112bc390   # PR head reviewed
MB=9636b309e1fab4521185a3aabf412557e8fbe246     # merge base of head and main
PR=840
API=https://api.github.com/repos/postfiatorg/postfiatl1v2/pulls/$PR
CLI=python/postfiat_rpc/__main__.py
ACCT=scripts/postfiat-rpc-account-tx
NEWT=python/tests/test_report_memo_redaction.py
# tests of python/tests that import or run one of the two touched modules (git grep at head)
TOUCHED="python/tests/test_cli_doc_examples.py python/tests/test_client_account_collection_binding.py python/tests/test_pq_wallet_cli.py python/tests/test_rpc_method_inventory_generator.py python/tests/test_tasknode_unl.py python/tests/test_tasknode_unl_binding.py"
IMG=python:3.12-slim
TIMG=pr840-review-py:local   # throwaway: $IMG + git, built in step 4, removed in step 7
HERE=$(cd "$(dirname "$0")" && pwd)

[ $# -eq 2 ] || { echo "usage: $0 <postfiatl1v2 clone> <scratch dir>" >&2; exit 2; }
for tool in git python3 curl tar diff grep sed sort awk sha256sum cmp docker; do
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
red() { sed "s|$SCR|<scratch>|g; s|$HERE|<bundle>|g; s|$REPO|<l1v2>|g; s|$HOME|<home>|g"; }
box() { # <tree dir> <cmd...>: run in the test image, no network, as this user, bundle at /b
  docker run --rm --network none --memory 2g --user "$(id -u):$(id -g)" -v /etc/passwd:/etc/passwd:ro \
    -v /etc/group:/etc/group:ro -e HOME=/tmp -e PYTHONPATH=python -e PYTHONDONTWRITEBYTECODE=1 -e TZ=UTC \
    -v "$SCR:/s" -v "$HERE:/b:ro" -w "/s/$1" "$TIMG" "${@:2}"
}

echo "pr840 memo-redaction review run - $(date -u +%FT%TZ)"
echo "base $BASE"
echo "head $HEAD"
echo "merge-base $MB"
echo "bundle files: $(cd "$HERE" && sha256sum review-run.sh harness.py | awk '{printf "%s=%s ", $2, substr($1, 1, 16)}')"
echo "host python: $(python3 --version 2>&1); docker: $(docker version --format '{{.Server.Version}}' 2>/dev/null)"

step "1. pins, PR state, diff, drift of the touched files"
git -C "$REPO" fetch -q origin "+refs/heads/main:refs/remotes/origin/main" "+refs/pull/$PR/head:refs/remotes/origin/pr$PR" \
  || echo "fetch failed (using local objects)"
LS=$(git -C "$REPO" ls-remote origin refs/heads/main "refs/pull/$PR/head")
while read -r line; do echo "ls-remote $line"; done <<<"$LS"
REMOTE_HEAD=$(awk -v r="refs/pull/$PR/head" '$2 == r {print $1}' <<<"$LS")
REMOTE_MAIN=$(awk '$2 == "refs/heads/main" {print $1}' <<<"$LS")
check "$([ "$REMOTE_HEAD" = "$HEAD" ]; echo $?)" "refs/pull/$PR/head = pinned head (PR head unchanged)"
echo "main now: $REMOTE_MAIN ($([ "$REMOTE_MAIN" = "$BASE" ] && echo "= card base" || echo "moved since the card base; drift of the touched files checked below"))"
for c in "$BASE" "$HEAD" "$MB"; do echo "commit $(git -C "$REPO" cat-file -t "$c") $c"; done
STATE=$(curl -fsS --max-time 20 "$API" 2>/dev/null | python3 -I -c '
import json, sys
p = json.load(sys.stdin)
print(p["state"], "merged=" + str(p["merged"]).lower(), "draft=" + str(p["draft"]).lower(),
      "head_sha=" + p["head"]["sha"], "base_ref=" + p["base"]["ref"], "user=" + p["user"]["login"])' 2>/dev/null)
echo "PR_STATE ${STATE:-unavailable (GitHub API not reachable or rate-limited)}"
GOTMB=$(git -C "$REPO" merge-base "$HEAD" "$BASE")
echo "merge-base(head, base) = $GOTMB"
check "$([ "$GOTMB" = "$MB" ]; echo $?)" "merge-base(head, card base) = pinned merge base"
echo "card base is $(git -C "$REPO" rev-list --count "$MB..$BASE") commits ahead of the merge base; head is $(git -C "$REPO" rev-list --count "$MB..$HEAD") ahead"
TZ=UTC git -C "$REPO" log --date=iso-strict-local --format='PR_COMMIT %H %an %cd %s' "$MB..$HEAD"
git -C "$REPO" diff --numstat "$MB" "$HEAD" | sed 's/^/NUMSTAT /'
check "$([ "$(git -C "$REPO" diff --numstat "$MB" "$HEAD" | tr '\t' ' ' | tr '\n' ';')" = "20 1 $CLI;95 0 $NEWT;20 1 $ACCT;" ]; echo $?)" \
  "PR = +20 -1 $CLI, +95 $NEWT, +20 -1 $ACCT, nothing else"
git -C "$REPO" diff "$MB" "$HEAD" -- "$CLI" "$ACCT" | sed 's/^/DIFF /'
DRIFT=$(git -C "$REPO" diff --name-only "$MB" "$BASE" -- "$CLI" "$ACCT" "$NEWT" python/postfiat_rpc)
echo "DRIFT merge-base..card-base in the touched files + python/postfiat_rpc: [${DRIFT}]"
check "$([ -z "$DRIFT" ]; echo $?)" "the card base changed none of the touched files (nor python/postfiat_rpc) since the merge base"
for f in "$CLI" "$ACCT"; do
  n=$(git -C "$REPO" show "$HEAD:$f" | grep -c 'without_public_memos(')
  git -C "$REPO" show "$HEAD:$f" | grep -n 'without_public_memos(\|PUBLIC_MEMO_KEYS' | sed "s|^|USES $f:|"
  check "$([ "$n" = 4 ]; echo $?)" "$f: without_public_memos( appears 4 times = def + 2 recursive calls + 1 call inside report_has_sensitive_text"
done
for f in "$CLI" "$ACCT"; do
  git -C "$REPO" show "$HEAD:$f" | grep -n 'report_has_sensitive_text(report)\|write_text(json.dumps(report' | sed "s|^|FLOW $f:|"
done

step "2. trial merge of the head onto the card base (scratch clone, not pushed)"
git clone -q --shared --no-checkout "$REPO" "$SCR/merge" && git -C "$SCR/merge" checkout -q --detach "$BASE"
MERGE_OUT=$(cd "$SCR/merge" && GIT_AUTHOR_DATE=2026-12-22T00:00:00Z GIT_COMMITTER_DATE=2026-12-22T00:00:00Z \
  git -c user.name=review -c user.email=review@invalid merge --no-ff --no-edit "$HEAD" 2>&1); mrc=$?
red <<<"$MERGE_OUT" | sed 's/^/MERGE /'
echo "merge exit=$mrc"
check "$mrc" "git merge --no-ff $HEAD onto $BASE: clean (exit 0)"
git -C "$SCR/merge" diff --name-status "$BASE" HEAD | sed 's/^/MERGED_VS_BASE /'
check "$([ "$(git -C "$SCR/merge" diff --name-only "$BASE" HEAD | tr '\n' ' ')" = "$CLI $NEWT $ACCT " ]; echo $?)" \
  "merged tree differs from the card base only in the PR's 3 files"
for f in "$CLI" "$ACCT" "$NEWT"; do
  check "$([ "$(git -C "$SCR/merge" rev-parse "HEAD:$f")" = "$(git -C "$REPO" rev-parse "$HEAD:$f")" ]; echo $?)" \
    "$f identical in the merged tree and at head (blob $(git -C "$REPO" rev-parse "$HEAD:$f" | cut -c1-12))"
done

step "3. trees: base, head (git clones), merged, red (head with the fix reverted: both code files from the merge base)"
for t in base head; do
  c=$([ $t = base ] && echo "$BASE" || echo "$HEAD")
  git clone -q --no-checkout "$REPO" "$SCR/$t" && git -C "$SCR/$t" checkout -q --detach "$c"
  echo "clone $t HEAD=$(git -C "$SCR/$t" rev-parse HEAD) status_lines=$(git -C "$SCR/$t" status --short | wc -l)"
  check "$([ "$(git -C "$SCR/$t" rev-parse HEAD)" = "$c" ] && [ -z "$(git -C "$SCR/$t" status --short)" ]; echo $?)" "$t clone at $c, clean"
done
mkdir -p "$SCR/merged" && git -C "$SCR/merge" archive HEAD python scripts | tar -x -C "$SCR/merged"
cp "$SCR/base/requirements-test.txt" "$SCR/merged/"
git clone -q --shared --no-checkout "$REPO" "$SCR/red" && git -C "$SCR/red" checkout -q --detach "$HEAD"
echo "\$ git -C <scratch>/red checkout $MB -- $CLI $ACCT   (revert the fix, keep the head tests)"
git -C "$SCR/red" checkout -q "$MB" -- "$CLI" "$ACCT"
git -C "$SCR/red" status --short | sed 's/^/RED_STATUS /'
git -C "$SCR/red" diff --cached --numstat "$HEAD" | sed 's/^/RED_NUMSTAT /'
check "$([ "$(git -C "$SCR/red" diff --cached --numstat "$HEAD" | tr '\t' ' ' | tr '\n' ';')" = "1 20 $CLI;1 20 $ACCT;" ] \
  && [ "$(git -C "$SCR/red" rev-parse ":$CLI")" = "$(git -C "$REPO" rev-parse "$MB:$CLI")" ] \
  && [ "$(git -C "$SCR/red" rev-parse ":$ACCT")" = "$(git -C "$REPO" rev-parse "$MB:$ACCT")" ]; echo $?)" \
  "red = head with exactly the PR's 2 code hunks reverted (blobs = merge base), $NEWT kept"
rm -rf "$SCR/merge"
chmod -R a+rX "$SCR"
for t in base head merged red; do
  for f in "$CLI" "$ACCT" "$NEWT"; do
    [ -f "$SCR/$t/$f" ] && echo "SHA256 $t $(sha256sum < "$SCR/$t/$f" | cut -c1-64) $f"
  done
done
check "$([ ! -e "$SCR/base/$NEWT" ]; echo $?)" "$NEWT does not exist at base"
check "$(cmp -s "$SCR/red/$CLI" "$SCR/base/$CLI" && cmp -s "$SCR/red/$ACCT" "$SCR/base/$ACCT"; echo $?)" \
  "red code files are byte-identical to base (no drift between merge base and card base)"

step "4. throwaway python image + hash-locked venv; tool versions"
echo "image $IMG $(docker image inspect "$IMG" --format '{{.Id}}')"
check "$( ! docker image inspect "$TIMG" >/dev/null 2>&1; echo $?)" "no leftover $TIMG before the build"
mkdir -p "$SCR/img"
printf 'FROM %s\nRUN apt-get update -qq && apt-get install -y -qq --no-install-recommends git >/dev/null && rm -rf /var/lib/apt/lists/*\n' "$IMG" > "$SCR/img/Dockerfile"
sed 's/^/DOCKERFILE /' "$SCR/img/Dockerfile"
docker build -q -t "$TIMG" "$SCR/img" > "$SCR/build.txt" 2>&1; rc=$?
red < "$SCR/build.txt" | tail -3 | sed 's/^/BUILD /'
check "$rc" "throwaway image $TIMG built"
echo "image $TIMG $(docker image inspect "$TIMG" --format '{{.Id}}') $(docker run --rm --network none "$TIMG" git --version)"
cmp -s "$SCR/base/requirements-test.txt" "$SCR/head/requirements-test.txt"; check $? "requirements-test.txt identical at base and head"
echo "\$ python -m venv <scratch>/venv && pip install --require-hashes -r head/requirements-test.txt   (network)"
docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp -v "$SCR:/s" "$TIMG" sh -c \
  'python -m venv /s/venv && /s/venv/bin/pip install -q --disable-pip-version-check --require-hashes -r /s/head/requirements-test.txt' \
  > "$SCR/pip.txt" 2>&1; rc=$?
red < "$SCR/pip.txt" | sed 's/^/PIP /'
check "$rc" "venv + hash-locked test requirements installed"
box head /s/venv/bin/python -c 'import sys, pytest; print("VERSIONS python", sys.version.split()[0], "pytest", pytest.__version__)'
box head /s/venv/bin/python -m pip --version | awk '{print "VERSIONS pip", $2}'

step "5. the PR's five new tests: head, merged (green) and red (fix reverted)"
declare -A NEWRC
for t in head merged red; do
  echo "\$ cd $t && PYTHONPATH=python python -m pytest -v -p no:cacheprovider $NEWT"
  box "$t" /s/venv/bin/python -m pytest -v -p no:cacheprovider "$NEWT" > "$SCR/$t.new.txt" 2>&1; rc=$?
  grep -E '::test_| passed| failed' "$SCR/$t.new.txt" | red | sed "s/^/NEW $t /"
  echo "NEW $t exit=$rc"
  NEWRC[$t]=$rc
done
for t in head merged; do
  check "$([ "${NEWRC[$t]}" = 0 ] && grep -qE '^=+ 5 passed, 8 subtests passed in' <<<"$(tail -1 "$SCR/$t.new.txt")"; echo $?)" "$t: 5 passed, 8 subtests passed (pytest 9 counts subTest blocks separately)"
done
# pytest 9 reports a failing subTest as "SUBFAILED(<params>) <test id>" and counts it as one failure
REDF=$(grep -E '^SUBFAILED' "$SCR/red.new.txt" | awk '{print $NF}' | sed 's/.*:://' | sort -u | tr '\n' ' ')
REDS=$(grep -E '^SUBFAILED' "$SCR/red.new.txt" | sed -E 's/^SUBFAILED\((.*)\) [^ ]+$/\1/' | tr '\n' ';')
echo "RED failing tests: $REDF"
echo "RED failing subtests: $REDS"
check "$([ "${NEWRC[red]}" = 1 ] && grep -qE '^=+ 5 failed, 5 passed, 3 subtests passed in' <<<"$(tail -1 "$SCR/red.new.txt")" \
  && [ "$REDF" = "test_ipv4_like_memo_is_not_sensitive test_memo_text_is_not_sensitive " ] \
  && [ "$REDS" = "memo='srv 10.0.0.1';memo='order v1.4.2.0';memo='srv 10.0.0.1';memo='secret santa gift';memo='new password reset fee';" ]; echo $?)" \
  "red: exit 1, 5 failing subtests = every memo subtest of the two memo tests (3 account-tx/CLI IPv4-like + 'secret' + 'password'); the 3 'still sensitive' guard tests and the benign 'invoice 42' subtest pass without the fix by design"
echo "# red assertion lines (pytest -v short tracebacks)"
grep -nE '^E +|^FAILED |SUBFAIL|test_report_memo_redaction.py:[0-9]+: AssertionError' "$SCR/red.new.txt" | red | sed 's/^/RED_ASSERT /'
check "$([ "$(grep -cE '^E +AssertionError: True is not false' "$SCR/red.new.txt")" = 5 ] && ! grep -qE '^E +(ImportError|ModuleNotFoundError|SyntaxError)' "$SCR/red.new.txt"; echo $?)" \
  "red: all 5 failures are 'AssertionError: True is not false' (scan returned True for a memo; no import/collection error)"

step "6. tests of the touched modules (python/tests files that import/run either module) at base and head"
for t in base head; do
  files=$TOUCHED; [ $t = head ] && files="$TOUCHED $NEWT"
  for f in $files; do [ -f "$SCR/$t/$f" ] || echo "MISSING $t $f"; done
  echo "\$ cd $t && PYTHONPATH=python python -m pytest -q -p no:cacheprovider -rfE $files"
  # shellcheck disable=SC2086  # word splitting of the file list is intended
  box "$t" timeout 1200 /s/venv/bin/python -m pytest -q -p no:cacheprovider -rfE $files > "$SCR/$t.touched.txt" 2>&1
  echo "TOUCHED $t exit=$? $(tail -1 "$SCR/$t.touched.txt")"
  grep -E '^(FAILED|ERROR) ' "$SCR/$t.touched.txt" | red | sed "s/^/TOUCHED_BAD $t /"
done
count() { tail -1 "$1" | grep -oE "[0-9]+ $2" | awk '{print $1}'; }
BP=$(count "$SCR/base.touched.txt" passed); HP=$(count "$SCR/head.touched.txt" passed)
BF=$(count "$SCR/base.touched.txt" failed); HF=$(count "$SCR/head.touched.txt" failed)
echo "TOUCHED_COUNTS base passed=${BP:-0} failed=${BF:-0}; head passed=${HP:-0} failed=${HF:-0}"
check "$([ -n "$BP" ] && [ "$BP" -gt 50 ]; echo $?)" "base touched-module tests ran (passed=${BP:-none} > 50, not an empty run)"
sets() { grep -E '^(FAILED|ERROR) ' "$1" | awk '{print $2}' | sort -u; }
check "$(diff <(sets "$SCR/base.touched.txt") <(sets "$SCR/head.touched.txt") >/dev/null; echo $?)" \
  "head fails exactly the tests base fails ($(sets "$SCR/base.touched.txt" | wc -l) each): no regression"
for t in base head; do grep -nE "^E +FileNotFoundError: .*'cargo'" "$SCR/$t.touched.txt" | sed "s/^/TOUCHED_CAUSE $t /"; done
check "$([ "$(sets "$SCR/base.touched.txt" | tr '\n' ' ')" = "python/tests/test_pq_wallet_cli.py::PqWalletMerge::test_two_wallets_restore_and_spend " ] \
  && grep -qE "^E +FileNotFoundError: .*'cargo'" "$SCR/base.touched.txt" && grep -qE "^E +FileNotFoundError: .*'cargo'" "$SCR/head.touched.txt"; echo $?)" \
  "the one failure on both sides is test_two_wallets_restore_and_spend, which shells out to cargo (no Rust toolchain here, by card scope), unrelated to the PR"
check "$([ -n "$HP" ] && [ $((HP - BP)) -eq 5 ]; echo $?)" "head passes base's tests + the 5 new ones: $BP -> $HP"

step "7. edge harness: scan cases (both entry points' report_has_sensitive_text) on base/head/merged/red"
for t in base head merged red; do
  echo "\$ cd $t && python /b/harness.py scan /s/$t > $t.scan.jsonl"
  box "$t" python -B /b/harness.py scan "/s/$t" > "$SCR/$t.scan.jsonl" 2> "$SCR/$t.scan.err"; rc=$?
  n=$(wc -l < "$SCR/$t.scan.jsonl")
  check "$([ $rc = 0 ] && [ ! -s "$SCR/$t.scan.err" ] && [ "$n" = 46 ]; echo $?)" "scan harness ran on $t: $n cases, exit 0, empty stderr"
  red < "$SCR/$t.scan.err" | head -5 | sed "s/^/HARNESS_ERR $t /"
done
echo "# per-case raw rows (head): id entry sensitive input_unchanged memo_objects_same input_bytes secs desc"
python3 -I -c '
import json, sys
for line in open(sys.argv[1], encoding="utf-8"):
    r = json.loads(line)
    print("ROW head %-9s %-4s sensitive=%-5s unchanged=%s memos_same=%s bytes=%s secs=%s  %s" % (r["id"], r["entry"], r["sensitive"], r["input_unchanged"], r["memo_objects_same"], r["input_bytes"], r["secs"], r["desc"]))
' "$SCR/head.scan.jsonl"
python3 -I -B "$HERE/harness.py" grade scan "$SCR/base.scan.jsonl" "$SCR/head.scan.jsonl" "$SCR/merged.scan.jsonl" "$SCR/red.scan.jsonl"
check $? "scan: every base/head/merged/red result equals its written want, input never mutated (fails=0)"
echo "# negative control: red graded as if it were head must fail on every FIXED and NOTE case"
CTRL=$(python3 -I -B "$HERE/harness.py" grade scan "$SCR/base.scan.jsonl" "$SCR/red.scan.jsonl" "$SCR/red.scan.jsonl" "$SCR/red.scan.jsonl" | tail -1)
echo "CONTROL $CTRL"
check "$([ "$CTRL" = "COMPARE scan cases=46 fails=18" ]; echo $?)" "control: grader rejects the reverted tree as head (fails=18 = 15 FIXED + 3 NOTE)"

step "8. end to end: real CLI (account_tx, account_tx_history, tx) and account-tx script vs a fake node on 127.0.0.1"
for t in base head merged red; do
  echo "\$ cd $t && python /b/harness.py e2e /s/$t /s/out-$t > $t.e2e.jsonl"
  box "$t" python -B /b/harness.py e2e "/s/$t" "/s/out-$t" > "$SCR/$t.e2e.jsonl" 2> "$SCR/$t.e2e.err"; rc=$?
  n=$(wc -l < "$SCR/$t.e2e.jsonl")
  check "$([ $rc = 0 ] && [ ! -s "$SCR/$t.e2e.err" ] && [ "$n" = 16 ]; echo $?)" "e2e harness ran on $t: $n runs, exit 0, empty stderr"
  red < "$SCR/$t.e2e.err" | head -5 | sed "s/^/HARNESS_ERR $t /"
done
echo "# per-run raw rows (base, head): id entry method data exit passed sensitive_material_redacted memos_equal_node node_calls report_sha256"
for t in base head; do
  python3 -I -c '
import json, sys
for line in open(sys.argv[1], encoding="utf-8"):
    r = json.loads(line)
    print("RUN %s %s %-4s %-18s %-6s exit=%s passed=%s redacted=%s memos_equal_node=%s calls=%s sha=%s stdout=%s" % (sys.argv[2], r["id"], r["entry"], r["method"], r["data"], r["exit"], r["passed"], r["sensitive_material_redacted"], r["memos_equal_node"], ",".join(r["node_calls"]), r["report_sha256"][:16], r["stdout_passed"]))
' "$SCR/$t.e2e.jsonl" "$t"
done
echo "# memos as written in the head reports (e01 account-tx script, e05/e09/e13 CLI account_tx/account_tx_history/tx)"
for id in e01 e05 e09 e13; do
  python3 -I -c '
import json, sys
r = [json.loads(l) for l in open(sys.argv[1], encoding="utf-8") if json.loads(l)["id"] == sys.argv[2]][0]
print("MEMOS head %s %s" % (sys.argv[2], json.dumps(r["memos_in_report"], sort_keys=True)))' "$SCR/head.e2e.jsonl" "$id"
done
echo "# e05 head report, verdict lines (grep -n of the written JSON)"
grep -nE '"(passed|sensitive_material_redacted|error|memo_data_text)"' "$SCR/out-head/e05.json" | sed 's/^/REPORT head e05 /'
grep -nE '"(passed|sensitive_material_redacted|error|memo_data_text)"' "$SCR/out-base/e05.json" | sed 's/^/REPORT base e05 /'
python3 -I -B "$HERE/harness.py" grade e2e "$SCR/base.e2e.jsonl" "$SCR/head.e2e.jsonl" "$SCR/merged.e2e.jsonl" "$SCR/red.e2e.jsonl"
check $? "e2e: verdicts/exits as written, memos unchanged, memo-free and benign reports byte-identical, FIXED reports differ only in verdict fields (fails=0)"
echo "# byte compare of the memo-free reports (e04 script, e08/e12/e16 CLI), sha256 per tree"
for id in e04 e08 e12 e16; do
  echo "BYTES $id $(for t in base head merged red; do printf '%s=%s ' $t "$(sha256sum < "$SCR/out-$t/$id.json" | cut -c1-16)"; done)"
  check "$(cmp -s "$SCR/out-base/$id.json" "$SCR/out-head/$id.json" && cmp -s "$SCR/out-base/$id.json" "$SCR/out-merged/$id.json"; echo $?)" "$id memo-free report: base and head/merged bytes identical (cmp)"
done
for t in base head merged red; do echo "sha256 $t.scan.jsonl $(sha256sum < "$SCR/$t.scan.jsonl" | cut -c1-64)"; echo "sha256 $t.e2e.jsonl $(sha256sum < "$SCR/$t.e2e.jsonl" | cut -c1-64)"; done
docker rmi -f "$TIMG" >/dev/null 2>&1
check "$( ! docker image inspect "$TIMG" >/dev/null 2>&1; echo $?)" "throwaway image $TIMG removed"

step "9. cleanup"
rm -rf "${SCR:?}/base" "${SCR:?}/head" "${SCR:?}/merged" "${SCR:?}/red" "${SCR:?}/venv" "${SCR:?}"/out-*
echo "scratch trees removed"
echo
echo "RESULT fails=$fails"
[ "$fails" = 0 ]
