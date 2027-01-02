#!/usr/bin/env bash
# Red/green stage of the independent Linux review of postfiatorg/postfiatl1v2 PR #981: runs the head's runtime test
# module (crates/node/src/cobalt_v2_runtime.rs, `#[cfg(test)] mod tests` to the end of the file) against the
# production code of the previous PR head d057d30c, so each test added or changed by the follow-up commit cfa61446
# shows whether it fails without that commit's code.
#   rg-all   prev production code + head test module, verbatim. Expected not to compile: one test,
#            check_memory_counts_60s_from_first_record_and_caps_per_connection_entries, is a unit test of the type
#            RecentChecks and the constant MAX_REMEMBERED_CHECKS_PER_PEER, which only cfa61446 adds (head L318-L320).
#            Every compile error must lie inside that one test function. Recorded.
#   rg-drop  rg-all minus that one test function (its #[test] line to its closing brace). No other line changes, no
#            production line changes. The other 10 check_memory_ tests then run against the prev code.
# Each workspace = git archive of prev with that one file replaced; both are mounted at /src and share build.sh's
# target dir, so the PR files are touched before each build and the log must show postfiat-node recompiled.
# Usage: redgreen.sh <postfiatl1v2 clone> <build.sh scratch dir> <out dir> [test threads, default 3]
# Runs in throwaway rust:1.95.0-bookworm containers (--network none, --memory 4500m, --cpus 3), one at a time.
# Prints CHECK ok/FAIL lines, one "RG <test> prev=<ok|FAILED> head=ok" line per check_memory_ test and ends with
# "RESULT fails=N" (harness problems only: a test that passes at prev is reported, not failed). Exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8
HOME=${HOME:-$(getent passwd "$(id -u)" | cut -d: -f6)}

HEAD=cfa614461cc52e88dc629153dbcf90540b8a726f
PREV=d057d30ce41fc75fc96044f87fd1cf0cf2c01948
F=crates/node/src/cobalt_v2_runtime.rs
PRFILES="crates/consensus_cobalt/src/v2/slots.rs crates/consensus_cobalt/src/v2/sync.rs crates/consensus_cobalt/src/v2/sync_tests.rs crates/network/src/cobalt_v2.rs crates/node/src/cobalt_v2_runtime.rs"
DROPFN=check_memory_counts_60s_from_first_record_and_caps_per_connection_entries
HEADONLY='MAX_REMEMBERED_CHECKS_PER_PEER|RecentChecks'
FILTER=cobalt_v2_runtime::tests::check_memory_
IMG=rust:1.95.0-bookworm
MEM=4500m
CPUS=3
TIMEOUT=3600

if [ $# -lt 3 ] || [ $# -gt 4 ]; then echo "usage: $0 <postfiatl1v2 clone> <build scratch> <out dir> [threads]" >&2; exit 2; fi
for tool in git docker sha256sum awk sed grep tar timeout; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
docker image inspect "$IMG" >/dev/null 2>&1 || { echo "missing local docker image: $IMG" >&2; exit 2; }
REPO=$(cd "$1" && pwd) || exit 2
SCR=$(cd "$2" && pwd) || exit 2
for d in rustup cargo target head; do [ -d "$SCR/$d" ] || { echo "missing $SCR/$d (run build.sh first)" >&2; exit 2; }; done
mkdir -p "$3" && OUT=$(cd "$3" && pwd) || exit 2
[ -z "$(ls -A "$OUT")" ] || { echo "not empty: $OUT" >&2; exit 2; }
THREADS=${4:-3}
case "$THREADS" in '' | *[!0-9]*) echo "test threads must be an integer" >&2; exit 2 ;; esac
for v in rg-all rg-drop; do rm -rf "${SCR:?}/$v"; done

