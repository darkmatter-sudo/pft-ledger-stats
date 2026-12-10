#!/usr/bin/env bash
# Recorded run 04 for the postfiatl1v2 PR #618 review: finishes what run 03 (review-run.sh) could not.
# Run 03 ran the test executables with only the target dir mounted, so every test that reads a repo
# fixture through CARGO_MANIFEST_DIR (/src/crates/node/...) failed with "No such file or directory",
# and lib chunk 07 was OOM-killed with 14 tests un-run. This run reuses run 03's sealed builds and trees
# (sha256 and tree SHAs re-checked below) and:
#   1. live-node guard (before); executables, trees and the run 03 inputs
#   2. re-runs every run 03 head failure + the 14 un-run chunk 07 tests at head, the way cargo runs them:
#      tree mounted at /src, cwd = the package dir, a disk-backed /tmp, --network none, 4 GB, fresh process
#      per group of at most 25 (lib: 2 threads; main.rs and integration tests: 1 thread)
#   3. every test that still fails at head runs at base (+PR test) the same way; a test failing at head and
#      passing at base is re-run 2x more at both; a PR regression is 0/3 at head and 3/3 at base
#   4. coverage: every listed lib test has a result in run 03 or in this run
#   5. scenario.sh (real CLI, file + redb x base + head), tables.py      (= run 03 section 6)
#   6. merge compatibility, both orders, onto pinned main                 (= run 03 section 7)
#   7. live-node guard (after), artifacts, cleanup
# Usage: RUN03_WORK=<dir> RUN03_OUT=<dir> RUN03_STAMP=<stamp> C07_UNRUN=<file> MAIN_SHA=<sha> recheck-run.sh <out-dir>
set -uo pipefail
export TZ=UTC
HEAD_SHA=95585e65a7ac66bee97a1cdccc902396844e668a
BASE_SHA=1a5246652895e5fc838dfa73c8b6d4f20e21aa8e
PR615_SHA=3c49574efe7392d74994e65df52bd11ae8d2230a
MAIN_SHA=${MAIN_SHA:?set MAIN_SHA to the pinned origin/main commit}
TEST=history_prune_plan_refuses_a_boundary_that_removes_no_block
T615A=metrics_burned_fee_total_keeps_pruned_burns_after_history_prune
T615B=metrics_burned_fee_total_counts_each_burn_once_while_prune_is_pending
TF=crates/node/src/tests/governance_history_manifest_tests.rs
HERE=$(cd "$(dirname "$0")" && pwd)
OUT=$(mkdir -p "$1" && cd "$1" && pwd)
WORK=${RUN03_WORK:?}; R3=${RUN03_OUT:?}; STAMP=${RUN03_STAMP:?}; C07=${C07_UNRUN:?}
SCR=$(mktemp -d "$HOME/.cache/pr618rc.XXXXXX"); chmod 755 "$SCR"
CARGO="$HERE/l1v2-cargo.sh"
IMG=rust:1.95.0-bookworm
FAILS=0
x() { printf '$'; printf ' %q' "$@"; printf '\n'; "$@"; rc=$?; echo "# exit=$rc"; [ $rc = 0 ] || FAILS=$((FAILS + 1)); return $rc; }
check() { local what=$1; shift
  if "$@"; then echo "CHECK ok   $what"; else echo "CHECK FAIL $what"; FAILS=$((FAILS + 1)); fi; }
