#!/usr/bin/env bash
# Independent Linux review of postfiatorg/postfiatl1v2 PR #924 ("Repair the two guest identity checks on main",
# goodalexander): complete A666 guest-Cargo.lock + `cargo metadata --locked` guard, and the pft-lane-export
# identity re-record. Nothing is built for SP1: no ELF rebuild, no proving, no keys, no node.
# Usage: review.sh <postfiatl1v2 clone> <scratch dir> <out dir>
#   <postfiatl1v2 clone>  any full clone of the public repo (the pinned commits are fetched by SHA)
#   <scratch dir>         new or empty dir (git-archive workspaces + a private CARGO_HOME)
#   <out dir>             new or empty dir; receives the lockfile diff, package sets, metadata stderr and CI excerpts
# Needs: rustup with toolchain 1.95.0 (`cargo +1.95.0`), git, curl, jq, python3, sha256sum.
# Network: git fetch of the public repo, crates.io index/API + sp1-patches git deps (cargo metadata), and
# unauthenticated api.github.com reads (PR, runs, jobs, artifacts). Job log lines need an authenticated `gh`
# (GitHub serves Actions logs only to signed-in users); without it that step prints SKIP and stays out of the count.
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8

PR=924
HEAD=3b4fade6b05e6aa5e3f8afe4d717aa17c7517023   # PR head reviewed
BASE=54008568a9aa9d16df99868efcf5c53701b4bb91   # PR base when the review was requested
MBASE=94c646f8d5d78326f53bfbe6d4aad1f0712c04f5  # merge base (= the main commit the PR records the identity for)
SRC=16d41b5ddd9a3a19921c8304dd1e658ba1f0a721    # A666 candidate source commit (candidate-identity.json)
GUEST=tools/nav-reserve-proof/programs/reserve-proof-guest
QUAL=tools/nav-reserve-proof/qualifications/freshness-and-debt-20260924
LANE=programs/pft-lane-export
INV=docs/status/OPEN-SOURCE-PROOF-PUBLIC-INPUT-INVENTORY-20260716.json
RUNS="52386245662 52400269974"
GH=https://api.github.com/repos/postfiatorg/postfiatl1v2
UA="pr924-review (github.com/darkmatter-sudo/pft-ledger-stats)"
HERE=$(cd "$(dirname "$0")" && pwd)

