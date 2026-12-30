#!/usr/bin/env bash
# Independent spec-vs-code review of postfiatorg/postfiatl1v2 PR #917 (secondfmaster, "docs(spec): Live Validator
# Set Changes v1 proposal"): every citation in docs/specs/validator-set-changes-live-v1.md checked at the PR head and
# at main, the three code premises quoted from main, the checker's fixture tests and named mutants, mkdocs --strict
# at the PR head and the PR's CI check-runs.
# Usage: review-run.sh <postfiatl1v2 clone> <scratch dir> <out dir>
#   <postfiatl1v2 clone>  any clone of the public repo (the pinned commits are fetched by SHA)
#   <scratch dir>         new or empty dir (git-archive workspace for mkdocs, ~0.4 GiB)
#   <out dir>             new or empty dir; receives every checker output and fetch record
# Network: git fetch of the public repo, the spec's external links (GET, up to 3 tries each, sequential), three
# unauthenticated GitHub API reads (PR, check-runs) and PyPI for requirements-docs.txt (--require-hashes) inside a
# throwaway python:3.12-slim container (2 GiB cap). Nothing is pushed or posted by this script.
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8

PR=917
HEAD=b2ecdc7eea459f160d63d2613bf5a8c2c7fbc6c2   # PR head reviewed
BASE=92479fca1eb020d0905900b002ed02da64ea7578   # PR base (= merge base of HEAD and MAIN)
MAIN=b722f82c7d06a129113a1abfabc52b151c3fbfac   # main when the review was requested
SPEC=docs/specs/validator-set-changes-live-v1.md
IMG=python:3.12-slim
API=https://api.github.com/repos/postfiatorg/postfiatl1v2
HERE=$(cd "$(dirname "$0")" && pwd)

