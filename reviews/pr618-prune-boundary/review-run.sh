#!/usr/bin/env bash
# Recorded Linux review of postfiatorg/postfiatl1v2 PR #618 (bradsbots, "Refuse a prune boundary
# that removes no block in history-prune-plan", fixes #612; head 95585e6) against base 1a52466.
#   1. live-node guard (before): docker inspect of the validator and sentry node containers only;
#      anonymous clone; pins for #618 head, base, #615 head; PR states read anonymously
#   2. toolchain from rust-toolchain.toml (1.95.0); sealed builds: postfiat-node at base and at
#      head, each with --locked in an EMPTY target dir (throwaway rust:1.95.0-bookworm container,
#      l1v2-cargo.sh); rustc -Vv and binary sha256
#   3. RED/GREEN: the PR's test at head (pass) and at base + only the PR's test file (must fail
#      at the FIRST plan, height 0); test executables run in --network none containers
#   4. cargo fmt --all --check and cargo clippy --workspace --all-targets -D warnings at head
#   5. postfiat-node tests (all targets, --no-fail-fast) at head: counts and failing set; every
#      head failure re-run isolated (--exact, 1 thread) 3x at head and 3x at base+PR test; a
#      failure that is 0/3 at head and 3/3 at base is a PR regression (full base suite not run:
#      ~5 h on this 4-CPU host, see README)
#   6. scenario.sh: real CLI on file + redb backends x base + head (6 boundary cases, data-dir
#      manifests around every refused call, post-refusal rpc-serve status/ledger), tables.py
#   7. merge compatibility: pinned #615 and #618 onto the pinned current main in both orders,
#      conflicts recorded and resolved by resolve_tests.py keeping all three tests, the three
#      tests run in each order
#   8. live-node guard (after), artifact list, cleanup of target dirs
# Usage: review-run.sh <out-dir>   (prints to stdout; the caller tees it to a log; tables,
#        rows, manifests and failing-test lists are written to <out-dir>)
set -uo pipefail
export TZ=UTC
HEAD_SHA=95585e65a7ac66bee97a1cdccc902396844e668a
BASE_SHA=1a5246652895e5fc838dfa73c8b6d4f20e21aa8e
MB_SHA=4b82ac9662672bccc05c8e47d7bc4920f0b1dffe # merge-base of #618 (and #615) with main
PR615_SHA=3c49574efe7392d74994e65df52bd11ae8d2230a
MAIN_SHA=${MAIN_SHA:?set MAIN_SHA to the pinned origin/main commit}
TEST=history_prune_plan_refuses_a_boundary_that_removes_no_block
T615A=metrics_burned_fee_total_keeps_pruned_burns_after_history_prune
T615B=metrics_burned_fee_total_counts_each_burn_once_while_prune_is_pending
TF=crates/node/src/tests/governance_history_manifest_tests.rs
HERE=$(cd "$(dirname "$0")" && pwd)
OUT=$(mkdir -p "$1" && cd "$1" && pwd)
WORK=$(mktemp -d "$HOME/.cache/pr618rec.XXXXXX"); chmod 755 "$WORK"
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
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
  "$CARGO" "$WORK/$tree" "$t" "$@" > "$WORK/$name.txt" 2>&1; rc=$?
  quiet < "$WORK/$name.txt" | grep -vE '^test .* \.\.\. ok$' | tail -n 40
  echo "# exit=$rc seconds=$(( $(date +%s) - t0 ))"
  return $rc
}
ntest() { # ntest <label> <target-name> <exe-relpath> <expect-rc> <args...>: test exe in a --network none container
  local label=$1 t=$2 exe=$3 want=$4 rc; shift 4
  echo "\$ [container --network none, target dir read-only] /target/$exe $*"
  timeout -k 10 3600 docker run --rm --network none --cpus 2 --memory 4g --memory-swap 4g \
    --user "$(id -u):$(id -g)" -e HOME=/tmp -e TMPDIR=/tmp --tmpfs /tmp:exec,size=1g \
    -v "$HOME/.cache/$t:/target:ro" "$IMG" "/target/$exe" "$@" > "$WORK/t-$label.txt" 2>&1
  rc=$?
  grep -E '^test .* \.\.\. (ok|FAILED|ignored)$|^test result:|^running ' "$WORK/t-$label.txt"
  grep -A4 'panicked at' "$WORK/t-$label.txt" | cut -c1-300
  echo "# exit=$rc (expected $want)"
  [ "$want" = any ] || [ "$rc" = "$want" ] || FAILS=$((FAILS + 1))
}
lib_exe() { sed -n 's|.*Executable unittests src/lib.rs (/target/\(.*\))$|\1|p' "$WORK/$1.txt" | head -1; }
live() {
  echo "# live node containers ($1): read-only docker inspect (no exec, stop or restart)"
  docker inspect -f '{{.Name}} id={{.Id}} started={{.State.StartedAt}} restarts={{.RestartCount}} running={{.State.Running}}' postfiatd | tee "$WORK/live-$1-validator.txt"
  ssh relay "docker inspect -f '{{.Name}} id={{.Id}} started={{.State.StartedAt}} restarts={{.RestartCount}} running={{.State.Running}}' postfiatd-sentry" </dev/null | tee "$WORK/live-$1-sentry.txt"
}

