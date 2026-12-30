#!/usr/bin/env bash
# Fresh anonymous check of the published PR #948 review: clone darkmatter-sudo/pft-ledger-stats at a pinned commit
# with no credentials, verify reviews/pr948/SHA256SUMS, recount the six-process run table from the committed run
# transcripts, clone postfiatorg/postfiatl1v2 anonymously and confirm the pins, the five-file diff, that the squash
# merge carries the same five files, and every head line the README cites; then confirm every published file of this
# folder returns HTTP 200 as a raw URL pinned to the commit and is byte-identical to the clone, and (if given) that
# the PR review returns HTTP 200 and is a COMMENTED review on the pinned head.
# No rebuild: the builds take ~45 min at -j1 and the tests/runs ~2 h; the recorded logs in logs/ are the build and
# test evidence, and section B proves the pins and lines they cite are what a reader gets today.
# Clones live under ~/.cache (/tmp is noexec here) and are removed afterwards.
# Usage: fresh-clone.sh <pft-ledger-stats-commit-sha> [<review id>]   (stdout; tee it)
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8
PIN=${1:?usage: fresh-clone.sh <commit-sha> [<review id>]}
REV=${2:-}
REPO=https://github.com/darkmatter-sudo/pft-ledger-stats.git
L1=https://github.com/postfiatorg/postfiatl1v2.git
RAW=https://raw.githubusercontent.com/darkmatter-sudo/pft-ledger-stats
DIR=reviews/pr948
BASE=a961448956be9e422aa243d193bc9ca163aeee83
HEAD=23a9c76efaefd4336d278494edcaf428932c8f29
MAIN=b4da46a620cb6511a2dbaa021102fcc1ea825009
MERGE=921b5f79f2a6b4b89acb73aa4835e0ac3d39a187
NET=crates/network/src/cobalt_v2.rs
HS=crates/network/src/cobalt_v2/handshake.rs
RT=crates/node/src/cobalt_v2_runtime.rs
for tool in git curl sha256sum awk sed grep diff python3 cmp; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
FAILS=0
check() { local what=$1; shift
  if "$@"; then echo "CHECK ok   $what"; else echo "CHECK FAIL $what"; FAILS=$((FAILS + 1)); fi; }
anon_git() { GIT_TERMINAL_PROMPT=0 git -c credential.helper= "$@"; }
WORK=$(mktemp -d "$HOME/.cache/pr948fresh.XXXXXX"); chmod 755 "$WORK"
trap 'chmod -R u+w "$WORK" 2>/dev/null; rm -rf "$WORK"' EXIT

echo "pr948 fresh clone - $(date -u +%FT%TZ) - $REPO @ $PIN"
echo "## A. anonymous clone of the review repo, checksums, run table"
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
echo "\$ per CPU limit: runs, passes, failures (from logs/runs/cpus*-*.txt test result lines)"
for cpus in 2 4; do
  n=0 pass=0 fail=0
  for f in "$D"/logs/runs/cpus"$cpus"-*.txt; do
    [ -e "$f" ] || continue
    n=$((n + 1))
    if grep -q '^test result: ok\. 7 passed; 0 failed' "$f"; then pass=$((pass + 1)); else fail=$((fail + 1)); fi
  done
  echo "  cpus=$cpus runs=$n pass=$pass fail=$fail"
  check "cpus=$cpus has >= 10 run transcripts" [ "$n" -ge 10 ]
done
check "results.tsv has one row per run transcript" \
  [ "$(($(wc -l < "$D/logs/results.tsv") - 1))" = "$(find "$D/logs/runs" -name 'cpus*.txt' | wc -l)" ]

echo "## B. anonymous postfiatl1v2 clone: pins, diff, squash merge, cited head lines"
echo "\$ git clone -q --filter=blob:none $L1 <tmp>/l1 && git fetch -q origin pull/948/head:pr948"
anon_git clone -q --filter=blob:none "$L1" "$WORK/l1" || { echo "postfiatl1v2 clone failed"; exit 1; }
p() { git -C "$WORK/l1" "$@"; }
anon_git -C "$WORK/l1" fetch -q origin pull/948/head:pr948 || { echo "PR fetch failed"; exit 1; }
for s in $BASE $HEAD $MAIN $MERGE; do check "commit $s present" p cat-file -e "$s^{commit}"; done
check "pull/948/head = $HEAD" [ "$(p rev-parse pr948)" = $HEAD ]
check "merge-base(head, base) = base" [ "$(p merge-base $HEAD $BASE)" = $BASE ]
check "squash merge parent = card main" [ "$(p rev-parse "$MERGE^")" = $MAIN ]
check "squash merge is on origin/main" p merge-base --is-ancestor $MERGE origin/main
echo "\$ git diff --numstat $BASE $HEAD"
p diff --numstat $BASE $HEAD
check "base..head = the five PR files, +1031 -51" [ "$(p diff --shortstat $BASE $HEAD)" = \
  " 5 files changed, 1031 insertions(+), 51 deletions(-)" ]
echo "\$ git diff --stat $HEAD $MERGE -- <the five PR files>"
files=$(p diff --name-only $BASE $HEAD)
# shellcheck disable=SC2086  # word-split the five paths on purpose
p diff --stat $HEAD $MERGE -- $files
# shellcheck disable=SC2086
check "the five PR files are identical at head and at the squash merge" p diff --quiet $HEAD $MERGE -- $files
for f in $files; do echo "  sha256 $f at head $(p show "$HEAD:$f" | sha256sum | cut -c1-64)"; done

