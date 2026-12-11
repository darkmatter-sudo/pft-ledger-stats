#!/usr/bin/env bash
# PR #618 review, supplementary run 05: the one lib test that has no result in runs 03/04.
# tests::asset_orchard_sound_circuits_cutover_tests::builders_batch_wrappers_and_real_proof_differential_switch_at_cutover_height
# was SIGKILLed (exit 137) inside its run 03 chunk and its run 04 recheck chunk. This runs it ALONE, at head and on
# the red tree (base + only the PR test file), with the same container limits as run 04 (--network none, 2 CPUs,
# 4 GB, fresh process, tree at /src, cwd /src/crates/node, disk-backed /tmp), samples the container's memory every
# 2 s and records docker's OOMKilled flag, so the review can say whether the missing result is caused by the PR.
# Read-only for the live nodes: they are only inspected (id/started/restarts) before and after.
# Usage: RUN03_WORK=<dir with head/ base/ red/ trees> RUN03_STAMP=<stamp> supp-run.sh <out-dir>
set -uo pipefail
export TZ=UTC
HEAD_SHA=95585e65a7ac66bee97a1cdccc902396844e668a
BASE_SHA=1a5246652895e5fc838dfa73c8b6d4f20e21aa8e
NAME=tests::asset_orchard_sound_circuits_cutover_tests::builders_batch_wrappers_and_real_proof_differential_switch_at_cutover_height
TESTFILE=crates/node/src/tests/asset_orchard_sound_circuits_cutover_tests.rs
LIBEXE=debug/deps/postfiat_node-4b7b6cebdd5d786a
IMG=rust:1.95.0-bookworm
WORK=${RUN03_WORK:?}; STAMP=${RUN03_STAMP:?}
OUT=$(mkdir -p "$1" && cd "$1" && pwd)
SCR=$(mktemp -d "$HOME/.cache/pr618sp.XXXXXX"); chmod 755 "$SCR"
FAILS=0
check() { local what=$1; shift
  if "$@"; then echo "CHECK ok   $what"; else echo "CHECK FAIL $what"; FAILS=$((FAILS + 1)); fi; }
live() { for c in postfiatd postfiatd-sentry; do
    if [ "$c" = postfiatd ]; then docker inspect -f '{{.Name}} id={{.Id}} started={{.State.StartedAt}} restarts={{.RestartCount}} running={{.State.Running}}' "$c"
    else # shellcheck disable=SC2029 # $c expands locally on purpose
      ssh relay "docker inspect -f '{{.Name}} id={{.Id}} started={{.State.StartedAt}} restarts={{.RestartCount}} running={{.State.Running}}' $c"; fi
  done; }

echo "# task_b0bb PR #618 review run 05 (supplementary) start $(date -u +%FT%TZ)"
echo "# script sha256 $(sha256sum "$0" | cut -d' ' -f1) $(basename "$0")"
echo "## 1. live-node guard (before): read-only docker inspect"
live | tee "$SCR/live-before.txt"
echo "## 2. inputs"
for t in head base red; do echo "# $t tree $(git -C "$WORK/$t" rev-parse HEAD), porcelain lines $(git -C "$WORK/$t" status --porcelain | wc -l)"; done
check "head tree at $HEAD_SHA, clean" [ "$(git -C "$WORK/head" rev-parse HEAD) $(git -C "$WORK/head" status --porcelain | wc -l)" = "$HEAD_SHA 0" ]
check "red tree at $BASE_SHA" [ "$(git -C "$WORK/red" rev-parse HEAD)" = "$BASE_SHA" ]
check "the test file is identical at base and head" [ "$(git -C "$WORK/head" rev-parse "$BASE_SHA:$TESTFILE")" = "$(git -C "$WORK/head" rev-parse "$HEAD_SHA:$TESTFILE")" ]
echo "# files changed base..head:"; git -C "$WORK/head" diff --name-only "$BASE_SHA" "$HEAD_SHA" | sed 's/^/#   /'
for v in head base; do
  e="$HOME/.cache/pr618-rec-$STAMP-$v/$LIBEXE"
  echo "# $v lib test exe sha256 $(sha256sum "$e" | cut -d' ' -f1)"
done
echo "## 3. the test alone, 1 thread, fresh process, 4 GB, head then red tree"
for v in head base; do
  tree=$v; [ "$v" = base ] && tree=red
  c="pr618sp-$v"; mkdir -p "$SCR/tmp-$v"; chmod 777 "$SCR/tmp-$v"
  docker rm -f "$c" > /dev/null 2>&1
  echo "\$ [container $c --network none, --cpus 2, --memory 4g --memory-swap 4g, $tree tree at /src, cwd /src/crates/node, disk /tmp] /target/$LIBEXE $NAME --exact --test-threads 1"
  t0=$(date +%s)
  docker run -d --name "$c" --network none --cpus 2 --memory 4g --memory-swap 4g \
    --user "$(id -u):$(id -g)" -e HOME=/tmp -e TMPDIR=/tmp -v "$SCR/tmp-$v:/tmp" \
    -v "$WORK/$tree:/src" -w /src/crates/node -v "$HOME/.cache/pr618-rec-$STAMP-$v:/target:ro" "$IMG" \
    "/target/$LIBEXE" "$NAME" --exact --test-threads 1 > /dev/null
  : > "$SCR/mem-$v.txt"
  while [ "$(docker inspect -f '{{.State.Running}}' "$c")" = true ]; do
    docker stats --no-stream --format '{{.MemUsage}}' "$c" 2>/dev/null | cut -d/ -f1 >> "$SCR/mem-$v.txt"
    [ $(( $(date +%s) - t0 )) -gt 10800 ] && { echo "# timeout 10800 s, stopping"; docker stop -t 10 "$c" > /dev/null; }
    sleep 2
  done
  rc=$(docker inspect -f '{{.State.ExitCode}}' "$c"); oom=$(docker inspect -f '{{.State.OOMKilled}}' "$c")
  docker logs "$c" > "$SCR/t-$v.txt" 2>&1; docker rm "$c" > /dev/null
  grep -E '^test |^test result:|panicked at' "$SCR/t-$v.txt" | tail -n 10
  echo "# $v: exit=$rc OOMKilled=$oom seconds=$(( $(date +%s) - t0 )) memory samples=$(wc -l < "$SCR/mem-$v.txt") peak sampled=$(sort -h "$SCR/mem-$v.txt" | tail -n 1 | tr -d ' ')"
  printf '%s\t%s\t%s\t%s\n' "$v" "$rc" "$oom" "$(grep -c '^test result: ok. 1 passed' "$SCR/t-$v.txt")" >> "$OUT/supp-orchard.tsv"
done
echo "## 4. verdict"
cat "$OUT/supp-orchard.tsv"
hr=$(awk '$1=="head"{print $2" "$3}' "$OUT/supp-orchard.tsv"); br=$(awk '$1=="base"{print $2" "$3}' "$OUT/supp-orchard.tsv")
check "head and base end the same way alone (exit + OOMKilled): head '$hr' base '$br'" [ "$hr" = "$br" ]
echo "## 5. live-node guard (after)"
live | tee "$SCR/live-after.txt"
check "validator and sentry node containers unchanged (id/started/restarts)" diff -q "$SCR/live-before.txt" "$SCR/live-after.txt"
echo "# task_b0bb PR #618 review run 05 (supplementary) end $(date -u +%FT%TZ) fails=$FAILS"
[ "$FAILS" = 0 ]
