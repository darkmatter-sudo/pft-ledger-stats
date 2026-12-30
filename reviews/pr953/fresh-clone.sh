#!/usr/bin/env bash
# Fresh anonymous check of the published PR #953 review: clone darkmatter-sudo/pft-ledger-stats at a pinned commit
# with no credentials, verify reviews/pr953/SHA256SUMS, recount the suite counts and stage results from the committed
# logs, clone postfiatorg/postfiatl1v2 anonymously and confirm the pins, the 16-file diff, the squash merge, every
# mutated head line and the claim audit (claims.sh re-run against the anonymous clone); re-run vectors.py (stdlib,
# seconds); then confirm every published file of this folder returns HTTP 200 as a raw URL pinned to the commit and
# is byte-identical to the clone, and (if given) that the PR review returns HTTP 200 and is a COMMENTED review on
# the reviewed head.
# No rebuild: build + suites + mutants take ~3 h at -j1; the recorded logs in logs/ are the build and test evidence,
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
DIR=reviews/pr953
HEAD=dd1c56d3c533b58a1e552f6aa68966290d2b8519
BASE=ab7ced27019d93d94cd0468161eee9ad4e2949d5
MAIN=0940a2a247c0974f5f42f239fa3ad9ecd13217b2
SPEC=e2be644b5f54728d54534e80ba51e5f27c6d9257
NEWER=23b5a005bd6f22a1ae3ca25dd6fddac0d6fc37a7
FINAL=156a21108bc45d45e1ffb4f027ca27a2b6351cdf
MERGE=acb8932a90c9736eb0ddf322a4538c7ee5c22747
HO=crates/consensus_cobalt/src/v2/handover.rs
SS=crates/consensus_cobalt/src/v2/start_state.rs
for tool in git curl sha256sum awk sed grep diff python3 cmp; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
FAILS=0
check() { local what=$1; shift
  if "$@"; then echo "CHECK ok   $what"; else echo "CHECK FAIL $what"; FAILS=$((FAILS + 1)); fi; }
anon_git() { GIT_TERMINAL_PROMPT=0 git -c credential.helper= "$@"; }
WORK=$(mktemp -d "$HOME/.cache/pr953fresh.XXXXXX"); chmod 755 "$WORK"
trap 'chmod -R u+w "$WORK" 2>/dev/null; rm -rf "$WORK"' EXIT

echo "pr953 fresh clone - $(date -u +%FT%TZ) - $REPO @ $PIN"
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
for log in 11-build 12-tests 14-mutants 15-newhead 17-claims; do
  check "logs/$log.log ends RESULT fails=0" [ "$(grep -c '^RESULT fails=0$' "$D/logs/$log.log")" = 1 ]
done
check "logs/13-vectors.log ends RESULT vectors fails=0" grep -qx 'RESULT vectors fails=0' "$D/logs/13-vectors.log"
echo "\$ suite counts from logs/12-tests.log 'test result:' lines (PR claims 264/49/48/17 at head)"
while read -r name want; do
  got=$(grep -E "^  $name: rc=0 .*test result: ok\. [0-9]+ passed; 0 failed" "$D/logs/12-tests.log" \
        | sed -E 's/.*ok\. ([0-9]+) passed.*/\1/')
  echo "  $name passed=$got"
  check "$name passed = $want" [ "$got" = "$want" ]
done <<'EOF'
head-cobalt-lib 264
base-cobalt-lib 256
head-network-lib 49
base-network-lib 49
head-node-lib 48
base-node-lib 48
head-blocks 17
base-blocks 17
EOF
echo "\$ mutant outcomes from logs/14-mutants.log"
grep -E '^  (M[1-5]: killed by|SURVIVES-)' "$D/logs/14-mutants.log"
check "exactly one mutant survives every test (M5)" [ "$(grep -c '^  SURVIVES-ALL ' "$D/logs/14-mutants.log")" = 1 ]
check "M1-M4 each killed by a review-only edge test" \
  [ "$(grep -cE '^  M[1-4]: killed by 0 PR test\(s\) and 1 review-only edge test\(s\)$' "$D/logs/14-mutants.log")" = 4 ]

echo "## B. anonymous postfiatl1v2 clone: pins, diff, squash merge, mutated head lines, claim audit"
echo "\$ git clone -q --filter=blob:none $L1 <tmp>/l1 && git fetch -q origin pull/953/head:pr953 pull/951/head:pr951"
anon_git clone -q --filter=blob:none "$L1" "$WORK/l1" || { echo "postfiatl1v2 clone failed"; exit 1; }
p() { git -C "$WORK/l1" "$@"; }
anon_git -C "$WORK/l1" fetch -q origin pull/953/head:pr953 pull/951/head:pr951 || { echo "PR fetch failed"; exit 1; }
for s in $HEAD $BASE $MAIN $SPEC $NEWER $FINAL $MERGE; do check "commit $s present" p cat-file -e "$s^{commit}"; done
check "merge-base(head, main at start) = base" [ "$(p merge-base $HEAD $MAIN)" = $BASE ]
check "reviewed head is an ancestor of the final PR head" p merge-base --is-ancestor $HEAD $FINAL
check "pull/953/head = final head $FINAL" [ "$(p rev-parse pr953)" = $FINAL ]
check "spec pin $SPEC is on pull/951/head" p merge-base --is-ancestor $SPEC pr951
check "squash merge is on origin/main" p merge-base --is-ancestor $MERGE origin/main
echo "\$ git diff --shortstat $BASE $HEAD"
p diff --shortstat $BASE $HEAD
check "base..head = 16 files, +5125 -121" [ "$(p diff --shortstat $BASE $HEAD)" = \
  " 16 files changed, 5125 insertions(+), 121 deletions(-)" ]