p show "$HEAD:$RT" > "$WORK/rt.rs"; p show "$HEAD:$NET" > "$WORK/net.rs"; p show "$HEAD:$HS" > "$WORK/hs.rs"
# file|line|text that the head line must contain (README "Clause audit" citations)
while IFS='|' read -r file line want; do
  case $file in rt) src=$WORK/rt.rs path=$RT ;; net) src=$WORK/net.rs path=$NET ;; hs) src=$WORK/hs.rs path=$HS ;; esac
  got=$(sed -n "${line}p" "$src")
  echo "  $path:$line $got" | sed 's/  */ /g'
  check "head $path:$line contains '$want'" grep -qF -- "$want" <<<"$got"
done <<'EOF'
rt|326|struct ConfiguredPeer {
rt|335|const REDIAL_INTERVAL: Duration = Duration::from_secs(2);
rt|336|const MAX_REDIAL_INTERVAL: Duration = Duration::from_secs(60);
rt|337|const SOCKET_HISTORY: Duration = Duration::from_secs(60);
rt|342|self.delay = (self.delay * 2).clamp(REDIAL_INTERVAL, MAX_REDIAL_INTERVAL);
rt|349|self.last_attempt = now;
rt|350|self.delay = if now.duration_since(since) >= timeout {
rt|351|REDIAL_INTERVAL
rt|353|self.delay.max(REDIAL_INTERVAL)
rt|361|self.connection.is_none() && now.duration_since(self.last_attempt) >= self.delay
rt|786|self.configured_peers.retain(|id, target| {
rt|790|self.transport.disconnect(target.listener);
rt|791|self.transport.disconnect_id(id.0);
rt|838|.find_map(|(&id, p)| p.matches(addr, now).then_some(id))
rt|848|if let Some(target) = self.configured_peers.remove(&id) {
rt|877|if !self.transport.is_member(id.0) {
rt|895|Err(e) if e.kind() == io::ErrorKind::WouldBlock => false,
rt|928|for (addr, id) in self.transport.take_identity_mismatches() {
rt|932|peer.delay = MAX_REDIAL_INTERVAL;
rt|945|let split = due.partition_point(|&id| id <= last);
rt|951|Err(e) if e.kind() == io::ErrorKind::WouldBlock => continue,
rt|968|target.lost(now, self.peer_timeout);
rt|1225|self.sync(&new)?;
rt|1226|self.redial_missing();
net|31|const RECENT_LIVE_VOTES: usize = 4096;
net|299|live_votes: VecDeque<VoteDigest>,
net|318|.saturating_sub(postfiat_crypto_provider::ML_DSA_87_SIGNATURE_BYTES);
net|320|let short: VoteDigest = digest[..16].try_into().unwrap();
net|324|if self.live_votes.len() == RECENT_LIVE_VOTES {
net|596|if expected.is_some() && self.connection_id(addr) == expected {
net|599|ErrorKind::AddrInUse
net|615|if self.dials.len() + self.pending.values().filter(|p| p.client).count()
net|653|.retain(|_, h| h.expected != Some(id) && h.remote_id != Some(id));
net|722|self.identity_mismatches.clear();
net|749|if e.kind() == ErrorKind::PermissionDenied {
net|751|self.identity_mismatches.push((addr, expected));
net|781|if h.client {
net|958|PeerCharge::Duplicate if !received.repeated_live => PeerCharge::Requested,
net|1128|repeated_live: live_vote && p.repeated_live_vote(&frame),
net|1159|self.authenticate(now);
hs|87|pub(super) expected: Option<ValidatorId>,
hs|91|pub(super) remote_id: Option<ValidatorId>,
EOF

echo "## C. raw URLs pinned to $PIN (unauthenticated)"
while read -r f; do
  code=$(curl -s -o "$WORK/raw.bin" -w '%{http_code}' "$RAW/$PIN/$DIR/$f")
  same=no; cmp -s "$WORK/raw.bin" "$D/$f" && same=identical
  echo "$code $same $RAW/$PIN/$DIR/$f"
  if [ "$code" != 200 ] || [ $same != identical ]; then echo "CHECK FAIL raw $f -> $code $same"; FAILS=$((FAILS + 1)); fi
done < <(git -C "$D" ls-files)
echo "# raw URLs checked: $(git -C "$D" ls-files | wc -l)"

if [ -n "$REV" ]; then
  echo "## D. PR #948 review $REV (unauthenticated)"
  for u in "https://github.com/postfiatorg/postfiatl1v2/pull/948#pullrequestreview-$REV" \
           "https://api.github.com/repos/postfiatorg/postfiatl1v2/pulls/948/reviews/$REV"; do
    code=$(curl -s -o /dev/null -w '%{http_code}' "$u"); echo "$code $u"
    [ "$code" = 200 ] || { echo "CHECK FAIL review URL -> $code"; FAILS=$((FAILS + 1)); }
  done
  curl -s -o "$WORK/review.json" "https://api.github.com/repos/postfiatorg/postfiatl1v2/pulls/948/reviews/$REV"
  python3 -I -c '
import json, sys
r = json.load(open(sys.argv[1], encoding="utf-8"))
print("review state=%s user=%s commit_id=%s submitted_at=%s" % (r["state"], r["user"]["login"], r["commit_id"], r["submitted_at"]))
for n, line in enumerate(r["body"].splitlines(), 1):
    print("review body L%d: %s" % (n, line))' "$WORK/review.json"
  check "PR #948 review is COMMENTED on $HEAD" python3 -I -c '
import json, sys
r = json.load(open(sys.argv[1], encoding="utf-8"))
sys.exit(r["state"] != "COMMENTED" or r["commit_id"] != sys.argv[2])' "$WORK/review.json" $HEAD
fi

echo
echo "FRESH CLONE $PIN fails=$FAILS"
[ "$FAILS" = 0 ]