echo "# task_b0bb PR #618 review run start $(date -u +%FT%TZ)"
for f in review-run.sh l1v2-cargo.sh scenario.sh manifest.py logical.py rpcq.py tables.py resolve_tests.py; do
  echo "# script sha256 $(sha256sum "$HERE/$f" | cut -c1-64) $f"
done
x uname -srm
x grep PRETTY_NAME /etc/os-release
x nproc
x docker image inspect -f '{{.Id}}' "$IMG"

echo "## 1. live-node guard (before), anonymous clone, pins, PR state"
live before
x env GIT_TERMINAL_PROMPT=0 git -c credential.helper= clone -q https://github.com/postfiatorg/postfiatl1v2.git "$WORK/src"
x git -C "$WORK/src" fetch -q origin pull/618/head:pr618 pull/615/head:pr615
check "PR #618 head = $HEAD_SHA" [ "$(git -C "$WORK/src" rev-parse pr618)" = "$HEAD_SHA" ]
check "PR #615 head = $PR615_SHA" [ "$(git -C "$WORK/src" rev-parse pr615)" = "$PR615_SHA" ]
check "base $BASE_SHA is on origin/main" git -C "$WORK/src" merge-base --is-ancestor "$BASE_SHA" origin/main
check "pinned main $MAIN_SHA is on origin/main" git -C "$WORK/src" merge-base --is-ancestor "$MAIN_SHA" origin/main
check "merge-base(#618 head, main) = $MB_SHA" [ "$(git -C "$WORK/src" merge-base "$HEAD_SHA" "$MAIN_SHA")" = "$MB_SHA" ]
check "merge-base $MB_SHA is an ancestor of base $BASE_SHA" git -C "$WORK/src" merge-base --is-ancestor "$MB_SHA" "$BASE_SHA"
echo "# origin/main now = $(git -C "$WORK/src" rev-parse origin/main); pinned main = $MAIN_SHA"
for n in 618 615; do
  curl -s "https://api.github.com/repos/postfiatorg/postfiatl1v2/pulls/$n" > "$WORK/pr$n.json"
  python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); print("# anonymous api.github.com pulls/%s: state=%s merged=%s head=%s base_ref=%s base_sha=%s updated=%s" % (d["number"], d["state"], d["merged"], d["head"]["sha"], d["base"]["ref"], d["base"]["sha"], d["updated_at"]))' "$WORK/pr$n.json"
