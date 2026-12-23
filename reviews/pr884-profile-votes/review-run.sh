#!/usr/bin/env bash
# Independent Linux review of postfiatorg/postfiatl1v2 PR #884 ("python: read blocks of a validator profile chain",
# kwandoletcher): the Python SDK, PQ wallets and uptime observer reading validator-profile block certificates.
# Usage: review-run.sh <postfiatl1v2 clone> <scratch dir> <out dir>
#   <postfiatl1v2 clone>  any full clone of the public repo (the pinned commits are fetched by SHA)
#   <scratch dir>         new or empty dir on an exec-capable path with >= 30 GB free (clones, venv, Rust target)
#   <out dir>             new or empty dir; receives the per-height reader JSONL and the rehearsal stdout
# Optional env: CARGO_CACHE=<dir> reuses a cargo registry + rustup dir (subdirs cargo/, rustup/) and TARGET_CACHE=<dir>
#   a cargo target dir (cargo rebuilds anything that differs from the pinned sources); both default to <scratch>.
# Network: git fetch / ls-remote of the public repo, one unauthenticated GitHub API read of the PR, PyPI (hash-locked
# requirements-test.txt) and crates.io (Cargo.lock, --locked) inside throwaway containers of the local images
# python:3.12-slim and rust:1.95.0-bookworm (never pulled here). Every test, the rehearsal and the readers run with
# --network none. The rehearsal is a disposable six-validator loopback devnet whose keys are generated in the scratch
# dir by the PR's own fixture tool; no live node, key, wallet or RPC is touched.
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N" (N = failed CHECK lines); exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8

HEAD=87640fce2c32ee3cd20f9cc7ae11478226e41601   # PR head reviewed
BASE=804fdb674699c5e39db2355158d9ca9dfe2c9676   # main when the review was requested (= merge base)
PR=884
API=https://api.github.com/repos/postfiatorg/postfiatl1v2/pulls/$PR
PYIMG=python:3.12-slim
RSIMG=rust:1.95.0-bookworm
TEST=python/tests/test_profile_block_votes.py
NEW_TESTS=28
HERE=$(cd "$(dirname "$0")" && pwd)

