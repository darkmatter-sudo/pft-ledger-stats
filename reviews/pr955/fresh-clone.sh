#!/usr/bin/env bash
# Fresh anonymous check of the published PR #955 review: clone darkmatter-sudo/pft-ledger-stats at a pinned commit
# with no credentials, verify reviews/pr955/SHA256SUMS, recount the suite counts and stage results from the committed
# logs, clone postfiatorg/postfiatl1v2 anonymously and confirm the pins, the 3-file diff, the rebase (same patch-id),
# the squash merge, every mutated head line and the claim audit (claims.sh re-run against the anonymous clone);
# re-run vectors.py (stdlib, seconds); then confirm every published file of this folder returns HTTP 200 as a raw URL
# pinned to the commit and is byte-identical to the clone, and (if given) that the PR review returns HTTP 200 and is a
# COMMENTED review on the reviewed head.
# No rebuild: build + suites + mutants take ~2 h at -j1; the recorded logs in logs/ are the build and test evidence,
# and section B proves the pins and lines they cite are what a reader gets today.
# Clones live under ~/.cache (/tmp is noexec here) and are removed afterwards.
# Usage: fresh-clone.sh <pft-ledger-stats-commit-sha> [<review id>]   (stdout; tee it)
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8
PIN=${1:?usage: fresh-clone.sh <commit-sha> [<review id>]}
REV=${2:-}
REPO=https://github.com/darkmatter-sudo/pft-ledger-stats.git
L1=https://github.com/postfiatorg/postfiatl1v2.git
RAW=https://raw.githubusercontent.com/darkmatter-sudo/pft-ledger-stats
DIR=reviews/pr955
HEAD=74d2ef0ad8854d3b5b589220584cdf6eba72ba2e
BASE=acb8932a90c9736eb0ddf322a4538c7ee5c22747
NEWHEAD=c5dbe837cccdf4b5ae87a7827b6c6c60f60d035f
NEWBASE=82ada8a942f0ca9a6a230052c75fe62bd2c613da
MERGE=2416a3617e06a42c87e70db1bc8042105ae790d5
CV=crates/network/src/cobalt_v2.rs
for tool in git curl sha256sum awk sed grep diff python3 cmp; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
FAILS=0
check() { local what=$1; shift
  if "$@"; then echo "CHECK ok   $what"; else echo "CHECK FAIL $what"; FAILS=$((FAILS + 1)); fi; }
anon_git() { GIT_TERMINAL_PROMPT=0 git -c credential.helper= "$@"; }
mkdir -p "$HOME/.cache"
WORK=$(mktemp -d "$HOME/.cache/pr955fresh.XXXXXX"); chmod 755 "$WORK"
trap 'chmod -R u+w "$WORK" 2>/dev/null; rm -rf "$WORK"' EXIT

echo "pr955 fresh clone - $(date -u +%FT%TZ) - $REPO @ $PIN"
echo "## A. anonymous clone of the review repo, checksums, recorded results"
echo "\$ git clone -q $REPO <tmp>/pls && git -C <tmp>/pls checkout -q $PIN"
if ! { anon_git clone -q "$REPO" "$WORK/pls" && git -C "$WORK/pls" checkout -q "$PIN"; }; then echo "clone failed"; exit 1; fi
check "HEAD = $PIN" [ "$(git -C "$WORK/pls" rev-parse HEAD)" = "$PIN" ]
D=$WORK/pls/$DIR
echo "\$ (cd $DIR && sha256sum -c SHA256SUMS)"
(cd "$D" && sha256sum -c SHA256SUMS); rc=$?
check "sha256sum -c SHA256SUMS exit 0" [ $rc = 0 ]
check "SHA256SUMS lists every other file of the folder" \
  diff <(cd "$D" && git ls-files | grep -vx SHA256SUMS | sort) \
       <(awk '{print $2}' "$D/SHA256SUMS" | sed 's/^\*//' | sort)
for log in 11-build-rec 12-tests-rec 13-mutants-rec 14-build-newhead 15-tests-newhead 16-claims-rec 17-pins-update; do
  check "logs/$log.log ends RESULT fails=0" [ "$(grep -c '^RESULT fails=0$' "$D/logs/$log.log")" = 1 ]