quiet() { grep --line-buffered -vP '^ +(Compiling (?!postfiat)|Checking (?!postfiat)|Downloaded |Downloading |Fresh )'; }
tgt() { echo "pr618-rec-$STAMP-$1"; }
cargo_step() { # cargo_step <tree> <target-name> <log-name> <cargo args...>
  local tree=$1 t=$2 name=$3 t0 rc; shift 3; t0=$(date +%s)
  echo "\$ l1v2-cargo.sh $tree $t $*"
  "$CARGO" "$WORK/$tree" "$t" "$@" > "$SCR/$name.txt" 2>&1; rc=$?
  quiet < "$SCR/$name.txt" | grep -vE '^test .* \.\.\. ok$' | tail -n 40
  echo "# exit=$rc seconds=$(( $(date +%s) - t0 ))"
  return $rc
}
# exe <no-run or suite log> <target>: test executable path under /target for a target (src/lib.rs, src/main.rs, tests/x.rs)
exe() { sed -nE "s#.*(Executable|Running) (unittests )?$2 \(/target/(.*)\)\$#\3#p" "$1" | head -1; }
# ctest <label> <tree> <target-name> <exe> <threads> <names...>: test exe as cargo runs it, in a --network none container
ctest() {
  local label=$1 tree=$2 t=$3 e=$4 th=$5 rc t0; shift 5; t0=$(date +%s)
  mkdir -p "$SCR/tmp-$label"; chmod 777 "$SCR/tmp-$label"
  echo "\$ [container --network none, 4 GB, fresh process, $tree tree at /src, cwd /src/crates/node, disk /tmp] /target/$e <$# names> --exact --test-threads $th"
  timeout -k 10 10800 docker run --rm --network none --cpus 2 --memory 4g --memory-swap 4g \
    --user "$(id -u):$(id -g)" -e HOME=/tmp -e TMPDIR=/tmp -v "$SCR/tmp-$label:/tmp" \
    -v "$WORK/$tree:/src" -w /src/crates/node -v "$HOME/.cache/$t:/target" "$IMG" \
    "/target/$e" "$@" --exact --test-threads "$th" > "$SCR/t-$label.txt" 2>&1
  rc=$?
  grep -E '^test .* \.\.\. FAILED$|^test result:' "$SCR/t-$label.txt" | tail -n 30
  grep -A3 'panicked at' "$SCR/t-$label.txt" | grep -vE '^--$|^note:' | cut -c1-240 | head -n 40
  echo "# $label: exit=$rc seconds=$(( $(date +%s) - t0 ))"
  rm -rf "$SCR/tmp-$label"
  printf '%s\t%s\n' "$label" "$rc" >> "$OUT/groups.tsv"
}
# results <label>: "name<TAB>ok|FAILED|ignored" for the tests the group printed ("ignored, <reason>" counts as ignored)
results() { sed -nE 's/^test (\S+) \.\.\. (ok|FAILED|ignored)(, .*)?$/\1\t\2/p' "$SCR/t-$1.txt"; }
live() {
  echo "# live node containers ($1): read-only docker inspect (no exec, stop or restart)"
  docker inspect -f '{{.Name}} id={{.Id}} started={{.State.StartedAt}} restarts={{.RestartCount}} running={{.State.Running}}' postfiatd | tee "$SCR/live-$1-validator.txt"
  ssh relay "docker inspect -f '{{.Name}} id={{.Id}} started={{.State.StartedAt}} restarts={{.RestartCount}} running={{.State.Running}}' postfiatd-sentry" </dev/null | tee "$SCR/live-$1-sentry.txt"
}
# run_set <tree head|red> <target-name> <exe-log> <label-prefix> <list target<TAB>name>: groups of <= 25 per target
run_set() {
  local tree=$1 t=$2 elog=$3 pre=$4 list=$5 tg e th k targets group
  mapfile -t targets < <(cut -f1 "$list" | sort -u)
  for tg in "${targets[@]}"; do
    e=$(exe "$elog" "$tg"); th=1; [ "$tg" = src/lib.rs ] && th=2
    if [ -z "$e" ]; then echo "CHECK FAIL no $tree executable for $tg"; FAILS=$((FAILS + 1)); continue; fi
    awk -F'\t' -v t="$tg" '$1 == t { print $2 }' "$list" | split -l 25 -d -a 2 - "$SCR/$pre-${tg//\//_}-"
    for k in "$SCR/$pre-${tg//\//_}-"*; do
      mapfile -t group < "$k"
      ctest "${k##*/}" "$tree" "$t" "$e" "$th" "${group[@]}"
      results "${k##*/}" | sed "s#^#$tg\t#" >> "$SCR/$pre.tsv"
    done
  done
}

echo "# task_b0bb PR #618 review run 04 (recheck) start $(date -u +%FT%TZ)"
for f in recheck-run.sh review-run.sh l1v2-cargo.sh scenario.sh manifest.py logical.py rpcq.py tables.py resolve_tests.py; do
  echo "# script sha256 $(sha256sum "$HERE/$f" | cut -c1-64) $f"
done
x uname -srm
x nproc
x docker image inspect -f '{{.Id}}' "$IMG"