[ $# -eq 3 ] || { echo "usage: $0 <postfiatl1v2 clone> <scratch dir> <out dir>" >&2; exit 2; }
for tool in git python3 curl grep sed sort comm awk sha256sum docker mktemp; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
for img in "$PYIMG" "$RSIMG"; do
  docker image inspect "$img" >/dev/null 2>&1 || { echo "missing local docker image: $img" >&2; exit 2; }
done
GIT_BIN=$(command -v git); GIT_CORE=$(git --exec-path)
REPO=$(cd "$1" && pwd) || exit 2
mkdir -p "$2" "$3" && SCR=$(cd "$2" && pwd) && OUT=$(cd "$3" && pwd) || exit 2
[ -z "$(ls -A "$SCR")" ] || { echo "not empty: $SCR" >&2; exit 2; }
[ -z "$(ls -A "$OUT")" ] || { echo "not empty: $OUT" >&2; exit 2; }
CC=${CARGO_CACHE:-$SCR/cargo-cache}; TGT=${TARGET_CACHE:-$SCR/target}
mkdir -p "$CC/cargo" "$CC/rustup" "$TGT" "$SCR/home" || exit 2
CC=$(cd "$CC" && pwd); TGT=$(cd "$TGT" && pwd)
AVAIL_GIB=$(df -Pk "$SCR" | awk 'NR == 2 {print int($4 / 1048576)}')
[ "$AVAIL_GIB" -ge 30 ] || { echo "need >= 30 GiB free under $SCR (have $AVAIL_GIB)" >&2; exit 2; }

fails=0
check() { # <0|1> <text>
  if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi
}
step() { echo; echo "## $*"; }
red() { sed "s|$SCR|<scratch>|g; s|$OUT|<out>|g; s|$HERE|<bundle>|g; s|$REPO|<l1v2>|g; s|$TGT|<target>|g; s|$CC|<cargo-cache>|g; s|$HOME|<home>|g"; }
py() { # <network: net|none> <workdir> <cmd...>: throwaway python container as this user; git from the host, ro
  docker run --rm --network "$( [ "$1" = net ] && echo bridge || echo none )" --memory 3g --cpus 2 \
    --user "$(id -u):$(id -g)" -e HOME="$SCR/home" -e PYTHONDONTWRITEBYTECODE=1 \
    -v /etc/passwd:/etc/passwd:ro -v /etc/group:/etc/group:ro \
    -v "$GIT_BIN:/usr/bin/git:ro" -v "$GIT_CORE:/usr/lib/git-core:ro" -v /usr/share/git-core:/usr/share/git-core:ro -e GIT_EXEC_PATH=/usr/lib/git-core \
    -v "$SCR:$SCR" -v "$OUT:$OUT" -v "$TGT:$TGT:ro" -v "$HERE:/b:ro" -w "$2" "$PYIMG" "${@:3}"
}
cargo_box() { # <cmd...>: throwaway rust container, crates.io allowed, 1 job, 4 GiB
  docker run --rm --network bridge --memory 4g --memory-swap 4g --cpus 2 --user "$(id -u):$(id -g)" \
    -e RUSTUP_HOME=/rustup -e CARGO_HOME=/cargo -e CARGO_TARGET_DIR=/target -e CARGO_BUILD_JOBS=1 \
    -e CARGO_INCREMENTAL=0 -e PATH=/usr/local/cargo/bin:/usr/bin:/bin \
    -v "$CC/rustup:/rustup" -v "$CC/cargo:/cargo" -v "$TGT:/target" -v "$SCR/head:/src" -w /src "$RSIMG" nice -n 15 "$@"
}
VPY=$SCR/venv/bin/python

echo "pr884 profile votes review run - $(date -u +%FT%TZ)"
echo "head $HEAD"
echo "base $BASE"
echo "bundle files: $(cd "$HERE" && sha256sum review-run.sh edge_pr884.py mutants_pr884.py readers_pr884.py poll_patch.py | awk '{printf "%s=%s ", $2, substr($1, 1, 16)}')"
# shellcheck disable=SC1091
echo "host: $(. /etc/os-release && echo "$PRETTY_NAME"), $(nproc) cpus, $(awk '/MemTotal/ {printf "%.1f GiB", $2/1048576}' /proc/meminfo), docker $(docker version --format '{{.Server.Version}}' 2>/dev/null), images $PYIMG $(docker image inspect -f '{{.Id}}' "$PYIMG" | cut -c1-19) $RSIMG $(docker image inspect -f '{{.Id}}' "$RSIMG" | cut -c1-19)"
echo "caches: cargo $( [ "$CC" = "$SCR/cargo-cache" ] && echo fresh || echo reused) target $( [ "$TGT" = "$SCR/target" ] && echo fresh || echo reused)"

step "1. pins and diff scope"
git -C "$REPO" fetch -q origin "$HEAD" "$BASE" 2>/dev/null || echo "fetch by SHA failed (using local objects)"
LS=$(git -C "$REPO" ls-remote origin "refs/pull/$PR/head" refs/heads/main)
while read -r line; do echo "ls-remote $line"; done <<<"$LS"
grep -q "^$HEAD	refs/pull/$PR/head$" <<<"$LS"; check $? "PR #$PR head is still $HEAD"
PRJ=$(curl -fsS --retry 3 --max-time 30 "$API")
python3 -I -c 'import json, sys
p = json.load(sys.stdin)
print("api state=%s merged=%s head=%s base_ref=%s author=%s changed_files=%s additions=%s deletions=%s" % (p["state"],
      p["merged"], p["head"]["sha"], p["base"]["ref"], p["user"]["login"], p["changed_files"], p["additions"], p["deletions"]))' <<<"$PRJ" | tee "$SCR/api.txt"
grep -q "^api state=open merged=False head=$HEAD base_ref=main author=kwandoletcher changed_files=6 additions=267 deletions=10$" "$SCR/api.txt"
check $? "API: PR open, unmerged, head $HEAD, base main, author kwandoletcher, 6 files +267 -10"
[ "$(git -C "$REPO" merge-base "$HEAD" "$BASE")" = "$BASE" ]; check $? "merge-base(head, base) = base $BASE"
git -C "$REPO" diff --numstat "$BASE" "$HEAD" | sed 's/^/diff /'
EXPECTED_FILES="python/postfiat_rpc/compact_votes.py
python/postfiat_rpc/pq_browser.py
python/postfiat_rpc/pq_wallet.py
python/tests/test_profile_block_votes.py
scripts/devnet-validator-profile-check
scripts/validator-uptime-observer.py"
[ "$(git -C "$REPO" diff --name-only "$BASE" "$HEAD")" = "$EXPECTED_FILES" ]; check $? "diff is exactly the six pinned files"
RUSTISH=$(git -C "$REPO" diff --name-only "$BASE" "$HEAD" | grep -cE '\.rs$|(^|/)Cargo\.(toml|lock)$|^rust-toolchain|^crates/')
echo "Rust/Cargo files changed: $RUSTISH"
[ "$RUSTISH" -eq 0 ]; check $? "no Rust source, Cargo manifest/lock or crates/ change (the node binary is the base's)"
git clone -q --no-checkout "$REPO" "$SCR/base" && git -C "$SCR/base" checkout -q "$BASE"
git clone -q --no-checkout "$REPO" "$SCR/head" && git -C "$SCR/head" checkout -q "$HEAD"
for d in base head; do git -C "$SCR/$d" fetch -q "$REPO" '+refs/remotes/origin/*:refs/remotes/origin/*' 2>/dev/null; done
[ "$(git -C "$SCR/base" rev-parse HEAD)" = "$BASE" ] && [ "$(git -C "$SCR/head" rev-parse HEAD)" = "$HEAD" ]
check $? "scratch clones checked out at base and head"
cmp -s "$SCR/base/requirements-test.txt" "$SCR/head/requirements-test.txt"; check $? "requirements-test.txt identical at base and head"

step "2. hash-locked venv ($PYIMG)"
py net "$SCR" sh -c "python -m venv $SCR/venv && $VPY -m pip install -q --disable-pip-version-check --require-hashes -r $SCR/head/requirements-test.txt" 2>&1 | red | tail -5
py none "$SCR" "$VPY" -c 'import sys, pytest; print("python", sys.version.split()[0], "pytest", pytest.__version__)'
py none "$SCR" "$VPY" -c 'import pytest' 2>/dev/null; check $? "venv ready (pip --require-hashes)"

step "3. targeted tests: $TEST"
echo "\$ (head) python -m pytest -v $TEST"
py none "$SCR/head" env PYTHONPATH=python "$VPY" -m pytest -v -p no:cacheprovider "$TEST" > "$SCR/t-head.txt" 2>&1
grep -E 'PASSED|FAILED|ERROR|passed|failed' "$SCR/t-head.txt" | sed 's/ *\[ *[0-9]*%\]$//' | tee "$OUT/targeted-head.txt"
grep -c ' PASSED$' "$OUT/targeted-head.txt" > "$SCR/n"; HEAD_PASSED=$(cat "$SCR/n")
grep -qE "^=+ $NEW_TESTS passed in " "$OUT/targeted-head.txt" && [ "$HEAD_PASSED" -eq $NEW_TESTS ]
check $? "head: all $NEW_TESTS new tests pass"
echo "\$ (base + the new test file copied in, unchanged) python -m pytest $TEST"
cp "$SCR/head/$TEST" "$SCR/base/$TEST"
py none "$SCR/base" env PYTHONPATH=python "$VPY" -m pytest -q -p no:cacheprovider "$TEST" > "$SCR/t-base-copy.txt" 2>&1; rc=$?
grep -E "ImportError|^E |error|passed|failed" "$SCR/t-base-copy.txt" | red | head -6
[ $rc -ne 0 ] && grep -q "cannot import name 'block_voters' from 'postfiat_rpc.compact_votes'" "$SCR/t-base-copy.txt"
check $? "base + copied test: collection fails (block_voters does not exist on main)"
echo "\$ (base + copied test, import replaced by main's readers: block_voters = compact_voters(certificate, kind 1); accepting_voters ignores the header)"
python3 -I - "$SCR/base/$TEST" <<'PY'
import sys
p = sys.argv[1]; s = open(p).read()
old = "from postfiat_rpc.compact_votes import accepting_voters, block_voters\n"
new = ('from postfiat_rpc.compact_votes import accepting_voters as _main_accepting_voters, compact_voters\n\n\n'
       'def block_voters(header, registry, height):  # main reads a block certificate as compact kind 1\n'
       '    return compact_voters(header["certificate"], 1, registry, height)\n\n\n'
       'def accepting_voters(client, height, certificate, header=None):  # main takes no header\n'
       '    return _main_accepting_voters(client, height, certificate)\n')
assert s.count(old) == 1
open(p, "w").write(s.replace(old, new))
PY
py none "$SCR/base" env PYTHONPATH=python "$VPY" -m pytest -v -p no:cacheprovider "$TEST" > "$SCR/t-base.txt" 2>&1
grep -E 'PASSED|FAILED|ERROR|passed|failed' "$SCR/t-base.txt" | grep -v '^FAILED ' | sed 's/ *\[ *[0-9]*%\]$//' | tee "$OUT/targeted-base.txt"
sed -n 's/ PASSED$//p' "$OUT/targeted-head.txt" | sort > "$SCR/head-pass.txt"
sed -n 's/ FAILED$//p' "$OUT/targeted-base.txt" | sort > "$SCR/base-fail.txt"
echo "base-fail/head-pass tests: $(comm -12 "$SCR/head-pass.txt" "$SCR/base-fail.txt" | wc -l)"
grep -qE "^=+ $NEW_TESTS failed in " "$OUT/targeted-base.txt" && cmp -s "$SCR/head-pass.txt" "$SCR/base-fail.txt"
check $? "base readers: the same $NEW_TESTS tests fail (all $NEW_TESTS are base-fail/head-pass)"
git -C "$SCR/base" checkout -q -- . && rm -f "$SCR/base/$TEST"
[ -z "$(git -C "$SCR/base" status --porcelain)" ]; check $? "base clone clean again"

step "4. full python/tests suite at both pins (PYTHONPATH=python, as the python-sdk CI job)"
for d in base head; do
  echo "\$ ($d) python -m pytest -q -rfE python/tests"
  py none "$SCR/$d" sh -c "git config --global --add safe.directory '*'; PYTHONPATH=python $VPY -m pytest -q -p no:cacheprovider -rfE python/tests" > "$SCR/suite-$d.txt" 2>&1
  echo "rc=$?"
  grep -E '^(FAILED|ERROR) ' "$SCR/suite-$d.txt" | sed 's/ - .*//' | sort > "$OUT/suite-$d-failing.txt"
  tail -1 "$SCR/suite-$d.txt" | tee "$SCR/sum-$d.txt"
  sed 's/^/  /' "$OUT/suite-$d-failing.txt"
done
num() { grep -oE "[0-9]+ $1" "$SCR/sum-$2.txt" | grep -oE '^[0-9]+' || echo 0; }
for d in base head; do echo "$d: passed=$(num passed "$d") failed=$(num failed "$d") errors=$(num error "$d") skipped=$(num skipped "$d")"; done
REGRESSIONS=$(comm -13 "$OUT/suite-base-failing.txt" "$OUT/suite-head-failing.txt")
FIXED=$(comm -23 "$OUT/suite-base-failing.txt" "$OUT/suite-head-failing.txt")
echo "regressions (fail at head only): $(grep -c . <<<"$REGRESSIONS")"; [ -n "$REGRESSIONS" ] && printf '  %s\n' "$REGRESSIONS"
echo "fixed (fail at base only): $(grep -c . <<<"$FIXED")"; [ -n "$FIXED" ] && printf '  %s\n' "$FIXED"
grep -qE ' in [0-9.]+s' "$SCR/sum-base.txt" && grep -qE ' in [0-9.]+s' "$SCR/sum-head.txt"; check $? "both full runs completed with a pytest summary"
[ -z "$REGRESSIONS" ]; check $? "0 regressions: every test failing at head also fails at base"
[ "$(num passed head)" -eq $(( $(num passed base) + NEW_TESTS )) ]; check $? "head passes exactly $NEW_TESTS more tests than base"
for d in base head; do
  echo "$d failures with the last exception line of each report:"
  python3 -I - "$SCR/suite-$d.txt" <<'PY' | red
import re, sys
text = open(sys.argv[1], encoding="utf-8", errors="replace").read()
for title, body in re.findall(r"^_+ (\S+) _+\n(.*?)(?=^_+ \S+ _+$|^=+ )", text, re.M | re.S):
    errors = [l[1:].strip() for l in body.splitlines() if re.match(r"E +\S*(Error|Exception)\b", l)]
    print(f"  {title}: {(errors or ['(no E line)'])[-1][:140]}")
PY
done

step "5. adversarial cases (PR reader block_voters vs main reader, own fixture)"
py none "$SCR/head" env PYTHONPATH=python "$VPY" -P -s /b/edge_pr884.py | tee "$OUT/edge-cases.md"
grep -qx "EDGE_RESULT cases=22 as_expected=21 findings=E21" "$OUT/edge-cases.md"
check $? "22 adversarial cases: 21 as expected, 1 finding (E21, reported in the review as F1)"

step "6. mutants: remove each validation rule PR #884 adds, run $TEST"
py none "$SCR/head" env PYTHONPATH=python "$VPY" -P -s /b/mutants_pr884.py "$VPY" | tee "$OUT/mutants.md"
grep -qx "MUTANT_RESULT mutants=15 killed=15 survived=none" "$OUT/mutants.md"; check $? "15/15 mutants killed by the new tests"
[ -z "$(git -C "$SCR/head" status --porcelain)" ]; check $? "head clone clean after the mutants"

step "7. head node build (cargo --locked --release, features new-devnet-accounts)"
# The postfiat-node crate alone is built at opt-level 1: at the default 3 its rustc is cgroup-OOM-killed under the
# 4 GiB cap this 8 GiB host allows (dev build, 2026-12-23). Every dependency keeps the release profile (opt-level 3).
OPT='profile.release.package.postfiat-node.opt-level=1'
echo "\$ cargo build --locked --release --config '$OPT' -p postfiat-node --features new-devnet-accounts --bin postfiat-node --example validator_profile_network"
T0=$(date +%s)
cargo_box cargo build --locked --release --config "$OPT" -p postfiat-node --features new-devnet-accounts \
  --bin postfiat-node --example validator_profile_network > "$SCR/build.txt" 2>&1; rc=$?
grep -E '^(warning: unused|error|\s+Finished)' "$SCR/build.txt" | red | tail -5
echo "build rc=$rc in $(( $(date +%s) - T0 )) s"
BIN=$TGT/release/postfiat-node; FIX=$TGT/release/examples/validator_profile_network
[ $rc -eq 0 ] && [ -x "$BIN" ] && [ -x "$FIX" ]; check $? "postfiat-node and validator_profile_network built at head"
echo "postfiat-node sha256 $(sha256sum "$BIN" | cut -c1-16)"

step "8. disposable six-validator rehearsal (loopback, --network none)"
echo "\$ validator_profile_network <scratch>/fixture"
py none "$SCR/head" "$FIX" "$SCR/fixture" > "$SCR/fixture.txt" 2>&1; rc=$?
tail -2 "$SCR/fixture.txt" | red
[ $rc -eq 0 ] && [ -f "$SCR/fixture/genesis.json" ]; check $? "throwaway fixture generated (keys stay in the scratch dir)"
rehearse() { # <work dir> <stdout file>: the PR's rehearsal of the head tree as it stands, --network none
  mkdir -p "$1"
  py none "$SCR/head" timeout 3600 "$VPY" scripts/devnet-validator-profile-check --binary "$BIN" \
    --work-dir "$1" --fixture-dir "$SCR/fixture" --rehearse > "$2" 2>&1
}
echo "\$ python3 scripts/devnet-validator-profile-check --binary <target>/release/postfiat-node --work-dir <dir> --fixture-dir <scratch>/fixture --rehearse"
echo "# 8a. the script exactly as pinned, twice (informational: finding F2, a race in its height-4 wait loop)"
for n in 1 2; do
  T0=$(date +%s); rehearse "$SCR/unpatched-$n" "$SCR/unpatched-$n.txt"; rc=$?
  red < "$SCR/unpatched-$n.txt" > "$OUT/rehearsal-unpatched-$n.txt"
  echo "unpatched run $n: rc=$rc in $(( $(date +%s) - T0 )) s; heights committed: $(grep -cE '^[0-9]+ [a-z]+ [0-9.]+ [0-9a-f]{96}$' "$OUT/rehearsal-unpatched-$n.txt"); last error: $(grep -E '^RuntimeError' "$OUT/rehearsal-unpatched-$n.txt" | tail -1 | cut -c1-200)"
  grep -nE 'Python SDK read|All six histories' "$OUT/rehearsal-unpatched-$n.txt" | sed 's/^/  /'
done
echo "# 8b. graded run with poll_patch.py (retries a verify-blocks error in that loop until the same 180 s deadline)"
python3 -I "$HERE/poll_patch.py" "$SCR/head" apply
git -C "$SCR/head" diff --stat | sed 's/^/  /'
[ "$(git -C "$SCR/head" diff --name-only)" = scripts/devnet-validator-profile-check ]
check $? "review patch touches only the pre-existing wait loop of scripts/devnet-validator-profile-check"
T0=$(date +%s); rehearse "$SCR/rehearsal" "$SCR/rehearsal.txt"; rc=$?
red < "$SCR/rehearsal.txt" > "$OUT/rehearsal-stdout.txt"
echo "rehearsal rc=$rc in $(( $(date +%s) - T0 )) s, $(wc -l < "$OUT/rehearsal-stdout.txt") lines; selected lines (line numbers of rehearsal-stdout.txt):"
grep -nE 'validators ready|Sixth validator|All six histories|historical registry|Python SDK read|review patch|Traceback|Error' "$OUT/rehearsal-stdout.txt"
[ $rc -eq 0 ]; check $? "rehearsal exit 0"
grep -q "^All six histories matched at all [0-9]* heights$" "$OUT/rehearsal-stdout.txt"; check $? "all six histories matched"
SDK_LINES=$(grep -cE '^Python SDK read [0-9]+ votes at height [0-9]+$' "$OUT/rehearsal-stdout.txt")
[ "$SDK_LINES" -eq 4 ]; check $? "the PR's new rehearsal check passed at all 4 historical heights (1, 4, 7, retirement)"
git -C "$SCR/head" checkout -q -- scripts/devnet-validator-profile-check
[ -z "$(git -C "$SCR/head" status --porcelain)" ]; check $? "head clone clean again after the rehearsal"
RUN=$(find "$SCR/rehearsal" -mindepth 1 -maxdepth 1 -type d -name 'vote-profile-*' | head -1)
[ -d "$RUN/node-5" ]; check $? "rehearsal data dir of validator-5 kept for the reader comparison"

step "9. main vs PR readers at every height of the rehearsal chain (offline rpc on stopped node-5)"
pgrep -u "$(id -u)" -f "$BIN" >/dev/null && echo "WARNING: a rehearsal node is still running"
py none "$SCR/base" env PYTHONPATH="$SCR/base/python" "$VPY" -P -s /b/readers_pr884.py read "$SCR/base" "$BIN" "$RUN/node-5" main > "$OUT/readers-main.jsonl" 2> "$SCR/readers-main.err"
echo "main read rc=$?"; red < "$SCR/readers-main.err" | tail -3
py none "$SCR/head" env PYTHONPATH="$SCR/head/python" "$VPY" -P -s /b/readers_pr884.py read "$SCR/head" "$BIN" "$RUN/node-5" pr > "$OUT/readers-pr.jsonl" 2> "$SCR/readers-pr.err"
echo "PR read rc=$?"; red < "$SCR/readers-pr.err" | tail -3
python3 -I "$HERE/readers_pr884.py" compare "$OUT/readers-main.jsonl" "$OUT/readers-pr.jsonl" | tee "$OUT/readers.md"
[ "${PIPESTATUS[0]}" -eq 0 ]; check $? "PR readers: every height read with >= quorum voters, observer agrees, pq_wallet.snapshot ok"
sed -i "s|$SCR|<scratch>|g" "$OUT"/readers-*.jsonl

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