done
for log in 12-tests-rec 15-tests-newhead; do
  echo "\$ suite counts from logs/$log.log 'test result:' lines"
  while read -r name want; do
    got=$(grep -E "^  $name: rc=0 .*test result: ok\. [0-9]+ passed; 0 failed" "$D/logs/$log.log" \
          | sed -E 's/.*ok\. ([0-9]+) passed.*/\1/')
    echo "  $name passed=$got"
    check "$log $name passed = $want" [ "$got" = "$want" ]
  done <<'TAB'
head-network-lib 51
base-network-lib 49
head-node-lib 49
base-node-lib 48
head-blocks 17
base-blocks 17
head-sixproc 1
base-sixproc 1
TAB
  check "$log: the PR's 3 new tests are new at head (absent at base)" \
    [ "$(grep -c '^CHECK ok   new at head (absent at base): ' "$D/logs/$log.log")" = 3 ]
done
echo "\$ vector, edge and mutant outcomes from logs/13-mutants-rec.log"
grep -E '^CHECK ok   (Rust vector harness|vectors.py --compare)' "$D/logs/13-mutants-rec.log"
check "6 review-only edge tests PASS at head" [ "$(grep -cE '^  edge review_edge_e[1-6]_.*: PASS$' "$D/logs/13-mutants-rec.log")" = 6 ]
grep -E '^  (M[1-8]: killed by|SURVIVES-)' "$D/logs/13-mutants-rec.log"
check "8 mutants applied" [ "$(grep -cE '^CHECK ok   M[1-8] applied to ' "$D/logs/13-mutants-rec.log")" = 8 ]
check "8 mutants reverted byte-identical" \
  [ "$(grep -cE '^CHECK ok   M[1-8]: crates/network/src/cobalt_v2.rs byte-identical' "$D/logs/13-mutants-rec.log")" = 8 ]
check "exactly one mutant survives every test (M6)" \
  [ "$(grep -c '^  SURVIVES-ALL ' "$D/logs/13-mutants-rec.log")" = 1 ] && grep -q '^  SURVIVES-ALL M6 ' "$D/logs/13-mutants-rec.log"
check "M3 survives the PR suite and is killed by a review-only edge test" \
  grep -qx '  M3: killed by 0 PR test(s) and 1 review-only edge test(s)' "$D/logs/13-mutants-rec.log"

echo "## B. anonymous postfiatl1v2 clone: pins, diff, rebase, squash merge, mutated head lines, claim audit"
echo "\$ git clone -q --filter=blob:none $L1 <tmp>/l1 && git fetch -q origin pull/955/head:pr955"
anon_git clone -q --filter=blob:none "$L1" "$WORK/l1" || { echo "postfiatl1v2 clone failed"; exit 1; }
p() { git -C "$WORK/l1" "$@"; }
anon_git -C "$WORK/l1" fetch -q origin pull/955/head:pr955 || { echo "PR fetch failed"; exit 1; }
for s in $HEAD $BASE $NEWHEAD $NEWBASE $MERGE; do check "commit $s present" p cat-file -e "$s^{commit}"; done
check "merge-base(card head, card base) = card base" [ "$(p merge-base $HEAD $BASE)" = $BASE ]
check "card head parent = card base" [ "$(p rev-parse $HEAD^)" = $BASE ]
check "pull/955/head = rebased head $NEWHEAD" [ "$(p rev-parse pr955)" = $NEWHEAD ]
check "rebased head parent = $NEWBASE" [ "$(p rev-parse $NEWHEAD^)" = $NEWBASE ]
pid() { p show "$1" | git patch-id --stable | awk '{print $1}'; }
check "card head and rebased head carry the same patch-id" [ "$(pid $HEAD)" = "$(pid $NEWHEAD)" ]
check "squash merge is on origin/main" p merge-base --is-ancestor $MERGE origin/main
check "squash merge tree = rebased head tree" p diff --quiet $NEWHEAD $MERGE
echo "\$ git diff --shortstat $BASE $HEAD"
p diff --shortstat $BASE $HEAD
check "base..head = 3 files, +521 -5" [ "$(p diff --shortstat $BASE $HEAD)" = \
  " 3 files changed, 521 insertions(+), 5 deletions(-)" ]
files=$(p diff --name-only $BASE $HEAD)
# shellcheck disable=SC2086  # word-split the 3 paths on purpose
check "the PR files are identical at the card head and at the squash merge" p diff --quiet $HEAD $MERGE -- $files
p show "$HEAD:$CV" > "$WORK/cv.rs"
# line|text that the head line must contain (README mutant table)
while IFS='|' read -r line want; do
  got=$(sed -n "${line}p" "$WORK/cv.rs")
  echo "  $CV:$line $got" | sed 's/  */ /g'
  check "head $CV:$line contains '$want'" grep -qF -- "$want" <<<"$got"