done
check "PR #618 open, not merged, head unchanged" python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); sys.exit(not (d["state"]=="open" and not d["merged"] and d["head"]["sha"]==sys.argv[2]))' "$WORK/pr618.json" "$HEAD_SHA"
x git -C "$WORK/src" log --format='%H %s' "$MB_SHA..$HEAD_SHA"
x git -C "$WORK/src" diff --stat "$MB_SHA" "$HEAD_SHA"

echo "## 2. toolchain, trees, sealed builds"
x git -C "$WORK/src" worktree add -q --detach "$WORK/head" "$HEAD_SHA"
x git -C "$WORK/src" worktree add -q --detach "$WORK/base" "$BASE_SHA"
x git -C "$WORK/src" worktree add -q --detach "$WORK/red" "$BASE_SHA"
x cat "$WORK/head/rust-toolchain.toml"
check "rust-toolchain.toml identical at base and head" cmp -s "$WORK/head/rust-toolchain.toml" "$WORK/base/rust-toolchain.toml"
echo "\$ [container, mounted rustup home, cwd = head tree] rustc -Vv; cargo -V; cargo fmt --version; cargo clippy --version"
docker run --rm --user "$(id -u):$(id -g)" -e RUSTUP_HOME=/rustup -e CARGO_HOME=/cargo -e PATH=/usr/local/cargo/bin:/usr/bin:/bin \
  -v "$HOME/.cache/l1v2-rustup:/rustup:ro" -v "$HOME/.cache/l1v2-cargo:/cargo:ro" -v "$WORK/head:/src:ro" -w /src "$IMG" \
  sh -c 'rustc -Vv && cargo -V && cargo fmt --version && cargo clippy --version'; rc=$?; echo "# exit=$rc"; [ $rc = 0 ] || FAILS=$((FAILS + 1))
for v in head base; do
  cargo_step "$v" "$(tgt "$v")" "build-$v" build --locked -p postfiat-node --bin postfiat-node || FAILS=$((FAILS + 1))
  echo "# $v postfiat-node sha256 $(sha256sum "$HOME/.cache/$(tgt "$v")/debug/postfiat-node" | cut -c1-64)"
done

echo "## 3. RED/GREEN: the PR's test"
echo "\$ git -C red diff $MB_SHA $HEAD_SHA -- $TF | git apply   (the PR's only test change, onto base)"
git -C "$WORK/src" diff "$MB_SHA" "$HEAD_SHA" -- "$TF" > "$WORK/pr-test.diff"
git -C "$WORK/red" apply "$WORK/pr-test.diff"; rc=$?; echo "# exit=$rc"; [ $rc = 0 ] || FAILS=$((FAILS + 1))
x git -C "$WORK/red" diff --numstat
check "red tree: the test file is the only change, pure addition (93/0)" [ "$(git -C "$WORK/red" diff --numstat)" = "$(printf '93\t0\t%s' "$TF")" ]
check "red tree: test file == head blob" [ "$(git -C "$WORK/red" hash-object "$TF")" = "$(git -C "$WORK/src" rev-parse "$HEAD_SHA:$TF")" ]
check "red tree: history.rs == base (fix absent)" [ "$(git -C "$WORK/red" hash-object crates/node/src/history.rs)" = "$(git -C "$WORK/src" rev-parse "$BASE_SHA:crates/node/src/history.rs")" ]
cargo_step head "$(tgt head)" norun-head test --locked -p postfiat-node --lib --no-run || FAILS=$((FAILS + 1))
cargo_step red "$(tgt base)" norun-red test --locked -p postfiat-node --lib --no-run || FAILS=$((FAILS + 1))
ntest green-head "$(tgt head)" "$(lib_exe norun-head)" 0 "$TEST" --test-threads 1
check "GREEN: head 1 passed, 0 failed" grep -q '^test result: ok. 1 passed; 0 failed' "$WORK/t-green-head.txt"
ntest red-base "$(tgt base)" "$(lib_exe norun-red)" 101 "$TEST" --test-threads 1
check "RED: base+test 0 passed, 1 failed" grep -q '^test result: FAILED. 0 passed; 1 failed' "$WORK/t-red-base.txt"
check "RED fails at the FIRST plan (height 0: 'height 0 removes no block' assertion)" grep -q 'height 0 removes no block' "$WORK/t-red-base.txt"