fails=0
check() { # <0|1> <text>
  if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi
}
step() { echo; echo "## $*"; }
red() { sed -E "s#$SCR#<scratch>#g; s#$OUT#<out>#g; s#$REPO#<l1v2>#g; s#(^|[ \"'=(:])$HOME/#\1<home>/#g"; }
box() { # <workspace> <cmd...>
  docker run --rm --network none --memory "$MEM" --memory-swap "$MEM" --cpus "$CPUS" --user "$(id -u):$(id -g)" \
    -e HOME=/tmp -e RUSTUP_HOME=/rustup -e CARGO_HOME=/cargo -e PATH=/usr/local/cargo/bin:/usr/bin:/bin \
    -e CARGO_TARGET_DIR=/target -e CARGO_BUILD_JOBS=1 -e CARGO_INCREMENTAL=0 -e CARGO_TERM_COLOR=never \
    -e CARGO_PROFILE_DEV_DEBUG=0 -e CARGO_PROFILE_TEST_DEBUG=0 -e RUST_BACKTRACE=0 \
    -v "$SCR/rustup:/rustup" -v "$SCR/cargo:/cargo" -v "$SCR/target:/target" -v "$SCR/$1:/src" -w /src "$IMG" \
    nice -n 15 "${@:2}"
}
modstart() { # <sha>: line of the `#[cfg(test)]` that opens `mod tests {` in $F
  git -C "$REPO" show "$1:$F" | awk '/^#\[cfg\(test\)\]$/ {m = NR} /^mod tests \{/ {print m; exit}'
}

echo "pr981 red/green stage - $(date -u +%FT%TZ)"
echo "bundle: redgreen.sh=$(sha256sum "$0" | cut -c1-16)"
echo "prev $PREV (production code), head $HEAD (test module)"

step "1. graft workspaces"
git -C "$REPO" cat-file -e "$HEAD^{commit}" && git -C "$REPO" cat-file -e "$PREV^{commit}"; check $? "both pins present"
[ "$(git -C "$REPO" rev-parse "$HEAD^1")" = "$PREV" ]; check $? "prev == head^1"
PM=$(modstart "$PREV"); HM=$(modstart "$HEAD")
echo "test module starts: prev $F:$PM, head $F:$HM"
[ -n "$PM" ] && [ -n "$HM" ]; check $? "test module found at both pins"
git -C "$REPO" show "$HEAD:$F" | sed -n '318,320p' | sed 's/^/  head L318-320 | /'
n=$(git -C "$REPO" show "$PREV:$F" | grep -cE "$HEADONLY")
[ "$n" -eq 0 ]; check $? "prev defines neither MAX_REMEMBERED_CHECKS_PER_PEER nor RecentChecks ($n hits)"
for v in rg-all rg-drop; do
  mkdir -p "$SCR/$v" && git -C "$REPO" archive "$PREV" | tar -x -C "$SCR/$v"
  mkdir -p "$SCR/$v/.git/refs/heads" && echo "$PREV" > "$SCR/$v/.git/HEAD"
  touch -d "@$(git -C "$REPO" log -1 --format=%ct "$PREV")" "$SCR/$v/.git/HEAD"
  { git -C "$REPO" show "$PREV:$F" | sed -n "1,$((PM - 1))p"
    git -C "$REPO" show "$HEAD:$F" | sed -n "$HM,\$p"; } > "$SCR/$v/$F"
done
# drop: the #[test] line before `fn $DROPFN()` to the first 4-space-indented closing brace after it
DS=$(awk -v re="^    fn ${DROPFN}[(][)]" '$0 ~ re {print NR - 1; exit}' "$SCR/rg-all/$F")
DE=$(awk -v s="${DS:-0}" 'NR > s + 1 && /^    }$/ {print NR; exit}' "$SCR/rg-all/$F")
echo "rg-all $F: $DROPFN = lines ${DS:-?}-${DE:-?}"
[ -n "$DS" ] && [ -n "$DE" ] && sed -n "${DS}p" "$SCR/rg-all/$F" | grep -qx '    #\[test\]'
check $? "$DROPFN found, preceded by #[test]"
out=$(awk -v s="${DS:-0}" -v e="${DE:-0}" -v re="$HEADONLY" 'NR >= '"$PM"' && $0 ~ re && (NR < s || NR > e) {print NR": "$0}' "$SCR/rg-all/$F")
[ -z "$out" ]; check $? "every head-only name in the grafted test module lies inside $DROPFN (${out:-0 outside})"
sed -i "${DS},${DE}d" "$SCR/rg-drop/$F"
echo "\$ diff rg-all rg-drop ($F)"
nd=$(diff "$SCR/rg-all/$F" "$SCR/rg-drop/$F" | grep -c '^<'); na=$(diff "$SCR/rg-all/$F" "$SCR/rg-drop/$F" | grep -c '^>')
echo "  $nd removed, $na added"
[ "$nd" -eq $((DE - DS + 1)) ] && [ "$na" -eq 0 ]; check $? "rg-drop = rg-all minus lines $DS-$DE only"
# production part of the graft == prev; test part == head
cmp -s <(sed -n "1,$((PM - 1))p" "$SCR/rg-all/$F") <(git -C "$REPO" show "$PREV:$F" | sed -n "1,$((PM - 1))p")
check $? "rg-all lines 1-$((PM - 1)) == prev production code"
cmp -s <(sed -n "$PM,\$p" "$SCR/rg-all/$F") <(git -C "$REPO" show "$HEAD:$F" | sed -n "$HM,\$p")
check $? "rg-all lines $PM-end == head test module"
ch=$(cd "$SCR/rg-all" && git -C "$REPO" diff --name-only "$PREV" "$HEAD" | while read -r f; do
  [ "$f" = "$F" ] || cmp -s "$f" <(git -C "$REPO" show "$PREV:$f") || echo "$f"; done)