files=$(p diff --name-only $BASE $HEAD)
# shellcheck disable=SC2086  # word-split the 16 paths on purpose
check "the PR files are identical at the final head and at the squash merge" p diff --quiet $FINAL $MERGE -- $files
p show "$HEAD:$HO" > "$WORK/ho.rs"; p show "$HEAD:$SS" > "$WORK/ss.rs"
# file|line|text that the head line must contain (README mutant table and M5 note)
while IFS='|' read -r file line want; do
  case $file in ho) src=$WORK/ho.rs path=$HO ;; ss) src=$WORK/ss.rs path=$SS ;; esac
  got=$(sed -n "${line}p" "$src")
  echo "  $path:$line $got" | sed 's/  */ /g'
  check "head $path:$line contains '$want'" grep -qF -- "$want" <<<"$got"
done <<'EOF'
ho|196|(2 * self.members.len()) / 3 + 1
ho|648|if !seen.insert(vote.validator_id) {
ss|510|if prev_pos.is_some_and(|p| sig.position <= p) {
ss|597|if !is_last || q[3] != b'=' || (b & 0x0f) != 0 {
ss|1443|if state.to_sbk1_rows() != *rows {
ss|1631|matches!(b, b'0'..=b'9' | b'a'..=b'f')
ss|1659|if canon.as_bytes() != raw {
EOF
echo "\$ bash $DIR/claims.sh <tmp>/l1"
bash "$D/claims.sh" "$WORK/l1" > "$WORK/claims.out"; rc=$?
grep -E '^(CHECK FAIL|UNSUPPORTED|RESULT)' "$WORK/claims.out"
echo "  claims ok: $(grep -c '^CHECK ok' "$WORK/claims.out")"
check "claims.sh against the anonymous clone exits 0 (55 ok, 1 unsupported)" \
  [ $rc = 0 ] && [ "$(grep -c '^CHECK ok' "$WORK/claims.out")" = 55 ]
check "claim lines match the recorded logs/17-claims.log" \
  diff <(grep '^CHECK ok' "$WORK/claims.out") <(grep '^CHECK ok' "$D/logs/17-claims.log")

echo "## C. vectors.py re-run from the clone (stdlib only)"
echo "\$ python3 -I $DIR/vectors.py"
(cd "$D" && python3 -I vectors.py) > "$WORK/vectors.out"; rc=$?
tail -n 3 "$WORK/vectors.out"
check "vectors.py exits 0 with 0 FAIL" [ $rc = 0 ] && ! grep -q '^CHECK FAIL' "$WORK/vectors.out"
check "vector CHECK lines match the recorded logs/13-vectors.log" \
  diff <(grep '^CHECK' "$WORK/vectors.out") <(grep '^CHECK' "$D/logs/13-vectors.log")

echo "## D. raw URLs pinned to $PIN (unauthenticated)"
while read -r f; do
  code=$(curl -s -o "$WORK/raw.bin" -w '%{http_code}' "$RAW/$PIN/$DIR/$f")
  same=no; cmp -s "$WORK/raw.bin" "$D/$f" && same=identical
  echo "$code $same $RAW/$PIN/$DIR/$f"
  if [ "$code" != 200 ] || [ $same != identical ]; then echo "CHECK FAIL raw $f -> $code $same"; FAILS=$((FAILS + 1)); fi
done < <(git -C "$D" ls-files)
echo "# raw URLs checked: $(git -C "$D" ls-files | wc -l)"

if [ -n "$REV" ]; then
  echo "## E. PR #953 review $REV (unauthenticated)"
  for u in "https://github.com/postfiatorg/postfiatl1v2/pull/953#pullrequestreview-$REV" \
           "https://api.github.com/repos/postfiatorg/postfiatl1v2/pulls/953/reviews/$REV"; do
    code=$(curl -s -o /dev/null -w '%{http_code}' "$u"); echo "$code $u"
    [ "$code" = 200 ] || { echo "CHECK FAIL review URL -> $code"; FAILS=$((FAILS + 1)); }
  done
  curl -s -o "$WORK/review.json" "https://api.github.com/repos/postfiatorg/postfiatl1v2/pulls/953/reviews/$REV"
  python3 -I -c '
import json, sys
r = json.load(open(sys.argv[1], encoding="utf-8"))
print("review state=%s user=%s commit_id=%s submitted_at=%s" % (r["state"], r["user"]["login"], r["commit_id"], r["submitted_at"]))
for n, line in enumerate(r["body"].splitlines(), 1):
    print("review body L%d: %s" % (n, line))' "$WORK/review.json"
  check "PR #953 review is COMMENTED by darkmatter-sudo" python3 -I -c '
import json, sys
r = json.load(open(sys.argv[1], encoding="utf-8"))
sys.exit(r["state"] != "COMMENTED" or r["user"]["login"] != "darkmatter-sudo")' "$WORK/review.json"
  check "review body discloses the AI coding agent" grep -q 'AI coding agent operated by darkmatter-sudo' "$WORK/review.json"
fi

echo
echo "FRESH CLONE $PIN fails=$FAILS"
[ "$FAILS" = 0 ]