echo "## 4. rustfmt and workspace clippy at head"
cargo_step head "$(tgt head)" fmt fmt --all -- --check; rc=$?
check "rustfmt --check exit 0" [ "$rc" = 0 ]
check "rustfmt: no 'Diff in' lines" [ "$(grep -c '^Diff in' "$WORK/fmt.txt")" = 0 ]
cargo_step head "$(tgt head)" clippy clippy -j 2 --locked --workspace --all-targets -- -D warnings; rc=$?
check "clippy --workspace --all-targets -D warnings exit 0 at head" [ "$rc" = 0 ]

echo "## 5. postfiat-node tests at head (lib in fresh-process chunks; bins, integration and doc tests via cargo); each head failure re-run isolated at head and base"
# 1 build job: with 2, run 01 had rustc for the lib test target OOM-killed in the 4 GB container.
# The lib tests run in chunks, each a fresh test process: in run 02 one process for all 1084 lib tests was OOM-killed
# (4.1 GB RSS) after ~3 h and 557 tests, while the test then running stayed under 140 MB alone for 33 min (dev check).
L1V2_JOBS=1 cargo_step head "$(tgt head)" suite-head test --locked -p postfiat-node --no-fail-fast --bins --test '*' -- --test-threads 2
SUITE_RC=$?; echo "# head suite (bins + integration tests) exit=$SUITE_RC"
L1V2_JOBS=1 cargo_step head "$(tgt head)" suite-head-doc test --locked -p postfiat-node --doc
DOC_RC=$?; echo "# head doc tests exit=$DOC_RC"
rc_ok() { local r; for r; do [ "$r" = 0 ] || [ "$r" = 101 ] || return 1; done; }  # 101 = test failures, not a kill
check "cargo finished the bins + integration and doc test runs (exit 0, or 101 = test failures)" rc_ok "$SUITE_RC" "$DOC_RC"
LIBEXE=$(lib_exe norun-head)
echo "\$ [container --network none] /target/$LIBEXE --list --format terse"
docker run --rm --network none --cpus 2 --memory 4g --memory-swap 4g --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$HOME/.cache/$(tgt head):/target:ro" "$IMG" "/target/$LIBEXE" --list --format terse 2>/dev/null \
  | sed -n 's/: test$//p' > "$OUT/lib-tests.txt"