[ $# -eq 3 ] || { echo "usage: $0 <postfiatl1v2 clone> <scratch dir> <out dir>" >&2; exit 2; }
for tool in git curl jq python3 sha256sum awk sed grep cmp rustup; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
cargo +1.95.0 --version >/dev/null 2>&1 || { echo "missing toolchain: cargo +1.95.0 (rustup toolchain install 1.95.0)" >&2; exit 2; }
REPO=$(cd "$1" && pwd) || exit 2
mkdir -p "$2" "$3" && SCR=$(cd "$2" && pwd) && OUT=$(cd "$3" && pwd) || exit 2
[ -z "$(ls -A "$SCR")" ] || { echo "not empty: $SCR" >&2; exit 2; }
[ -z "$(ls -A "$OUT")" ] || { echo "not empty: $OUT" >&2; exit 2; }
export CARGO_HOME=$SCR/cargo-home CARGO_TERM_COLOR=never

fails=0
check() { # <0|1> <text>
  if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi
}
step() { echo; echo "## $*"; }
red() { sed -E "s#$SCR/#<scratch>/#g; s#$OUT/#<out>/#g; s#$REPO/#<l1v2>/#g; s#(^|[ \"'=(:])$HOME/#\1<home>/#g"; }
api() { curl -sf -H "User-Agent: $UA" -H 'Accept: application/vnd.github+json' "$GH/$1"; }
crate() { curl -sf -H "User-Agent: $UA" "https://crates.io/api/v1/crates/$1"; }
meta() { # <label> <workspace>: cargo +1.95.0 metadata --locked in the guest dir; prints rc and the error line
  local rc
  (cd "$2/$GUEST" && cargo +1.95.0 metadata --locked --format-version 1 >/dev/null 2>"$SCR/meta-$1.err"); rc=$?
  red <"$SCR/meta-$1.err" >"$OUT/meta-$1.err"
  echo "metadata $1 rc=$rc first-error: $(grep -m1 '^error' "$OUT/meta-$1.err" || echo '-')"
  return $rc
}
fresh_ws() { # <name>: git archive of SRC into the scratch dir (as the CI job does)
  mkdir -p "$SCR/$1" && git -C "$REPO" archive "$SRC" | tar -x -C "$SCR/$1"
}

echo "pr924 guest lockfile review run - $(date -u +%FT%TZ)"
echo "head $HEAD"; echo "base $BASE"; echo "merge-base $MBASE"; echo "source $SRC"
echo "bundle files: $(cd "$HERE" && sha256sum review.sh lockcmp.py | awk '{printf "%s=%s ", $2, substr($1, 1, 16)}')"
# shellcheck disable=SC1091
echo "host: $(. /etc/os-release && echo "$PRETTY_NAME"), $(cargo +1.95.0 --version), $(git --version), python $(python3 -c 'import sys; print(sys.version.split()[0])')"

step "1. pins and diff scope"
git -C "$REPO" fetch -q origin "$HEAD" "$BASE" "$SRC" 2>/dev/null || echo "fetch by SHA failed (using local objects)"
LS=$(git -C "$REPO" ls-remote origin "refs/pull/$PR/head" refs/heads/main)
while read -r line; do echo "ls-remote $line"; done <<<"$LS"
grep -q "^$HEAD	refs/pull/$PR/head$" <<<"$LS"; check $? "PR #$PR head is still $HEAD"
PRJ=$(api "pulls/$PR")
echo "api pr: $(jq -c '{state, merged, head: .head.sha, base: .base.sha, mergeable_state}' <<<"$PRJ")"
[ "$(jq -r .base.sha <<<"$PRJ")" = "$BASE" ]; check $? "PR base is $BASE"
[ "$(git -C "$REPO" merge-base "$BASE" "$HEAD")" = "$MBASE" ]; check $? "merge-base(base, head) = $MBASE"
[ "$(git -C "$REPO" cat-file -t "$SRC")" = commit ]; check $? "source commit $SRC exists"
git -C "$REPO" log --format='commit %h %ad %s' --date=iso-strict "$MBASE..$HEAD"
git -C "$REPO" diff --name-status "$BASE...$HEAD" | tee "$OUT/pr-files.txt"
[ "$(wc -l <"$OUT/pr-files.txt")" -eq 8 ]; check $? "PR changes 8 files (three-dot diff)"
SRCJ=$(git -C "$REPO" show "$HEAD:$QUAL/candidate-identity.json")
[ "$(jq -r .source_commit <<<"$SRCJ")" = "$SRC" ]; check $? "candidate-identity.json source_commit = $SRC"

step "2. lockfile package sets (source $SRC guest Cargo.lock vs PR $QUAL/guest-Cargo.lock)"
git -C "$REPO" show "$SRC:$GUEST/Cargo.lock" >"$OUT/orig.lock"
git -C "$REPO" show "$HEAD:$QUAL/guest-Cargo.lock" >"$OUT/repl.lock"
sha256sum "$OUT/orig.lock" "$OUT/repl.lock" | red
echo "[[package]] blocks: orig $(grep -c '^\[\[package\]\]' "$OUT/orig.lock") repl $(grep -c '^\[\[package\]\]' "$OUT/repl.lock")"
diff -u --label "$SRC:$GUEST/Cargo.lock" --label "$HEAD:$QUAL/guest-Cargo.lock" "$OUT/orig.lock" "$OUT/repl.lock" >"$OUT/lockfile.diff"
echo "lockfile.diff: $(grep -c '^+[^+]' "$OUT/lockfile.diff") added lines, $(grep -c '^-[^-]' "$OUT/lockfile.diff") removed lines"
LC=$(python3 -I "$HERE/lockcmp.py" "$OUT/orig.lock" "$OUT/repl.lock" "$OUT/pkgsets.json")
echo "$LC"
grep -q '^only_in_repl=18 only_in_orig=0$' <<<"$LC"; check $? "replacement adds exactly 18 packages and removes none"
grep -q '^common_checksum_diff=0 common_source_diff=0$' <<<"$LC"; check $? "the common packages keep version, checksum and source"
for p in x509-parser p384 rsa; do
  grep -q "^  + $p " <<<"$LC"; check $? "added set names $p"
done
grep -q 'added_packages_outside_closure=0 ' <<<"$LC"; check $? "all 18 added packages lie in the dependency closure of x509-parser, p384, rsa"
grep -q '^data-encoding in repl=2.11.1 in orig=-$' <<<"$LC"; check $? "data-encoding is 2.11.1 in the replacement and absent from the source lock"

step "3. crates.io publication times (data-encoding)"
DE=$(crate data-encoding/versions)
for v in 2.11.1 2.12.0; do
  echo "crates.io data-encoding $v: $(jq -c --arg v "$v" '.versions[] | select(.num == $v) | {num, created_at, checksum}' <<<"$DE")"
done
T12=$(jq -r '.versions[] | select(.num == "2.12.0") | .created_at' <<<"$DE")
[[ "$T12" == 2026-12-28T21:35:33* ]]; check $? "data-encoding 2.12.0 published 2026-12-28T21:35:33Z (PR body: 21:35:33 UTC)"
NEWEST=$(jq -r '[.versions[] | select(.yanked | not)] | max_by(.created_at) | .num' <<<"$DE")
echo "newest non-yanked data-encoding now: $NEWEST"
CS12=$(jq -r '.versions[] | select(.num == "2.12.0") | .checksum' <<<"$DE")
echo "source commit date: $(git -C "$REPO" show -s --format=%cI "$SRC")"

step "4. cargo +1.95.0 metadata --locked (git-archive of $SRC, as the CI step does)"
fresh_ws ws-orig
meta orig-lock "$SCR/ws-orig"; [ $? -eq 101 ]; check $? "RED: source commit's own lock fails metadata --locked (rc 101)"
fresh_ws ws-repl && cp "$OUT/repl.lock" "$SCR/ws-repl/$GUEST/Cargo.lock"
meta repl-lock "$SCR/ws-repl"; check $? "GREEN: PR guest-Cargo.lock passes metadata --locked (rc 0)"
cmp -s "$OUT/repl.lock" "$SCR/ws-repl/$GUEST/Cargo.lock"; check $? "metadata --locked left the replacement lock byte-identical"

step "5. guard mutants (each on a fresh workspace with the replacement lock)"
mutant() { # <label> <python edit of the lock text> <expected rc> <meaning>
  local rc
  fresh_ws "ws-$1" && cp "$OUT/repl.lock" "$SCR/ws-$1/$GUEST/Cargo.lock"
  python3 -I -c "import sys,re; p=sys.argv[1]; t=open(p).read(); n=$2; open(p,'w').write(n)" "$SCR/ws-$1/$GUEST/Cargo.lock" "$CS12"
  diff -u --label repl --label "$1" "$OUT/repl.lock" "$SCR/ws-$1/$GUEST/Cargo.lock" >"$OUT/mutant-$1.diff"
  echo "mutant $1: $(grep -c '^[-+][^-+]' "$OUT/mutant-$1.diff") changed lines (mutant-$1.diff)"
  [ -s "$OUT/mutant-$1.diff" ]; check $? "$1: the mutation was applied"
  meta "$1" "$SCR/ws-$1"; rc=$?
  [ "$rc" -eq "$3" ]; check $? "$1: rc=$rc, expected $3 ($4)"
}
# M1: drop the x509-parser package block (an incomplete lock, the failure the guard targets)
mutant M1-delete-x509 're.sub(r"\[\[package\]\]\nname = \"x509-parser\"\n.*?\n\n", "", t, count=1, flags=re.S)' 101 "incomplete lock is stopped"
# M2: data-encoding 2.11.1 -> 2.12.0 with the 2.11.1 checksum left in place
mutant M2-de212-stale-checksum 't.replace("name = \"data-encoding\"\nversion = \"2.11.1\"", "name = \"data-encoding\"\nversion = \"2.12.0\"")' 101 "checksum mismatch is stopped"
# M3: data-encoding 2.12.0 with the correct crates.io checksum (a complete but different lock)
mutant M3-de212-real-checksum 're.sub(r"(name = \"data-encoding\"\nversion = )\"2.11.1\"(\nsource = .*?\nchecksum = )\"[0-9a-f]+\"", lambda m: m.group(1) + "\"2.12.0\"" + m.group(2) + "\"" + sys.argv[2] + "\"", t)' 0 "LIMITATION: metadata --locked checks completeness, not equality with the recorded lock"
grep -c "^error" "$OUT"/meta-*.err | red

step "6. pft-lane-export identity at the PR head"
git -C "$REPO" show "$HEAD:$LANE/elf/pft-lane-export-program" >"$SCR/elf-head"
git -C "$REPO" show "$MBASE:$LANE/elf/pft-lane-export-program" >"$SCR/elf-mbase"
ELF=$(sha256sum <"$SCR/elf-head" | cut -c1-64); ELF0=$(sha256sum <"$SCR/elf-mbase" | cut -c1-64)
echo "elf sha256 head=$ELF size=$(wc -c <"$SCR/elf-head") | merge-base=$ELF0 size=$(wc -c <"$SCR/elf-mbase")"
PI=$(git -C "$REPO" show "$HEAD:$LANE/program-info.json"); PI0=$(git -C "$REPO" show "$MBASE:$LANE/program-info.json")
RL=$(git -C "$REPO" show "$HEAD:$LANE/releases.json"); RL0=$(git -C "$REPO" show "$MBASE:$LANE/releases.json")
IV=$(git -C "$REPO" show "$HEAD:$INV" | jq -c '[.. | objects | select(.program? == "programs/pft-lane-export")][0] | {program_vkey, elf_sha256}')
IV0=$(git -C "$REPO" show "$MBASE:$INV" | jq -c '[.. | objects | select(.program? == "programs/pft-lane-export")][0] | {program_vkey, elf_sha256}')
LAST=$(jq -c '.releases[-1]' <<<"$RL")
VK=$(jq -r .program_vkey <<<"$PI")
echo "program-info.json: $(jq -c '{elf_sha256, program_vkey, source_commit, cargo_lock_sha256}' <<<"$PI")"
echo "releases.json[-1]: $(jq -c '{id, source_commit, elf_sha256, program_vkey, cargo_lock_sha256}' <<<"$LAST")"
echo "inventory entry:   $IV (merge-base $IV0)"
[ "$ELF" = "$(jq -r .elf_sha256 <<<"$PI")" ]; check $? "committed ELF sha256 = program-info.json elf_sha256 ($ELF)"
[ "$ELF" = "$(jq -r .elf_sha256 <<<"$LAST")" ]; check $? "committed ELF sha256 = releases.json latest elf_sha256"
[ "$VK" = "$(jq -r .program_vkey <<<"$LAST")" ]; check $? "program-info.json program_vkey = releases.json latest program_vkey ($VK)"
[ "$(jq -c '{program_vkey, elf_sha256}' <<<"$PI" | jq -cS .)" = "$(jq -cS . <<<"$IV")" ]; check $? "inventory entry carries the same ELF sha256 and vkey"
[ "$(jq -r .source_commit <<<"$PI")" = "$MBASE" ] && [ "$(jq -r .source_commit <<<"$LAST")" = "$MBASE" ]; check $? "program-info.json and releases.json latest name source_commit $MBASE"
LOCKSHA=$(git -C "$REPO" show "$MBASE:$LANE/Cargo.lock" | sha256sum | cut -c1-64)
OLDSRC=$(jq -r .source_commit <<<"$PI0")
echo "sha256 $LANE/Cargo.lock at $MBASE = $LOCKSHA; at old source $OLDSRC = $(git -C "$REPO" show "$OLDSRC:$LANE/Cargo.lock" | sha256sum | cut -c1-64)"
[ "$LOCKSHA" = "$(jq -r .cargo_lock_sha256 <<<"$PI")" ] && [ "$LOCKSHA" = "$(jq -r .cargo_lock_sha256 <<<"$LAST")" ]; check $? "unchanged cargo_lock_sha256 still matches $LANE/Cargo.lock at $MBASE"
echo "program-info.json fields old (merge-base) -> new (head):"
jq -n --argjson a "$PI0" --argjson b "$PI" -r '($a | keys) + ($b | keys) | unique[] as $k | select($a[$k] != $b[$k]) | "  \($k): \($a[$k] | tojson) -> \($b[$k] | tojson)"' | tee "$OUT/identity-fields.txt"
echo "  (unchanged: $(jq -n --argjson a "$PI0" --argjson b "$PI" -r '[($a | keys)[] as $k | select($a[$k] == $b[$k]) | $k] | join(" ")'))"
echo "releases.json: $(jq '.releases | length' <<<"$RL0") -> $(jq '.releases | length' <<<"$RL") releases; earlier entries unchanged: $(jq -n --argjson a "$RL0" --argjson b "$RL" '$a.releases == $b.releases[:($a.releases | length)]'); verifier_pins $(jq -c .verifier_pins <<<"$RL0") -> $(jq -c .verifier_pins <<<"$RL")"
[ "$(jq -n --argjson a "$RL0" --argjson b "$RL" '$a.releases == $b.releases[:($a.releases | length)] and ($b.releases | length) == ($a.releases | length) + 1 and $a.verifier_pins == $b.verifier_pins')" = true ]
check $? "releases.json only appends one release; verifier_pins unchanged"
echo "inventory: $IV0 -> $IV" | tee -a "$OUT/identity-fields.txt"

step "7. the two cited CI runs (unauthenticated API) + artifacts"
for r in $RUNS; do
  RJ=$(api "actions/runs/$r"); JJ=$(api "actions/runs/$r/jobs")
  echo "run $r: $(jq -c '{name, event, head_sha, conclusion, created_at}' <<<"$RJ")"
  jq -r '.jobs[] | "  job \(.name) \(.conclusion); failed steps: \([.steps[] | select(.conclusion == "failure") | .name] | join(", "))"' <<<"$JJ"
  [ "$(jq -r .head_sha <<<"$RJ")" = "$MBASE" ]; check $? "run $r built $MBASE"
  [ "$(jq -r '[.jobs[].steps[] | select(.conclusion == "failure") | .name] | join(",")' <<<"$JJ")" = "Compare with the committed identity" ]
  check $? "run $r failed only at 'Compare with the committed identity' (the stale record this PR replaces)"
  AID=$(jq -r --argjson r "$r" '.runs[] | select(.run_id == $r) | .artifact_id' <<<"$LAST")
  AD=$(jq -r --argjson r "$r" '.runs[] | select(.run_id == $r) | .artifact_digest' <<<"$LAST")
  AJ=$(api "actions/artifacts/$AID")
  echo "  artifact $AID: $(jq -c '{name, digest, expired, run: .workflow_run.id}' <<<"$AJ")"
  [ "$(jq -r .digest <<<"$AJ")" = "$AD" ] && [ "$(jq -r .workflow_run.id <<<"$AJ")" = "$r" ]; check $? "artifact $AID digest and run match releases.json"
done
echo "identity log lines (Actions logs need a signed-in gh; read-only):"
if gh auth status >/dev/null 2>&1; then
  for r in $RUNS; do
    gh run view "$r" -R postfiatorg/postfiatl1v2 --log 2>/dev/null >"$SCR/run-$r.log"
    grep -nE '(committed|rebuilt) +elf_sha256=[0-9a-f]{64}|build-a=[0-9a-f]{64}|pft-lane-export elf_sha256=[0-9a-f]{64}' "$SCR/run-$r.log" \
      | sed -E 's/^([0-9]+):[^\t]*\t[^\t]*\t/\1: /' | tee "$OUT/run-$r-identity.txt"
    grep -q "rebuilt   elf_sha256=$ELF program_vkey=$VK" "$SCR/run-$r.log"; check $? "run $r log: rebuilt ELF/vkey = PR head identity"
  done
else
  echo "SKIP no authenticated gh: job logs not readable anonymously (step 7 API checks above still apply)"
fi

step "8. PR head CI (unauthenticated check-runs)"
api "commits/$HEAD/check-runs?per_page=100" | jq -r '.check_runs[] | "  \(.name) \(.status) \(.conclusion)"' | sort | tee "$OUT/head-checks.txt"
for j in open-reserve-proof-kit build-lane-export-identity; do
  grep -q "^  $j completed success$" "$OUT/head-checks.txt"; check $? "PR head check '$j' completed success"
done

step "9. output files"
(cd "$OUT" && sha256sum ./* | sed 's# \./# #')
echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
