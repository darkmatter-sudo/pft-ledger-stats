#!/usr/bin/env bash
# Claim-audit stage of the independent review of postfiatorg/postfiatl1v2 PR #962: checks every implementation claim
# of the PR description, listed in claims.tsv, against the pinned head with `git show PIN:file | grep -n -F` and prints
# the head file:line that carries it. Kinds: grep (fixed string must occur in the file at the head pin), headonly (must occur at
# head and must NOT occur at base: the control half), nodiff (no
# change to the paths between base and head), unsupported (no public artifact exists; reported, not counted as
# a failure). Behaviour behind a claim (no-op/metadata-only pruning, trust boundary, verify counts) is tested by tests.sh, edge/,
# mutants.sh and timing.sh; this stage only proves that the cited code exists where the PR says.
# Usage: claims.sh <postfiatl1v2 clone> [tsv]   (read-only; needs the two pins below as local objects; tsv defaults to
# claims.tsv next to this script; claims-controls.tsv holds deliberately wrong rows that must all FAIL)
# Prints CHECK ok/FAIL and UNSUPPORTED lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8
HEAD_PIN=163138462d652d44fac59dfb20dd2d243d5b3563
BASE_PIN=7ab5b1a8b00f258e249d877b927b1880b7f7113f

[ $# -eq 1 ] || [ $# -eq 2 ] || { echo "usage: $0 <postfiatl1v2 clone> [tsv]" >&2; exit 2; }
for tool in git grep awk sha256sum; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
REPO=$1
TSV=${2:-$(dirname "$0")/claims.tsv}
[ -r "$TSV" ] || { echo "missing $TSV" >&2; exit 2; }
for p in "$HEAD_PIN" "$BASE_PIN"; do
  [ "$(git -C "$REPO" cat-file -t "$p" 2>/dev/null)" = commit ] || { echo "pin $p not in $REPO" >&2; exit 2; }
done

echo "pr962 claim audit - $(date -u +%FT%TZ)"
echo "head $HEAD_PIN base $BASE_PIN"
echo "claims.tsv sha256 $(sha256sum < "$TSV" | cut -c1-64)"
fails=0 ok=0 unsup=0
while IFS=$'\t' read -r id kind file pat claim; do
  case $id in ''|'#'*) continue ;; esac
  case $kind in
    grep)
      hit=$(git -C "$REPO" show "$HEAD_PIN:$file" 2>/dev/null | grep -n -F -m1 -- "$pat")
      if [ -n "$hit" ]; then
        ok=$((ok + 1)); echo "CHECK ok   $id ${file#crates/}:${hit%%:*} | $claim"
      else
        fails=$((fails + 1)); echo "CHECK FAIL $id ${file#crates/}: pattern not found | $claim"
      fi ;;
    headonly)
      hit=$(git -C "$REPO" show "$HEAD_PIN:$file" 2>/dev/null | grep -n -F -m1 -- "$pat")
      bhit=$(git -C "$REPO" show "$BASE_PIN:$file" 2>/dev/null | grep -n -F -m1 -- "$pat")
      if [ -n "$hit" ] && [ -z "$bhit" ]; then
        ok=$((ok + 1)); echo "CHECK ok   $id ${file#crates/}:${hit%%:*} (absent at base) | $claim"
      else
        fails=$((fails + 1)); echo "CHECK FAIL $id ${file#crates/}: head hit '${hit%%:*}' base hit '${bhit%%:*}' | $claim"
      fi ;;
    nodiff)
      read -ra paths <<< "$pat"
      if git -C "$REPO" diff --quiet "$BASE_PIN" "$HEAD_PIN" -- "${paths[@]}"; then
        ok=$((ok + 1)); echo "CHECK ok   $id git diff base..head -- $pat is empty | $claim"
      else
        fails=$((fails + 1)); echo "CHECK FAIL $id git diff base..head -- $pat not empty | $claim"
      fi ;;
    unsupported)
      unsup=$((unsup + 1)); echo "UNSUPPORTED $id | $claim" ;;
    *)
      fails=$((fails + 1)); echo "CHECK FAIL $id unknown kind $kind" ;;
  esac
done < "$TSV"
echo "claims ok=$ok unsupported=$unsup"
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