NLIB=$(wc -l < "$OUT/lib-tests.txt"); echo "# lib tests listed: $NLIB"
check "lib test list is not empty" [ "$NLIB" -gt 0 ]
CHUNKS=11
split -n r/$CHUNKS -d -a 2 "$OUT/lib-tests.txt" "$WORK/libchunk-"
: > "$OUT/lib-chunks.tsv"
for c in "$WORK"/libchunk-*; do
  k=${c##*-}; n=$(wc -l < "$c"); t0=$(date +%s)
  echo "\$ [container --network none, 4 GB, fresh process] /target/$LIBEXE <$n names of chunk $k> --exact --test-threads 2"
  mapfile -t chunk_names < "$c"
  timeout -k 10 21600 docker run --rm --network none --cpus 2 --memory 4g --memory-swap 4g \
    --user "$(id -u):$(id -g)" -e HOME=/tmp -e TMPDIR=/tmp --tmpfs /tmp:exec,size=1g \
    -v "$HOME/.cache/$(tgt head):/target:ro" "$IMG" "/target/$LIBEXE" "${chunk_names[@]}" --exact --test-threads 2 \
    > "$WORK/suite-lib-$k.txt" 2>&1
  rc=$?
  grep -E '^test .* \.\.\. FAILED$|^test result:' "$WORK/suite-lib-$k.txt" | tail -n 5
  echo "# chunk $k: $n tests exit=$rc seconds=$(( $(date +%s) - t0 ))"
  printf '%s\t%s\t%s\n' "$k" "$n" "$rc" >> "$OUT/lib-chunks.tsv"
done
cat "$WORK"/suite-lib-*.txt > "$WORK/suite-lib.txt"
# shellcheck disable=SC2016  # awk program, not a shell expansion
check "every lib chunk exited 0 or 101 (no OOM kill or timeout)" awk -F'\t' '$3 != 0 && $3 != 101 { bad++ } END { exit !(NR > 0 && bad == 0) }' "$OUT/lib-chunks.tsv"
# shellcheck disable=SC2016  # awk program, not a shell expansion
check "bins + integration + doc tests: every test binary ran to the end (no signal, no exit other than 101)" awk '
  /\(signal: / { bad++ } /process didn.t exit successfully/ && !/\(exit status: 101\)/ { bad++ } /^error: could not compile/ { bad++ }
  /^test result: / { t++ } END { exit !(t > 0 && bad == 0) }' "$WORK/suite-head.txt" "$WORK/suite-head-doc.txt"
python3 -I - "$OUT/suite-head-failed.txt" "$NLIB" "$WORK/suite-head.txt" "$WORK/suite-head-doc.txt" "$WORK"/suite-lib-*.txt <<'EOF'
import re, sys
# some tests re-run the test binary as a child for one test; the child prints its own summary line
# ('1 passed; ... N filtered out') before the parent's; those child lines are not counted
p = f = i = 0
failed, lib_seen = [], 0
for name in sys.argv[3:]:
  lib = "/suite-lib-" in name
  target = "src/lib.rs" if lib else "?"
  last = None
  for line in open(name, encoding="utf-8", errors="replace"):
    m = re.match(r"\s+(?:Running (?:unittests )?(\S+)|(Doc-tests) \S+)", line)
    if m:
        target = m[1] or m[2]
    m = re.match(r"test result: \w+\. (\d+) passed; (\d+) failed; (\d+) ignored; \d+ measured; (\d+) filtered out", line)
    if m and not (sum(map(int, m.groups()[:3])) == 1 and int(m[4]) > 0):
        p, f, i = p + int(m[1]), f + int(m[2]), i + int(m[3])
        last = m
    m = re.match(r"test (\S+) \.\.\. FAILED$", line)
    if m:
        failed.append((target, m[1]))
  if lib and last:
    lib_seen += sum(map(int, last.groups()[:3]))
failed = sorted(set(failed))
open(sys.argv[1], "w").write("".join(f"{t}\t{n}\n" for t, n in failed))
print(f"# head totals (lib chunks + bins + integration + doc): passed={p} failed={f} ignored={i}")
print(f"# lib tests listed={sys.argv[2]} reported by the chunk summaries={lib_seen}")
open(sys.argv[1] + ".totals", "w").write(f"{p} {f} {i} {lib_seen}\n")
for t, n in failed:
    print(f"#   head FAILED [{t}] {n}")
EOF
# shellcheck disable=SC2016  # awk program, not a shell expansion
check "every listed lib test ran (chunk summaries add up to the list)" awk -v n="$NLIB" '$4 == n && n > 0 { ok = 1 } END { exit !ok }' "$OUT/suite-head-failed.txt.totals"
# shellcheck disable=SC2016  # awk program, not a shell expansion
check "the head suite compiled and ran tests (passed > 0)" awk '$1 > 0 { ok = 1 } END { exit !ok }' "$OUT/suite-head-failed.txt.totals"
check "the PR test passed inside the head lib suite" grep -q "^test .*$TEST \.\.\. ok$" "$WORK/suite-lib.txt"
: > "$OUT/isolated-reruns.tsv"
while IFS=$'\t' read -r target name; do
  case $target in
    src/lib.rs) sel=(--lib) ;;
    src/main.rs) sel=(--bin postfiat-node) ;;
    *) echo "CHECK FAIL head failure outside src/lib.rs and src/main.rs not compared: $name"; FAILS=$((FAILS + 1)); continue ;;
  esac
  for v in head base; do
    tree="head"; [ "$v" = base ] && tree="red"
    nr="norun-$tree-${target//\//_}"
    if [ ! -f "$WORK/$nr.txt" ]; then
      L1V2_JOBS=1 cargo_step "$tree" "$(tgt "$v")" "$nr" test --locked -p postfiat-node "${sel[@]}" --no-run < /dev/null || FAILS=$((FAILS + 1))
    fi
    exe=$(sed -n "s|.*Executable unittests $target (/target/\(.*\))\$|\1|p" "$WORK/$nr.txt" | head -1)
    passed=0
    for k in 1 2 3; do
      ntest "iso-$v-$k" "$(tgt "$v")" "$exe" any "$name" --exact --test-threads 1
      # last summary line = the test binary's own (child re-runs of the binary print earlier ones)
      if grep '^test result: ' "$WORK/t-iso-$v-$k.txt" | tail -n 1 | grep -q '^test result: ok. 1 passed; 0 failed'; then passed=$((passed + 1)); fi
    done
    echo "# isolated $v: $name passed $passed/3"
    printf '%s\t%s\t%s/3\n' "$name" "$v" "$passed" >> "$OUT/isolated-reruns.tsv"
  done
