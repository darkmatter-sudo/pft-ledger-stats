#!/usr/bin/env bash
# Independent Linux review of postfiatorg/postfiatl1v2 PR #865 ("formal: prove the L1 fee functions equal the
# Lean fee model on every input", kwandoletcher): Charon/Aeneas translation of fee_schedule_v1.rs, the three
# exactness theorems, the 21 altered copies, and an independent Rust-vs-Lean-model differential.
# Usage: review-run.sh <postfiatl1v2 clone> <scratch dir> <out dir>
#   <postfiatl1v2 clone>  any full clone of the public repo (the pinned commits are fetched by SHA)
#   <scratch dir>         new or empty dir on an exec-capable path with ~25 GB free (Mathlib cache, Rust target)
#   <out dir>             new or empty dir; receives the differential JSONL files
# Network: git fetch / ls-remote of the public repo, one unauthenticated GitHub API read of the PR, and inside
# throwaway containers of the local image rust:1.95.0-bookworm (never pulled here): the Aeneas release (SHA-256
# checked by the PR's translate.sh), the elan installer (pinned commit + SHA-256), Lean/Rust toolchains, the
# Mathlib cache and crates.io. The differential binaries then run with --network none. No keys, wallet or RPC.
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N" (N = failed CHECK lines); exit 0 only if N=0.
set -uo pipefail
export TZ=UTC LC_ALL=C.UTF-8

HEAD=a6ecc0cef1b24715005764a8b80cd0b6e34d5a07   # PR head reviewed
BASE=85c307b1784b60bd532f203ed9c4a4119484ce99   # main when the review was requested (= merge base)
PR=865
API=https://api.github.com/repos/postfiatorg/postfiatl1v2/pulls/$PR
D=formal/lean-extraction/fee-schedule-v1
IMG=rust:1.95.0-bookworm
SEED=865 PER_PAIR=40   # differential: 17 families x 4 schemes x (1 default + 2 x edge set + 40 seeded random)
HERE=$(cd "$(dirname "$0")" && pwd)