[ -z "$ch" ]; check $? "every other file in the graft is the prev version (${ch:-ok})"
echo "prev..head files besides $F (kept at prev in the graft): $(git -C "$REPO" diff --name-only "$PREV" "$HEAD" | grep -vxF "$F" | tr '\n' ' ')"

build() { # <variant>: cargo test -p postfiat-node --lib --no-run; prints rc
  local v=$1 f
  for f in $PRFILES; do [ -f "$SCR/$v/$f" ] && touch "$SCR/$v/$f"; done
  box "$v" bash -c "cargo test -p postfiat-node --lib --locked --offline --no-run \
    --message-format=json-render-diagnostics > /tmp/b.json 2> /tmp/b.err; rc=\$?; cat /tmp/b.err; \
    grep -o '\"executable\":\"[^\"]*/deps/postfiat_node-[0-9a-f]*\"' /tmp/b.json | tail -1; exit \$rc" \
    > "$OUT/build-$v.raw" 2>&1
  echo $?
}

step "2. rg-all: prev code + head test module, verbatim"
t0=$(date +%s); rc=$(build rg-all)
red < "$OUT/build-rg-all.raw" > "$OUT/build-rg-all.txt" && rm -f "$OUT/build-rg-all.raw"
echo "build rg-all: rc=$rc wall=$(( $(date +%s) - t0 ))s"
grep -E '^error(\[|:)' "$OUT/build-rg-all.txt" | sort | uniq -c | sed 's/^/  /'
grep -A3 -E '^error\[' "$OUT/build-rg-all.txt" | grep -E '^ +--> ' | sed 's/^/  /'
[ "$rc" -ne 0 ]; check $? "rg-all does not compile (recorded as red/green non-compilation)"
ne=$(grep -cE '^error\[' "$OUT/build-rg-all.txt")
locs=$(grep -A3 -E '^error\[' "$OUT/build-rg-all.txt" | sed -nE "s#^ +--> $F:([0-9]+):[0-9]+\$#\\1#p")
nin=$(for l in $locs; do [ "$l" -ge "$DS" ] && [ "$l" -le "$DE" ] && echo "$l"; done | grep -c .)
[ "$ne" -ge 1 ] && [ "$(echo "$locs" | grep -c .)" -eq "$ne" ] && [ "$nin" -eq "$ne" ]
check $? "every compile error lies inside $DROPFN, lines $DS-$DE ($nin of $ne)"
grep -qE '^ *Compiling postfiat-node ' "$OUT/build-rg-all.txt"; check $? "rg-all build compiled postfiat-node"