done < "$OUT/suite-head-failed.txt"
echo "\$ cat isolated-reruns.tsv   (name, tree, isolated passes)"
cat "$OUT/isolated-reruns.tsv"
check "no head-only failure: no test fails 3/3 isolated at head while passing 3/3 at base" python3 -I -c '
import sys, collections
r = collections.defaultdict(dict)
for l in open(sys.argv[1]):
    n, v, k = l.rstrip("\n").split("\t"); r[n][v] = k
sys.exit(any(d.get("head") == "0/3" and d.get("base") == "3/3" for d in r.values()))' "$OUT/isolated-reruns.tsv"

echo "## 6. real CLI scenarios: file + redb backends x base + head"
for v in base head; do for b in file redb; do
  mkdir -p "$WORK/sc-$v-$b"; chmod 777 "$WORK/sc-$v-$b"
  echo "\$ [container --network none, binary + this folder read-only] scenario.sh $v $b"
  timeout -k 10 1200 docker run --rm --network none --cpus 2 --memory 3g --memory-swap 3g --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -v "$HOME/.cache/$(tgt "$v")/debug:/b:ro" -v "$HERE:/h:ro" -v "$WORK/sc-$v-$b:/w" "$IMG" \
    bash /h/scenario.sh "$v" "$b" 2>&1 | sed "s/^/[$v\/$b] /"
  rc=${PIPESTATUS[0]}; echo "# scenario $v/$b exit=$rc"; [ "$rc" = 0 ] || FAILS=$((FAILS + 1))
  cp "$WORK/sc-$v-$b/rows.tsv" "$OUT/rows-$v-$b.tsv"
  mkdir -p "$OUT/manifests/$v-$b"; cp "$WORK/sc-$v-$b/manifests/"* "$OUT/manifests/$v-$b/"
done; done
echo "\$ tables.py rows-*.tsv > results.md"
python3 -I "$HERE/tables.py" "$OUT"/rows-base-file.tsv "$OUT"/rows-base-redb.tsv "$OUT"/rows-head-file.tsv "$OUT"/rows-head-redb.tsv > "$OUT/results.md"
rc=$?; cat "$OUT/results.md"; echo "# exit=$rc"
check "tables.py: UNEXPECTED 0" [ "$rc" = 0 ]