[ $# -eq 3 ] || { echo "usage: $0 <postfiatl1v2 clone> <scratch dir> <out dir>" >&2; exit 2; }
for tool in git curl python3 grep sed tar sha256sum docker cmp; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
docker image inspect "$IMG" >/dev/null 2>&1 || { echo "missing local docker image: $IMG" >&2; exit 2; }
REPO=$(cd "$1" && pwd) || exit 2
mkdir -p "$2" "$3" && SCR=$(cd "$2" && pwd) && OUT=$(cd "$3" && pwd) || exit 2
[ -z "$(ls -A "$SCR")" ] || { echo "not empty: $SCR" >&2; exit 2; }
[ -z "$(ls -A "$OUT")" ] || { echo "not empty: $OUT" >&2; exit 2; }

fails=0
check() { # <0|1> <text>
  if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi
}
step() { echo; echo "## $*"; }
red() { sed "s|$SCR|<scratch>|g; s|$OUT|<out>|g; s|$HERE|<bundle>|g; s|$REPO|<l1v2>|g; s|$HOME|<home>|g; s|$(id -un)|<user>|g; s/\x1b\[[0-9;]*m//g"; }
x() { # echo the command and run it, both redacted; keeps the command's rc
  echo "\$ $*" | red
  eval "$*" 2>&1 | red
  return "${PIPESTATUS[0]}"
}

step "0. environment and pins"
date -u +%Y-%m-%dT%H:%M:%SZ
x 'uname -sm; python3 --version; git --version; docker --version'
x "docker image inspect $IMG --format '{{.Id}}'"
x "sha256sum '$HERE/check_spec.py' '$HERE/facts_main.py' '$HERE/mutants.py' '$HERE/tests/test_check_spec.py' '$HERE/review-run.sh'"
x "git -C '$REPO' fetch -q origin $HEAD $BASE $MAIN"
for c in $HEAD $BASE $MAIN; do
  [ "$(git -C "$REPO" cat-file -t "$c" 2>/dev/null)" = commit ]; check $? "commit $c present"
done
[ "$(git -C "$REPO" merge-base $HEAD $MAIN)" = $BASE ]; check $? "merge-base(HEAD, MAIN) = BASE $BASE"
x "git -C '$REPO' diff --stat $BASE $HEAD"
x "curl -fsS '$API/pulls/$PR' -o '$OUT/pr.json'"
x "python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d[\"state\"], d[\"head\"][\"sha\"], d[\"base\"][\"sha\"], \"merged_at=\"+str(d[\"merged_at\"]), \"draft=\"+str(d[\"draft\"]), d[\"updated_at\"])' '$OUT/pr.json'"
python3 -I -c 'import json,sys; sys.exit(json.load(open(sys.argv[1]))["head"]["sha"] != sys.argv[2])' "$OUT/pr.json" $HEAD
check $? "PR #$PR head on GitHub is still $HEAD"

step "1. citation checker at the PR head (spec and tree at HEAD; external links fetched)"
x "python3 -I -u '$HERE/check_spec.py' --repo '$REPO' --rev $HEAD --spec $SPEC --record '$OUT/fetch-head.json' --json '$OUT/rows-head.json' > '$OUT/check-head.txt'"
check $? "check_spec.py at HEAD exit 0"
cat "$OUT/check-head.txt"

step "2. citation checker at main (spec read from HEAD, every path/identifier/ID/link resolved in MAIN)"
x "python3 -I -u '$HERE/check_spec.py' --repo '$REPO' --rev $MAIN --spec $SPEC --spec-rev $HEAD --record '$OUT/fetch-main.json' --json '$OUT/rows-main.json' > '$OUT/check-main.txt'"
check $? "check_spec.py at MAIN exit 0"
cat "$OUT/check-main.txt"

step "2b. offline replay of both fetch records reproduces both outputs (only the MODE word differs)"
for t in head main; do
  rev=$HEAD; [ $t = main ] && rev=$MAIN
  python3 -I "$HERE/check_spec.py" --repo "$REPO" --rev $rev --spec $SPEC --spec-rev $HEAD --offline "$OUT/fetch-$t.json" > "$OUT/check-$t-offline.txt"
  cmp -s <(sed 's/ MODE record$/ MODE -/' "$OUT/check-$t.txt") <(sed 's/ MODE offline$/ MODE -/' "$OUT/check-$t-offline.txt")
  check $? "offline replay of fetch-$t.json == check-$t.txt"
done
x "diff <(sed 1d '$OUT/check-head.txt') <(sed 1d '$OUT/check-main.txt')"
echo "(diff rc above: 1 = HEAD and MAIN differ in the lines shown)"

step "3. code premises quoted from main"
x "python3 -I -u '$HERE/facts_main.py' --repo '$REPO' --rev $MAIN > '$OUT/facts-main.txt'"
check $? "facts_main.py at MAIN exit 0"
cat "$OUT/facts-main.txt"
[ "$(grep -c '^PREMISE ' "$OUT/facts-main.txt")" -eq 3 ]; check $? "three PREMISE lines classified at MAIN"
python3 -I "$HERE/facts_main.py" --repo "$REPO" --rev $HEAD > "$OUT/facts-head.txt"
cmp -s <(grep '^PREMISE ' "$OUT/facts-main.txt") <(grep '^PREMISE ' "$OUT/facts-head.txt")
check $? "same three PREMISE classifications at HEAD (docs-only PR)"

step "4. checker fixture tests and named mutants"
x "cd '$HERE' && python3 -I -m unittest discover -s tests 2>&1 | tail -n 4"
(cd "$HERE" && python3 -I -m unittest discover -s tests >/dev/null 2>&1); check $? "fixture tests pass on the unmodified checker"
x "cd '$HERE' && COLUMNS=400 python3 -I -u mutants.py > '$OUT/mutants.txt'"
check $? "mutants.py exit 0 (every mutant killed)"
cat "$OUT/mutants.txt"
killed=$(sed -n 's/^MUTANTS total=\([0-9]*\) killed=\([0-9]*\) .*/\2/p' "$OUT/mutants.txt")
[ "${killed:-0}" -ge 3 ]; check $? "at least three named mutants killed (killed=${killed:-0})"

step "5. mkdocs build --strict at the PR head (requirements-docs.txt, --require-hashes, $IMG)"
mkdir -p "$SCR/ws"
git -C "$REPO" archive $HEAD | tar -x -C "$SCR/ws"
x "docker run --rm --memory 2g --memory-swap 2g --cpus 2 --user $(id -u):$(id -g) -e HOME=/tmp -v '$SCR/ws:/ws:ro' -w /ws $IMG sh -c 'python -m venv /tmp/v && /tmp/v/bin/pip install -q --disable-pip-version-check --require-hashes -r requirements-docs.txt && /tmp/v/bin/mkdocs --version && /tmp/v/bin/mkdocs build --strict --site-dir /tmp/site && test -s /tmp/site/specs/validator-set-changes-live-v1/index.html && echo PAGE_BUILT specs/validator-set-changes-live-v1/index.html' > '$OUT/mkdocs-head.txt' 2>&1"
rc=$?
check $rc "mkdocs build --strict at HEAD exit 0 and the new page is built"
grep -vE '^INFO +- +Doc file .* which is excluded from the built site\.$' "$OUT/mkdocs-head.txt" | red
echo "INFO 'excluded from the built site' lines: $(grep -cE 'which is excluded from the built site\.$' "$OUT/mkdocs-head.txt")"
echo "WARNING lines: $(grep -c '^WARNING' "$OUT/mkdocs-head.txt")"
echo "mkdocs-head.txt lines: $(wc -l < "$OUT/mkdocs-head.txt")"
grep -q '^INFO    -  Documentation built in' "$OUT/mkdocs-head.txt"; check $? "mkdocs-head.txt holds the full build log (stdout+stderr)"
echo "lines naming the new spec: $(grep -c 'validator-set-changes-live-v1' "$OUT/mkdocs-head.txt")"
grep 'validator-set-changes-live-v1' "$OUT/mkdocs-head.txt"

step "6. CI check-runs (unauthenticated GitHub API) at HEAD, BASE and MAIN"
for c in $HEAD $BASE $MAIN; do
  curl -fsS "$API/commits/$c/check-runs?per_page=100" -o "$OUT/checks-$c.json"
  check $? "check-runs fetched for $c"
  python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); print(sys.argv[2], "total", d["total_count"]); [print(" ", r["name"], r["conclusion"], r["html_url"]) for r in sorted(d["check_runs"], key=lambda r: r["name"])]' "$OUT/checks-$c.json" "$c"
done
python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); sys.exit(not any(r["name"]=="build" and r["conclusion"]=="success" for r in d["check_runs"]))' "$OUT/checks-$HEAD.json"
check $? "docs-build 'build' check-run is success at HEAD"

step "7. output hashes"
(cd "$OUT" && sha256sum -- *)

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