step "3. rg-drop: prev code + head test module minus $DROPFN"
t0=$(date +%s); rc=$(build rg-drop)
red < "$OUT/build-rg-drop.raw" > "$OUT/build-rg-drop.txt" && rm -f "$OUT/build-rg-drop.raw"
echo "build rg-drop: rc=$rc wall=$(( $(date +%s) - t0 ))s"
grep -E '^error(\[|:)' "$OUT/build-rg-drop.txt" | head -5 | sed 's/^/  /'
check "$rc" "rg-drop builds"
grep -qE '^ *Compiling postfiat-node ' "$OUT/build-rg-drop.txt"; check $? "rg-drop build compiled postfiat-node"
exe=$(grep -o '"executable":"[^"]*"' "$OUT/build-rg-drop.txt" | tail -1 | sed 's/.*:"//; s/"$//')
mkdir -p "$OUT/bin"
if [ -n "$exe" ] && [ -f "$SCR$exe" ]; then
  cp "$SCR$exe" "$OUT/bin/rg-drop-node-lib"; check $? "rg-drop test binary copied"
else
  check 1 "rg-drop test executable found ($exe)"
fi

step "4. check_memory_ tests: prev code (rg-drop binary)"
log=$OUT/run-rg-drop.txt
if [ -x "$OUT/bin/rg-drop-node-lib" ]; then
  docker run --rm --network none --user "$(id -u):$(id -g)" -v "$OUT/bin:/b:ro" "$IMG" /b/rg-drop-node-lib --list "$FILTER" \
    2>/dev/null | sed -n 's/: test$//p' | sort > "$OUT/rg.list"
  echo "rg-drop lists $(wc -l < "$OUT/rg.list") tests under '$FILTER'"
  [ "$(wc -l < "$OUT/rg.list")" -eq 10 ]; check $? "rg-drop lists the other 10 head check_memory_ tests"
  t0=$(date +%s)
  {
    echo "# rg-drop '$FILTER' start $(date -u +%FT%TZ) load $(cut -d' ' -f1-3 /proc/loadavg)"
    echo "# \$ rg-drop-node-lib '$FILTER' --test-threads $THREADS"
    timeout --kill-after 30 "$((TIMEOUT + 60))" docker run --rm --network none --memory "$MEM" --memory-swap "$MEM" \
      --cpus "$CPUS" --user "$(id -u):$(id -g)" -e HOME=/tmp -e RUST_BACKTRACE=0 -v "$OUT/bin:/b:ro" \
      -v "$SCR/rg-drop:/src:ro" -w /src "$IMG" timeout "$TIMEOUT" /b/rg-drop-node-lib "$FILTER" --test-threads "$THREADS" 2>&1
    echo "# exit $?"
  } > "$OUT/.raw" 2>&1
  red < "$OUT/.raw" > "$log" && rm -f "$OUT/.raw"
  echo "# wall $(( $(date +%s) - t0 ))s" >> "$log"
  summary=$(grep '^test result:' "$log" | tail -1)
  echo "rg-drop run: ${summary:-NO RESULT LINE} (run-rg-drop.txt)"
  [ -n "$summary" ]; check $? "rg-drop run produced a 'test result:' line"
  sed -nE 's/^test ([^ ]+) \.\.\. (ok|FAILED|ignored)$/\1\t\2/p' "$log" | sort -u > "$OUT/rg.status"
  miss=$(cut -f1 "$OUT/rg.status" | comm -23 "$OUT/rg.list" - | wc -l)
  [ "$miss" -eq 0 ]; check $? "every listed test has a result line ($miss missing)"
  echo
  # panic location of each failure (the assertion that catches the missing cfa61446 code)
  while IFS=$'\t' read -r t s; do
    loc=
    if [ "$s" = FAILED ]; then
      loc=$(awk -v t="---- $t stdout ----" '$0 == t {f = 1; next} f && /^---- / {exit} f && /panicked at/ {print; exit}' "$log" \
        | sed -E 's/.*panicked at ([^ ]+):$/\1/; s/.*panicked at ([^ ]+)/\1/')
    fi
    added="new in cfa61446"; git -C "$REPO" show "$PREV:$F" | grep -qE "fn ${t##*::}\(\)" && added="present at prev"
    echo "RG ${t##*::} prev=$s head=ok ($added${loc:+, prev fails at $loc})"
  done < "$OUT/rg.status"
  nred=$(awk -F'\t' '$2 == "FAILED"' "$OUT/rg.status" | wc -l)
  echo "red at prev: $nred of $(wc -l < "$OUT/rg.status")"
else
  check 1 "rg-drop binary present for the run"
fi

echo
echo "$(date -u +%FT%TZ) RESULT fails=$fails"
[ "$fails" -eq 0 ]