echo "## 7. merge compatibility: #615 and #618 onto pinned main $MAIN_SHA, both orders"
merge_order() { # merge_order <name> <first-sha> <second-sha> <tests-of-second (csv)>
  local name=$1 first=$2 second=$3 names=$4 conflicts
  x git -C "$WORK/src" worktree add -q -b "$name" "$WORK/$name" "$MAIN_SHA"
  x git -C "$WORK/$name" -c user.name=pr618-review -c user.email=review@invalid merge --no-ff --no-edit -q "$first"
  echo "\$ git merge --no-ff --no-edit $second"
  git -C "$WORK/$name" -c user.name=pr618-review -c user.email=review@invalid merge --no-ff --no-edit "$second" 2>&1; echo "# exit=$? (conflict expected)"
  conflicts=$(git -C "$WORK/$name" diff --name-only --diff-filter=U)
  echo "# conflicted files: ${conflicts:-none}; conflict markers: $(grep -c '^<<<<<<<' "$WORK/$name/$TF")"
  check "$name: only $TF conflicts" [ "$conflicts" = "$TF" ]
  echo "\$ resolve_tests.py <$TF at $first-merged HEAD> <$TF at $second> $names $TF"
  git -C "$WORK/$name" show "HEAD:$TF" > "$WORK/$name-ours.rs"
  git -C "$WORK/src" show "$second:$TF" > "$WORK/$name-other.rs"
  python3 -I "$HERE/resolve_tests.py" "$WORK/$name-ours.rs" "$WORK/$name-other.rs" "$names" "$WORK/$name/$TF"; echo "# exit=$?"
  x git -C "$WORK/$name" add "$TF"
  x git -C "$WORK/$name" -c user.name=pr618-review -c user.email=review@invalid commit -q --no-edit
  for t in "$TEST" "$T615A" "$T615B"; do
    check "$name: test fn $t present once" [ "$(grep -c "    fn $t()" "$WORK/$name/$TF")" = 1 ]
  done
  check "$name: no conflict markers left" [ "$(grep -cE '^(<<<<<<<|=======|>>>>>>>)' "$WORK/$name/$TF")" = 0 ]
  echo "# $name: diff --stat main..merge"; git -C "$WORK/$name" diff --stat "$MAIN_SHA" HEAD
}
merge_order order-615-then-618 "$PR615_SHA" "$HEAD_SHA" "$TEST"
merge_order order-618-then-615 "$HEAD_SHA" "$PR615_SHA" "$T615A,$T615B"
echo "\$ git diff --stat order-615-then-618 order-618-then-615   (must differ only in test order)"
git -C "$WORK/src" diff --stat order-615-then-618 order-618-then-615
check "both orders: identical trees outside $TF" [ -z "$(git -C "$WORK/src" diff --name-only order-615-then-618 order-618-then-615 -- . ":!$TF")" ]
check "both orders: same test file content up to fn order (sorted lines equal)" cmp -s \
  <(git -C "$WORK/src" show "order-615-then-618:$TF" | sort) <(git -C "$WORK/src" show "order-618-then-615:$TF" | sort)
for o in order-615-then-618 order-618-then-615; do
  cargo_step "$o" "$(tgt merge)" "norun-$o" test --locked -p postfiat-node --lib --no-run || FAILS=$((FAILS + 1))
  ntest "merge-$o" "$(tgt merge)" "$(lib_exe "norun-$o")" 0 "$TEST" "$T615A" "$T615B" --test-threads 1
  check "$o: 3 passed, 0 failed" grep -q '^test result: ok. 3 passed; 0 failed' "$WORK/t-merge-$o.txt"
done

echo "## 8. live-node guard (after), cleanup"
live after
check "validator node container unchanged (id/started/restarts)" cmp -s "$WORK/live-before-validator.txt" "$WORK/live-after-validator.txt"
check "sentry node container unchanged (id/started/restarts)" cmp -s "$WORK/live-before-sentry.txt" "$WORK/live-after-sentry.txt"
for v in head base merge; do rm -rf "${HOME:?}/.cache/$(tgt "$v")"; done
git -C "$WORK/src" worktree prune
echo "# artifacts in out-dir:"; (cd "$OUT" && find . -type f | sort | head -100)
echo "# task_b0bb PR #618 review run end $(date -u +%FT%TZ) fails=$FAILS"
rm -rf "$WORK"
exit $(( FAILS > 0 ))
