#!/usr/bin/env bash
# Trust-boundary call-site map of the independent Linux review of postfiatorg/postfiatl1v2 PR #962: lists, at the base
# and head pins, every TrustStored / AlreadyVerified use, every rebuild_from_snapshot / recover / restore_sync caller,
# every signature check on the live intake paths, and every place that adds a frame, key or signed view to the live
# engine. Then it checks the structural facts the review relies on:
#   - the public cold-recovery entry points (from_stored_state, from_stored_state_at) pass TrustStored::VerifyAll;
#   - AlreadyVerified appears in exactly two call expressions: rebuild_from_snapshot and the 2nd+ pass of the
#     budget-eviction loop in from_stored_state_with_trust;
#   - rebuild_from_snapshot has exactly three callers (stage, install_view, prune_finalized_outcome), all private;
#   - verify_frame skips only parsed.verify (chain, time and key-existence checks stay), restore_sync skips only the
#     key-id and SignedTrustView signature checks;
#   - live intake verifies before storing: Key(pk) derives the id from pk, View(signed) needs the owner's key.
# Static source reading only: git grep / git show at the pins, no build, no network beyond what pins.sh fetched.
# Usage: callsites.sh <postfiatl1v2 clone>
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8

HEAD=163138462d652d44fac59dfb20dd2d243d5b3563
BASE=7ab5b1a8b00f258e249d877b927b1880b7f7113f
V2=crates/consensus_cobalt/src/v2