[ $# -eq 3 ] || { echo "usage: $0 <postfiatl1v2 clone> <scratch dir> <out dir>" >&2; exit 2; }
for tool in git python3 curl grep sed sort awk sha256sum docker mktemp; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
docker image inspect "$IMG" >/dev/null 2>&1 || { echo "missing local docker image: $IMG" >&2; exit 2; }
REPO=$(cd "$1" && pwd) || exit 2
mkdir -p "$2" "$3" && SCR=$(cd "$2" && pwd) && OUT=$(cd "$3" && pwd) || exit 2
[ -z "$(ls -A "$SCR")" ] || { echo "not empty: $SCR" >&2; exit 2; }
[ -z "$(ls -A "$OUT")" ] || { echo "not empty: $OUT" >&2; exit 2; }
AVAIL_GIB=$(df -Pk "$SCR" | awk 'NR == 2 {print int($4 / 1048576)}')
[ "$AVAIL_GIB" -ge 25 ] || { echo "need >= 25 GiB free under $SCR (have $AVAIL_GIB)" >&2; exit 2; }

fails=0
check() { # <0|1> <text>
  if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi
}
step() { echo; echo "## $*"; }
red() { sed "s|$SCR|<scratch>|g; s|$OUT|<out>|g; s|$HERE|<bundle>|g; s|$REPO|<l1v2>|g; s|$HOME|<home>|g"; }
box() { # <network: net|none> <memory> <cmd...>: throwaway container, as this user, scratch + out at the same paths
  docker run --rm --network "$( [ "$1" = net ] && echo bridge || echo none )" --memory "$2" --cpus 3 \
    --user "$(id -u):$(id -g)" -e HOME="$SCR/home" -v "$SCR:$SCR" -v "$OUT:$OUT" -v "$HERE:/b:ro" -w "$SCR" "$IMG" "${@:3}"
}

echo "pr865 fee lean review run - $(date -u +%FT%TZ)"
echo "head $HEAD"
echo "base $BASE"
echo "bundle files: $(cd "$HERE" && sha256sum review-run.sh inner.sh peakmem_run.py gen_inputs.py compare.py fee_diff.rs leanmodel/Main.lean leanmodel/lakefile.toml | awk '{printf "%s=%s ", $2, substr($1, 1, 16)}')"
# shellcheck disable=SC1091
echo "host: $(. /etc/os-release && echo "$PRETTY_NAME"), $(nproc) cpus, $(awk '/MemTotal/ {printf "%.1f GiB", $2/1048576}' /proc/meminfo), docker $(docker version --format '{{.Server.Version}}' 2>/dev/null), image $IMG $(docker image inspect -f '{{.Id}}' "$IMG" | cut -c1-19)"

step "1. pins, diff scope, source.sha256"
git -C "$REPO" fetch -q origin "$HEAD" "$BASE" 2>/dev/null || echo "fetch by SHA failed (using local objects)"
LS=$(git -C "$REPO" ls-remote origin "refs/pull/$PR/head" refs/heads/main)
while read -r line; do echo "ls-remote $line"; done <<<"$LS"
grep -q "^$HEAD	refs/pull/$PR/head$" <<<"$LS"; check $? "PR #$PR head is still $HEAD"
PRJ=$(curl -fsS --retry 3 "$API")
python3 -I -c 'import json, sys
p = json.load(sys.stdin)
print("api state=%s merged=%s head=%s base_ref=%s author=%s changed_files=%s additions=%s deletions=%s" % (p["state"],
      p["merged"], p["head"]["sha"], p["base"]["ref"], p["user"]["login"], p["changed_files"], p["additions"], p["deletions"]))' <<<"$PRJ" | tee "$SCR/api.txt"
grep -q "^api state=open merged=False head=$HEAD base_ref=main " "$SCR/api.txt"; check $? "API: PR open, unmerged, head $HEAD, base branch main"
[ "$(git -C "$REPO" merge-base "$HEAD" "$BASE")" = "$BASE" ]; check $? "merge-base(head, base) = base $BASE"
git -C "$REPO" diff --name-status "$BASE" "$HEAD" | sed 's/^/diff /'
OUTSIDE=$(git -C "$REPO" diff --name-only "$BASE" "$HEAD" | grep -vc "^$D/")
NFILES=$(git -C "$REPO" diff --name-only "$BASE" "$HEAD" | wc -l)
echo "files changed=$NFILES outside $D/=$OUTSIDE"
[ "$OUTSIDE" -eq 0 ] && [ "$NFILES" -gt 0 ]; check $? "diff touches only $D/ ($NFILES files, $OUTSIDE outside)"
git clone -q --no-checkout "$REPO" "$SCR/base" && git -C "$SCR/base" checkout -q "$BASE"
git clone -q --no-checkout "$REPO" "$SCR/head" && git -C "$SCR/head" checkout -q "$HEAD"
git -C "$SCR/head" show "HEAD:$D/source.sha256" | sed 's/^/source.sha256 /'
(cd "$SCR/base" && git show "$HEAD:$D/source.sha256" | sha256sum -c -) 2>&1 | sed 's/^/base: /'
(cd "$SCR/base" && git show "$HEAD:$D/source.sha256" | sha256sum -c --quiet -); check $? "source.sha256 (3 files) matches the base tree $BASE"
(cd "$SCR/head" && sha256sum -c --quiet "$D/source.sha256"); check $? "source.sha256 also matches the head tree (Rust and model unedited by the PR)"
for f in crates/execution/src/fee_schedule_v1.rs crates/types/src/core_chain.rs; do
  [ "$(git -C "$REPO" rev-parse "$BASE:$f")" = "$(git -C "$REPO" rev-parse "$HEAD:$f")" ]; check $? "$f identical at base and head"
done
TPL=$(grep -rlE '^import .*FunsExternal_Template' "$SCR/head/$D" --include='*.lean' | grep -vc 'FunsExternal_Template.lean$')
SORRY=$(grep -rnwE 'sorry|admit|native_decide' "$SCR/head/$D" --include='*.lean' | grep -vc '/FunsExternal_Template.lean:')
AX=$(grep -rnE '^\s*axiom ' "$SCR/head/$D" --include='*.lean' | grep -vc '/FunsExternal_Template.lean:')
echo "lean files importing FunsExternal_Template=$TPL; sorry/admit/native_decide hits=$SORRY; axiom declarations=$AX (template excluded)"
[ "$TPL" -eq 0 ] && [ "$SORRY" -eq 0 ] && [ "$AX" -eq 0 ]; check $? "no sorry/admit/native_decide/axiom in the package, template not imported"

step "2-3. regenerate.sh, lake build --wfail, axioms, altered_copies.py (throwaway container, network on)"
box net 5g bash /b/inner.sh "$SCR" lean > "$SCR/lean.log" 2>&1
red < "$SCR/lean.log"
st() { grep -oE "^STEP $1 rc=[0-9]+" "$SCR/lean.log" | tail -1 | sed 's/.*rc=//'; }
[ "$(st regenerate)" = 0 ]; check $? "regenerate.sh rc=0 (source.sha256 OK + translation)"
for f in Types Funs FunsExternal_Template; do
  grep -qE "^$f\.lean is identical to a fresh translation: [0-9a-f]{64}$" "$SCR/lean.log"; check $? "$f.lean identical to a fresh pinned translation"
done
! grep -qE '^(@@ |--- .*\.lean|\+\+\+ )' "$SCR/lean.log"; check $? "no diff -u hunks printed by regenerate.sh"
[ "$(st cache)" = 0 ]; check $? "lake exe cache get rc=0"
[ "$(st build)" = 0 ]; check $? "lake build --wfail rc=0"
grep -E '^PEAKMEM cmd=.lake build --wfail' "$SCR/lean.log" | red
grep -qE "^PEAKMEM cmd='lake build --wfail' rc=0 wall_s=[0-9.]+ peak_rss_mib=[0-9]+$" "$SCR/lean.log"; check $? "lake build wall time and peak RSS recorded"
for t in canonical_state_bytes_exact tx_proof_units_exact minimum_fee_v1_exact; do
  grep -qF "'postfiat_execution.$t' depends on axioms: [propext, Classical.choice, Quot.sound]" "$SCR/lean.log"
  check $? "axioms of $t = [propext, Classical.choice, Quot.sound]"
done
! grep -qE 'sorryAx|declaration uses .sorry' "$SCR/lean.log"; check $? "no sorryAx in the build output"
NPASS=$(grep -cE '^PASS  copy [0-9]+: ' "$SCR/lean.log"); NFAIL=$(grep -cE '^FAIL  copy [0-9]+: ' "$SCR/lean.log")
echo "altered copies: PASS=$NPASS FAIL=$NFAIL (copy 0 = unedited control)"
[ "$(st altered)" = 0 ] && [ "$NPASS" -eq 22 ] && [ "$NFAIL" -eq 0 ]; check $? "altered_copies.py rc=0, 22/22 PASS (control 0 + 21 altered copies)"
for k in $(seq 1 21); do
  grep -qE "^PASS  copy $k: .*: proof fails at " "$SCR/lean.log"; check $? "altered copy $k rejected by the build"
done
grep -qE '^PASS  copy 0: .*: all proofs pass$' "$SCR/lean.log"; check $? "copy 0 (unedited) passes all proofs"

step "4. Rust vs Lean-model differential (inputs generated here; Rust example in the scratch head clone, never pushed)"
python3 -I "$HERE/gen_inputs.py" "$SEED" "$PER_PAIR" > "$OUT/inputs.jsonl"; check $? "gen_inputs.py seed=$SEED per_pair=$PER_PAIR"
box net 3g bash /b/inner.sh "$SCR" rust 2>&1 | tail -6 | red | tee "$SCR/rust.log"
grep -q '^STEP rustbuild rc=0$' "$SCR/rust.log"; check $? "fee_diff example builds (cargo --locked --release, Rust 1.95.0)"
box net 2g bash /b/inner.sh "$SCR" model 2>&1 | tail -5 | red | tee "$SCR/model.log"
grep -q '^STEP modelbuild rc=0$' "$SCR/model.log"; check $? "Lean model evaluator builds (Lean 4.20.0, model files in place)"
box none 1g sh -c "'$SCR/target/release/examples/fee_diff' < '$OUT/inputs.jsonl' > '$SCR/rust.jsonl'"; check $? "Rust run (--network none) exit 0"
box none 1g sh -c "'$SCR/leanmodel/.lake/build/bin/fee_model_eval' < '$OUT/inputs.jsonl' > '$SCR/lean.jsonl'"; check $? "Lean model run (--network none) exit 0"
cp "$SCR/rust.jsonl" "$OUT/rust.jsonl"; cp "$SCR/lean.jsonl" "$OUT/lean.jsonl"
python3 -I "$HERE/compare.py" "$OUT/inputs.jsonl" "$OUT/rust.jsonl" "$OUT/lean.jsonl" "$OUT/mismatches.jsonl" \
  "$OUT/none_edges.jsonl" | tee "$SCR/compare.log"
CRC=${PIPESTATUS[0]}
(cd "$OUT" && sha256sum inputs.jsonl rust.jsonl lean.jsonl mismatches.jsonl none_edges.jsonl && wc -l inputs.jsonl rust.jsonl lean.jsonl mismatches.jsonl none_edges.jsonl)
N=$(wc -l < "$OUT/inputs.jsonl")
[ "$N" -ge 5000 ] && grep -q "^inputs=$N families=17 schemes=4 " "$SCR/compare.log"; check $? "$N >= 5000 shared inputs covering 17 families x 4 schemes"
grep -qE "[\"']default[\"']: 68, [\"']edge[\"']: [1-9][0-9]*, [\"']random[\"']: $((68 * PER_PAIR))\}" "$SCR/compare.log"; check $? "default, boundary/overflow edge and seeded random rows all present"
[ "$CRC" -eq 0 ] && grep -q "^comparisons=$((3 * N)) mismatches=0$" "$SCR/compare.log" && [ ! -s "$OUT/mismatches.jsonl" ]
check $? "0 mismatches over $((3 * N)) comparisons (minimum_fee_v1, tx_proof_units_v1, canonical_state_bytes)"
grep -q "^NONE_EDGE fn=minimum_fee_v1 family=GovernanceQuorumBatch why='state_bytes>u64, model fee fits u64'" "$SCR/compare.log"
check $? "None-edge: GovernanceQuorumBatch fee is None while the model says 0 (documented in README/Controls.lean)"
grep -q "^NONE_EDGE fn=minimum_fee_v1 family=GovernanceRelayedBatch why='state_bytes>u64, model fee fits u64'" "$SCR/compare.log"
check $? "None-edge: GovernanceRelayedBatch fee is None while the model fee fits u64 (finding F1: README names only the quorum batch)"
python3 -I - "$OUT" <<'PY'
import json, sys
rows = [json.loads(l) for l in open(sys.argv[1] + "/none_edges.jsonl")]
for fam in ("GovernanceQuorumBatch", "GovernanceRelayedBatch"):
    r = [x for x in rows if x["fn"] == "minimum_fee_v1" and x["family"] == fam and x["why"].startswith("state")]
    m = min(r, key=lambda x: x["model"]) if r else None
    print(f"F1 {fam}: rows={len(r)}" + (f" e.g. id={m['id']} model_fee={m['model']} model_state_bytes={m['model_state_bytes']}" if m else ""))
PY

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