echo "## 1. live-node guard (before); run 03 trees, executables and inputs"
live before
tree_is() { [ "$(git -C "$WORK/$1" rev-parse HEAD)" = "$2" ] && [ "$(git -C "$WORK/$1" status --porcelain)" = "$3" ]; }
check "head tree at $HEAD_SHA, clean" tree_is head "$HEAD_SHA" ""
check "base tree at $BASE_SHA, clean" tree_is base "$BASE_SHA" ""
check "red tree = base + only the PR test file, modified" tree_is red "$BASE_SHA" " M $TF"
check "red tree: test file == head blob" [ "$(git -C "$WORK/red" hash-object "$TF")" = "$(git -C "$WORK/src" rev-parse "$HEAD_SHA:$TF")" ]
for v in head base; do
  echo "# $v postfiat-node sha256 $(sha256sum "$HOME/.cache/$(tgt "$v")/debug/postfiat-node" | cut -c1-64)"
done
cat "$WORK/norun-head.txt" "$WORK/suite-head.txt" > "$SCR/exe-head.txt"
while read -r v elog tg; do
  e=$(exe "$elog" "$tg"); echo "# $v $tg test exe $e sha256 $(sha256sum "$HOME/.cache/$(tgt "$v")/$e" | cut -c1-64)"
done <<EOT
head $SCR/exe-head.txt src/lib.rs
head $SCR/exe-head.txt src/main.rs
base $WORK/norun-red.txt src/lib.rs
EOT
echo "\$ cat run03/lib-chunks.tsv   (chunk, tests, exit)"; cat "$R3/lib-chunks.tsv"
sort -u "$R3/suite-head-failed.txt" > "$OUT/run03-head-failed.tsv"
sed 's#^#src/lib.rs\t#' "$C07" > "$OUT/run03-c07-unrun.tsv"
echo "# run 03 head failures: $(wc -l < "$OUT/run03-head-failed.tsv"); chunk 07 un-run lib tests: $(wc -l < "$OUT/run03-c07-unrun.tsv")"
cut -f1 "$OUT/run03-head-failed.tsv" | sort | uniq -c | sed 's/^/#   /'
echo "# run 03 head failure causes (first panic line after each 'panicked at', counted):"
cat "$WORK"/suite-lib-*.txt "$WORK/suite-head.txt" | grep -A1 'panicked at' | grep -vE 'panicked at|^--$' | cut -c1-120 | sort | uniq -c | sort -rn | head -n 12
check "chunk 07 un-run tests are in the lib list and not in run 03 results" python3 -I -c '
import sys, re
lib = set(open(sys.argv[1]).read().split()); un = open(sys.argv[2]).read().split()
seen = set(re.findall(r"^test (\S+) \.\.\. ", open(sys.argv[3], errors="replace").read(), re.M))
sys.exit(not (un and set(un) <= lib and not set(un) & seen))' "$R3/lib-tests.txt" "$C07" "$WORK/suite-lib-07.txt"
cat "$OUT/run03-head-failed.tsv" "$OUT/run03-c07-unrun.tsv" | sort -u > "$OUT/recheck-list.tsv"
check "recheck list is not empty" [ -s "$OUT/recheck-list.tsv" ]

echo "## 2. head: every run 03 failure + the un-run chunk 07 tests, with the tree mounted"
: > "$OUT/groups.tsv"; : > "$SCR/head.tsv"
run_set head "$(tgt head)" "$SCR/exe-head.txt" head "$OUT/recheck-list.tsv"
cp "$SCR/head.tsv" "$OUT/recheck-head.tsv"
python3 -I - "$OUT/recheck-list.tsv" "$OUT/recheck-head.tsv" "$OUT/still-failing-head.tsv" <<'EOF'
import sys, collections
want = [tuple(l.rstrip("\n").split("\t")) for l in open(sys.argv[1])]
got = collections.defaultdict(set)
for l in open(sys.argv[2]):
    t, n, r = l.rstrip("\n").split("\t"); got[(t, n)].add(r)
c = collections.Counter("ok" if got[w] == {"ok"} else "ignored" if got[w] == {"ignored"} else "no result" if not got[w] else "FAILED" for w in want)
print(f"# head recheck: {len(want)} tests -> " + ", ".join(f"{k} {v}" for k, v in sorted(c.items())))
bad = [w for w in want if got[w] != {"ok"} and got[w] != {"ignored"}]
open(sys.argv[3], "w").write("".join(f"{t}\t{n}\n" for t, n in bad))
for t, n in bad:
    print(f"#   head still {'/'.join(sorted(got[(t, n)])) or 'no result'} [{t}] {n}")