[ $# -eq 1 ] || { echo "usage: $0 <postfiatl1v2 clone>" >&2; exit 2; }
for tool in git awk grep sed; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
cd "$1" || exit 2
{ git cat-file -e "$HEAD^{commit}" && git cat-file -e "$BASE^{commit}"; } || { echo "pins missing: run pins.sh" >&2; exit 2; }

fails=0
check() { # <0|1> <text>
  if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi
}
step() { echo; echo "## $*"; }
# grep_at <sha> <ERE> [paths...]: file:line:text, production files only (no *_tests.rs / tests.rs)
grep_at() {
  local sha=$1 re=$2; shift 2
  git grep -n -E "$re" "$sha" -- "${@:-$V2}" | sed "s#^$sha:##" | grep -v -E '(_tests|/tests)\.rs:'
}
show() { git show "$1:$2" | awk -v a="$3" -v b="$4" 'NR >= a && NR <= b {printf "%s:%d: %s\n", F, NR, $0}' F="$2"; }
count() { grep -c . <<<"$1"; }

echo "pr962 trust-boundary call-site map - $(date -u +%FT%TZ)"
echo "head $HEAD base $BASE"

step "1. TrustStored / AlreadyVerified / VerifyAll (head)"
TS=$(grep_at "$HEAD" 'TrustStored|AlreadyVerified|VerifyAll'); echo "$TS"
AV=$(grep -E 'TrustStored::AlreadyVerified' <<<"$TS" | grep -v -E '== TrustStored')
echo "AlreadyVerified call expressions: $(count "$AV")"
[ "$(count "$AV")" -eq 2 ]; check $? "AlreadyVerified passed in exactly 2 call expressions"
BASE_TS=$(grep_at "$BASE" 'TrustStored|AlreadyVerified' || true)
[ -z "$BASE_TS" ]; check $? "TrustStored does not exist at base (new in this PR)"
grep -q -E 'slots\.rs:[0-9]+:pub\(super\) enum TrustStored' <<<"$TS"; check $? "TrustStored is pub(super) (not reachable from outside the v2 module)"

step "2. Who passes AlreadyVerified (enclosing fn of each call expression, head)"
while IFS=: read -r f l _; do
  fn=$(git show "$HEAD:$f" | awk -v l="$l" 'NR <= l && /^    (pub(\([a-z]+\))? )?fn [a-z_]+/ {n = NR; s = $0} END {sub(/^ +/, "", s); print n ": " s}')
  echo "$f:$l <- in $fn"
done <<<"$AV"
grep -q -E 'slots\.rs:[0-9]+:.*TrustStored::AlreadyVerified' <<<"$AV"; check $? "both AlreadyVerified call expressions are in slots.rs"
show "$HEAD" $V2/slots.rs "$(grep_at "$HEAD" 'fn rebuild_from_snapshot' | cut -d: -f2)" \
  "$(( $(grep_at "$HEAD" 'fn rebuild_from_snapshot' | cut -d: -f2) + 14 ))"
L=$(grep_at "$HEAD" '^    fn from_stored_state_with_trust' | cut -d: -f2)
show "$HEAD" $V2/slots.rs "$L" "$((L + 54))"

step "3. Public cold-recovery entry points (head) always VerifyAll"
for fn in from_stored_state from_stored_state_at; do
  L=$(grep_at "$HEAD" "^    pub fn $fn\(" | cut -d: -f2)
  BODY=$(git show "$HEAD:$V2/slots.rs" | awk -v a="$L" 'NR >= a {print; if (/^    }$/) exit}')
  echo "$V2/slots.rs:$L pub fn $fn: $(grep -o -E 'TrustStored::[A-Za-z]+|Self::from_stored_state_at' <<<"$BODY" | tr '\n' ' ')"
  grep -q -E 'TrustStored::VerifyAll|Self::from_stored_state_at\(' <<<"$BODY" && ! grep -q AlreadyVerified <<<"$BODY"
  check $? "pub fn $fn enters with VerifyAll (directly or via from_stored_state_at)"
done
PUBRB=$(grep_at "$HEAD" 'pub(\([a-z]+\))? fn (rebuild_from_snapshot|from_stored_state_with_trust|recover|verify_frame)\(' || true)
[ -z "$PUBRB" ]; check $? "rebuild_from_snapshot / from_stored_state_with_trust / recover / verify_frame are private"

step "4. rebuild_from_snapshot callers (base and head)"
for sha in "$BASE" "$HEAD"; do
  R=$(grep_at "$sha" '\.rebuild_from_snapshot\(&'); echo "$( [ "$sha" = "$HEAD" ] && echo head || echo base):"; echo "$R"
  while IFS=: read -r f l _; do
    fn=$(git show "$sha:$f" | awk -v l="$l" 'NR <= l && /^    (pub(\([a-z]+\))? )?fn [a-z_]+/ {s = $0} END {sub(/^ +/, "", s); sub(/\(.*/, "", s); print s}')
    echo "  $f:$l in $fn"
  done <<<"$R"
done
HR=$(grep_at "$HEAD" '\.rebuild_from_snapshot\(&')
[ "$(count "$HR")" -eq 3 ]; check $? "rebuild_from_snapshot has exactly 3 callers at head"
L=$(grep_at "$BASE" '^    fn rebuild_from_snapshot' | cut -d: -f2)
echo "base rebuild_from_snapshot body:"; show "$BASE" $V2/slots.rs "$L" "$((L + 12))"
git show "$BASE:$V2/slots.rs" | awk -v a="$L" 'NR >= a && NR <= a + 12' | grep -q 'Self::from_stored_state_at('
check $? "at base rebuild_from_snapshot went through pub from_stored_state_at (full ML-DSA-87 re-verify)"

step "5. What AlreadyVerified skips (head)"
L=$(grep_at "$HEAD" '^    fn verify_frame' | cut -d: -f2); show "$HEAD" $V2/slots.rs "$L" "$((L + 25))"
VF=$(git show "$HEAD:$V2/slots.rs" | awk -v a="$L" 'NR >= a && NR <= a + 25')
grep -q 'WrongChain' <<<"$VF" && grep -q 'InvalidTime' <<<"$VF" && grep -q 'ok_or(Error::WrongSigner)' <<<"$VF"
check $? "verify_frame keeps chain, time and key-existence checks on both trust levels"
[ "$(grep -c 'trust == TrustStored::VerifyAll' <<<"$VF")" -eq 1 ] && grep -q 'parsed.verify(key' <<<"$VF"
check $? "verify_frame gates only parsed.verify on VerifyAll"
L=$(grep_at "$HEAD" 'pub\(super\) fn restore_sync' $V2/sync.rs | cut -d: -f2); show "$HEAD" $V2/sync.rs "$L" "$((L + 35))"
RS=$(git show "$HEAD:$V2/sync.rs" | awk -v a="$L" 'NR >= a && NR <= a + 35')
[ "$(grep -c 'trust == TrustStored::VerifyAll' <<<"$RS")" -eq 2 ]; check $? "restore_sync gates exactly 2 checks on VerifyAll (key id, SignedTrustView signature)"
grep -q 'InvalidView' <<<"$RS" && grep -q 'ok_or(Error::WrongSigner)' <<<"$RS" && grep -q 'InconsistentLog' <<<"$RS"
check $? "restore_sync keeps owner/chain, key-existence and pruned-metadata checks on both trust levels"

step "6. Live intake: frame signature checks before storing (head)"
grep_at "$HEAD" '(self|engine)\.verify\(|verify_with_view_key\(|parsed\.verify\(' "$V2/slots.rs" "$V2/sync.rs"
step "6b. Every place that adds a frame, key or signed view (head)"
grep_at "$HEAD" 'frames\.push\(|make_mut\(&mut self\.keys\)|keys\.insert\(id|signed_views\)\.insert' "$V2/slots.rs" "$V2/sync.rs"
L=$(grep_at "$HEAD" '^            Key\(pk\) => \{' $V2/sync.rs | cut -d: -f2); show "$HEAD" $V2/sync.rs "$L" "$((L + 8))"
git show "$HEAD:$V2/sync.rs" | awk -v a="$L" 'NR >= a && NR <= a + 8' | grep -q 'ValidatorId::from_public_key(pk'
check $? "peer Key(pk) derives the id from the key itself (key-id invariant holds for every stored key)"
L=$(grep_at "$HEAD" 'pub fn verify_with_view_key' crates/consensus_cobalt/src/v2/wire.rs | cut -d: -f2)
show "$HEAD" crates/consensus_cobalt/src/v2/wire.rs "$L" "$((L + 15))"
git show "$HEAD:crates/consensus_cobalt/src/v2/wire.rs" | awk -v a="$L" 'NR >= a && NR <= a + 15' | grep -q 'owner_key.ok_or(Error::WrongSigner)'
check $? "peer View(signed) is stored only after the owner's VIEW_TAG signature verifies (no owner key -> WrongSigner)"
L=$(grep_at "$HEAD" '^    fn receive_parsed' $V2/slots.rs | cut -d: -f2); show "$HEAD" $V2/slots.rs "$L" "$((L + 48))"
git show "$HEAD:$V2/slots.rs" | awk -v a="$L" 'NR >= a && NR <= a + 48' | awk '/self\.verify\(parsed\)\?/ {v = 1} /late_proof|self\.stage\(/ && !v {bad = 1} END {exit bad}'
check $? "receive_parsed calls self.verify before late_proof / stage (the paths that push peer frames)"

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