done <<'TAB'
146|scaled.min(u64::MAX - 1)
151|if self.decay_per_sec > 0 {
163|if *weight > base_threshold {
206|self.decay_to(now_ms);
576|let active_coin_keys = active_coin_keys.max(1);
586|peer.member_answers.update_config(scaled, ms);
589|tracker.update_config(scaled, ms);
870|charges.update_config(self.config.charges, ms);
TAB
echo "\$ bash $DIR/claims.sh <tmp>/l1"
bash "$D/claims.sh" "$WORK/l1" > "$WORK/claims.out"; rc=$?
grep -E '^(CHECK FAIL|UNSUPPORTED|claims|RESULT)' "$WORK/claims.out"
check "claims.sh against the anonymous clone exits 0 (30 ok, 1 unsupported)" \
  [ $rc = 0 ] && [ "$(grep -c '^CHECK ok' "$WORK/claims.out")" = 30 ]
check "claim lines match the recorded logs/16-claims-rec.log" \
  diff <(grep '^CHECK ok' "$WORK/claims.out") <(grep '^CHECK ok' "$D/logs/16-claims-rec.log")

echo "## C. vectors.py re-run from the clone (stdlib only)"
echo "\$ python3 -I $DIR/vectors.py"
(cd "$D" && python3 -I vectors.py) > "$WORK/vectors.out"; rc=$?
grep -E '^(CHECK|RESULT)' "$WORK/vectors.out"
echo "  VEC lines: $(grep -c '^VEC ' "$WORK/vectors.out")"
check "vectors.py exits 0 with 0 FAIL" [ $rc = 0 ] && ! grep -q '^CHECK FAIL' "$WORK/vectors.out"
check "vectors.py prints 54 VEC lines (the Rust harness count in logs/13-mutants-rec.log)" \
  [ "$(grep -c '^VEC ' "$WORK/vectors.out")" = 54 ]

echo "## D. raw URLs pinned to $PIN (unauthenticated)"
while read -r f; do
  code=$(curl -s -o "$WORK/raw.bin" -w '%{http_code}' "$RAW/$PIN/$DIR/$f")
  same=no; cmp -s "$WORK/raw.bin" "$D/$f" && same=identical
  echo "$code $same $RAW/$PIN/$DIR/$f"
  if [ "$code" != 200 ] || [ $same != identical ]; then echo "CHECK FAIL raw $f -> $code $same"; FAILS=$((FAILS + 1)); fi
done < <(git -C "$D" ls-files)
echo "# raw URLs checked: $(git -C "$D" ls-files | wc -l)"

if [ -n "$REV" ]; then
  echo "## E. PR #955 review $REV (unauthenticated)"
  for u in "https://github.com/postfiatorg/postfiatl1v2/pull/955#pullrequestreview-$REV" \
           "https://api.github.com/repos/postfiatorg/postfiatl1v2/pulls/955/reviews/$REV"; do
    code=$(curl -s -o /dev/null -w '%{http_code}' "$u"); echo "$code $u"
    [ "$code" = 200 ] || { echo "CHECK FAIL review URL -> $code"; FAILS=$((FAILS + 1)); }
  done
  curl -s -o "$WORK/review.json" "https://api.github.com/repos/postfiatorg/postfiatl1v2/pulls/955/reviews/$REV"
  python3 -I -c '
import json, sys
r = json.load(open(sys.argv[1], encoding="utf-8"))
print("review state=%s user=%s commit_id=%s submitted_at=%s" % (r["state"], r["user"]["login"], r["commit_id"], r["submitted_at"]))
for n, line in enumerate(r["body"].splitlines(), 1):
    print("review body L%d: %s" % (n, line))' "$WORK/review.json"
  check "PR #955 review is COMMENTED by darkmatter-sudo" python3 -I -c '
import json, sys
r = json.load(open(sys.argv[1], encoding="utf-8"))
sys.exit(r["state"] != "COMMENTED" or r["user"]["login"] != "darkmatter-sudo")' "$WORK/review.json"
  check "review body discloses the AI coding agent" grep -q 'AI coding agent operated by darkmatter-sudo' "$WORK/review.json"
fi

echo
echo "FRESH CLONE $PIN fails=$FAILS"
[ "$FAILS" = 0 ]