EOF
check "every recheck test printed a result at head" python3 -I -c '
import sys
want = {tuple(l.rstrip("\n").split("\t")) for l in open(sys.argv[1])}
got = {tuple(l.rstrip("\n").split("\t")[:2]) for l in open(sys.argv[2])}
sys.exit(not want <= got)' "$OUT/recheck-list.tsv" "$OUT/recheck-head.tsv"
check "the PR test passed in run 03's head lib suite" grep -q "^test .*$TEST \.\.\. ok$" "$WORK/suite-lib.txt"

echo "## 3. base: the tests still failing at head"
: > "$SCR/base.tsv"
if [ -s "$OUT/still-failing-head.tsv" ]; then
  : > "$SCR/norun-red-all.txt"
  mapfile -t base_targets < <(cut -f1 "$OUT/still-failing-head.tsv" | sort -u)
  for tg in "${base_targets[@]}"; do
    case $tg in
      src/lib.rs) cat "$WORK/norun-red.txt" >> "$SCR/norun-red-all.txt"; continue ;;
      src/main.rs) sel=(--bin postfiat-node) ;;
      tests/*.rs) b=${tg#tests/}; sel=(--test "${b%.rs}") ;;
      *) echo "CHECK FAIL unknown target $tg"; FAILS=$((FAILS + 1)); continue ;;
    esac
    L1V2_JOBS=1 cargo_step red "$(tgt base)" "norun-red-${tg//\//_}" test --locked -p postfiat-node "${sel[@]}" --no-run < /dev/null || FAILS=$((FAILS + 1))
    cat "$SCR/norun-red-${tg//\//_}.txt" >> "$SCR/norun-red-all.txt"
  done
  run_set red "$(tgt base)" "$SCR/norun-red-all.txt" base "$OUT/still-failing-head.tsv"
fi
cp "$SCR/base.tsv" "$OUT/recheck-base.tsv"
# head FAILED + base ok -> 2 more runs each, singly
: > "$OUT/regression-check.tsv"
python3 -I -c '
import sys
h = {tuple(l.rstrip("\n").split("\t")[:2]) for l in open(sys.argv[1])}
b = {}
for l in open(sys.argv[2]):
    t, n, r = l.rstrip("\n").split("\t"); b.setdefault((t, n), set()).add(r)
for t, n in sorted(h):
    if b.get((t, n)) == {"ok"}: print(f"{t}\t{n}")' "$OUT/still-failing-head.tsv" "$OUT/recheck-base.tsv" > "$SCR/diff.tsv"
echo "# tests failing at head and passing at base: $(wc -l < "$SCR/diff.tsv")"
while IFS=$'\t' read -r tg name; do
  for v in head base; do
    tree=head elog="$SCR/exe-head.txt"
    [ "$v" = base ] && { tree=red; elog="$SCR/norun-red-all.txt"; }
    passed=1; [ "$v" = head ] && passed=0
    for k in 2 3; do
      ctest "iso-$v-$k" "$tree" "$(tgt "$v")" "$(exe "$elog" "$tg")" 1 "$name"
      if grep '^test result: ' "$SCR/t-iso-$v-$k.txt" | tail -n 1 | grep -q '^test result: ok. 1 passed; 0 failed'; then passed=$((passed + 1)); fi
    done
    echo "# $v: $name passed $passed/3"; printf '%s\t%s\t%s\t%s/3\n' "$tg" "$name" "$v" "$passed" >> "$OUT/regression-check.tsv"
  done
done < "$SCR/diff.tsv"
check "no PR regression: no test is 0/3 at head and 3/3 at base" python3 -I -c '
import sys, collections
r = collections.defaultdict(dict)
for l in open(sys.argv[1]):
    t, n, v, k = l.rstrip("\n").split("\t"); r[(t, n)][v] = k
sys.exit(any(d.get("head") == "0/3" and d.get("base") == "3/3" for d in r.values()))' "$OUT/regression-check.tsv"

echo "## 4. lib coverage: run 03 chunks + this run"
python3 -I - "$R3/lib-tests.txt" "$WORK/suite-lib.txt" "$OUT/recheck-head.tsv" <<'EOF' | tee "$OUT/lib-coverage.txt"
import re, sys
lib = open(sys.argv[1]).read().split()
r3 = dict(re.findall(r"^test (\S+) \.\.\. (ok|FAILED|ignored)(?:, .*)?$", open(sys.argv[2], errors="replace").read(), re.M))
r4 = {}
for l in open(sys.argv[3]):
    t, n, r = l.rstrip("\n").split("\t")
    if t == "src/lib.rs": r4[n] = r
final = {n: r4.get(n, r3.get(n)) for n in lib}
missing = [n for n in lib if final[n] is None]
c = {k: sum(1 for v in final.values() if v == k) for k in ("ok", "FAILED", "ignored")}
print(f"# lib tests listed {len(lib)}: ok {c['ok']}, FAILED {c['FAILED']}, ignored {c['ignored']}, no result {len(missing)}")
print(f"# (result source: run 04 for {len(r4)} tests, run 03 for the rest)")
sys.exit(1 if missing else 0)
EOF
check "every listed lib test has a result (run 03 or run 04)" [ "${PIPESTATUS[0]}" = 0 ]

echo "## 5. real CLI scenarios: file + redb backends x base + head"
for v in base head; do for b in file redb; do
  mkdir -p "$SCR/sc-$v-$b"; chmod 777 "$SCR/sc-$v-$b"
  echo "\$ [container --network none, binary + this folder read-only] scenario.sh $v $b"
  timeout -k 10 1200 docker run --rm --network none --cpus 2 --memory 3g --memory-swap 3g --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -v "$HOME/.cache/$(tgt "$v")/debug:/b:ro" -v "$HERE:/h:ro" -v "$SCR/sc-$v-$b:/w" "$IMG" \
    bash /h/scenario.sh "$v" "$b" 2>&1 | sed "s/^/[$v\/$b] /"
  rc=${PIPESTATUS[0]}; echo "# scenario $v/$b exit=$rc"; [ "$rc" = 0 ] || FAILS=$((FAILS + 1))
  cp "$SCR/sc-$v-$b/rows.tsv" "$OUT/rows-$v-$b.tsv"
  mkdir -p "$OUT/manifests/$v-$b"; cp "$SCR/sc-$v-$b/manifests/"* "$OUT/manifests/$v-$b/"
done; done
echo "\$ tables.py rows-*.tsv > results.md"
python3 -I "$HERE/tables.py" "$OUT"/rows-base-file.tsv "$OUT"/rows-base-redb.tsv "$OUT"/rows-head-file.tsv "$OUT"/rows-head-redb.tsv > "$OUT/results.md"
rc=$?; cat "$OUT/results.md"; echo "# exit=$rc"
check "tables.py: UNEXPECTED 0" [ "$rc" = 0 ]

echo "## 6. merge compatibility: #615 and #618 onto pinned main $MAIN_SHA, both orders"
x git -C "$WORK/src" fetch -q origin
check "pinned main $MAIN_SHA is on origin/main" git -C "$WORK/src" merge-base --is-ancestor "$MAIN_SHA" origin/main
merge_order() { # merge_order <name> <first-sha> <second-sha> <tests-of-second (csv)>
  local name=$1 first=$2 second=$3 names=$4 conflicts
  x git -C "$WORK/src" worktree add -q -b "$name" "$SCR/$name" "$MAIN_SHA"
  x git -C "$SCR/$name" -c user.name=pr618-review -c user.email=review@invalid merge --no-ff --no-edit -q "$first"
  echo "\$ git merge --no-ff --no-edit $second"
  git -C "$SCR/$name" -c user.name=pr618-review -c user.email=review@invalid merge --no-ff --no-edit "$second" 2>&1; echo "# exit=$? (conflict expected)"
  conflicts=$(git -C "$SCR/$name" diff --name-only --diff-filter=U)
  echo "# conflicted files: ${conflicts:-none}; conflict markers: $(grep -c '^<<<<<<<' "$SCR/$name/$TF")"
  check "$name: only $TF conflicts" [ "$conflicts" = "$TF" ]
  echo "\$ resolve_tests.py <$TF at $first-merged HEAD> <$TF at $second> $names $TF"
  git -C "$SCR/$name" show "HEAD:$TF" > "$SCR/$name-ours.rs"
  git -C "$WORK/src" show "$second:$TF" > "$SCR/$name-other.rs"
  python3 -I "$HERE/resolve_tests.py" "$SCR/$name-ours.rs" "$SCR/$name-other.rs" "$names" "$SCR/$name/$TF"; echo "# exit=$?"
  x git -C "$SCR/$name" add "$TF"
  x git -C "$SCR/$name" -c user.name=pr618-review -c user.email=review@invalid commit -q --no-edit
  for t in "$TEST" "$T615A" "$T615B"; do
    check "$name: test fn $t present once" [ "$(grep -c "    fn $t()" "$SCR/$name/$TF")" = 1 ]
  done
  check "$name: no conflict markers left" [ "$(grep -cE '^(<<<<<<<|=======|>>>>>>>)' "$SCR/$name/$TF")" = 0 ]
  echo "# $name: diff --stat main..merge"; git -C "$SCR/$name" diff --stat "$MAIN_SHA" HEAD
}
merge_order order-615-then-618 "$PR615_SHA" "$HEAD_SHA" "$TEST"
merge_order order-618-then-615 "$HEAD_SHA" "$PR615_SHA" "$T615A,$T615B"
echo "\$ git diff --stat order-615-then-618 order-618-then-615   (must differ only in test order)"
git -C "$WORK/src" diff --stat order-615-then-618 order-618-then-615
check "both orders: identical trees outside $TF" [ -z "$(git -C "$WORK/src" diff --name-only order-615-then-618 order-618-then-615 -- . ":!$TF")" ]
check "both orders: same test file content up to fn order (sorted lines equal)" cmp -s \
  <(git -C "$WORK/src" show "order-615-then-618:$TF" | sort) <(git -C "$WORK/src" show "order-618-then-615:$TF" | sort)
for o in order-615-then-618 order-618-then-615; do
  echo "\$ l1v2-cargo.sh $o $(tgt merge) test --locked -p postfiat-node --lib --no-run   (1 job)"
  t0=$(date +%s); L1V2_JOBS=1 "$CARGO" "$SCR/$o" "$(tgt merge)" test --locked -p postfiat-node --lib --no-run > "$SCR/norun-$o.txt" 2>&1
  rc=$?; quiet < "$SCR/norun-$o.txt" | tail -n 5; echo "# exit=$rc seconds=$(( $(date +%s) - t0 ))"; [ $rc = 0 ] || FAILS=$((FAILS + 1))
  e=$(exe "$SCR/norun-$o.txt" src/lib.rs)
  echo "\$ [container --network none, $o tree at /src] /target/$e $TEST $T615A $T615B --test-threads 1"
  timeout -k 10 3600 docker run --rm --network none --cpus 2 --memory 4g --memory-swap 4g --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -v "$SCR/$o:/src" -w /src/crates/node -v "$HOME/.cache/$(tgt merge):/target" "$IMG" \
    "/target/$e" "$TEST" "$T615A" "$T615B" --test-threads 1 > "$SCR/t-merge-$o.txt" 2>&1
  echo "# exit=$?"; grep -E '^test |^test result:' "$SCR/t-merge-$o.txt"
  check "$o: 3 passed, 0 failed" grep -q '^test result: ok. 3 passed; 0 failed' "$SCR/t-merge-$o.txt"
done

echo "## 7. live-node guard (after), artifacts, cleanup"
live after
check "validator node container unchanged (id/started/restarts)" cmp -s "$SCR/live-before-validator.txt" "$SCR/live-after-validator.txt"
check "sentry node container unchanged (id/started/restarts)" cmp -s "$SCR/live-before-sentry.txt" "$SCR/live-after-sentry.txt"
rm -rf "${HOME:?}/.cache/$(tgt merge)"
for o in order-615-then-618 order-618-then-615; do git -C "$WORK/src" worktree remove --force "$SCR/$o"; done
echo "# artifacts in out-dir:"; (cd "$OUT" && find . -type f | sort | head -100)
echo "# task_b0bb PR #618 review run 04 (recheck) end $(date -u +%FT%TZ) fails=$FAILS"
rm -rf "$SCR"
exit $(( FAILS > 0 ))
