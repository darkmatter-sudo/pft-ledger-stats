#!/usr/bin/env bash
# One binary x one storage backend through the REAL postfiat-node CLI, for the PR #618 review.
# Runs INSIDE a throwaway `--network none` rust:1.95.0-bookworm container:
#   /b/postfiat-node = the binary under test (read-only), /h = this folder (read-only),
#   /w = empty scratch dir. Fresh devnet keys made here, never published.
# Usage: scenario.sh <label base|head> <backend file|redb>
# Chain: `init` (3 validators, offline), then 7 transfer blocks via batch-transfer + apply-batch.
#   file = the default legacy JSON/JSONL filesystem store.
#   redb = after block 1, `storage-rebuild-transactional` builds the redb generation (the step
#          scripts/one-validator-off-local-check uses); blocks 2-7 and the real prune then write it.
# Cases (retention R = --retain-recent-blocks 1 --minimum-replay-window-blocks 1, tip 7, so the
# computed boundary is 6):
#   C1 boundary 0 on a never-pruned chain          handoff 1-2   plan + prune
#   C2 above retention: 7 > computed 6              handoff 1-7   plan + prune
#   C3 valid positive 2                             handoff 1-2   plan, then the REAL prune
#   C4 equal to the checkpoint (2)                  handoff 3-3   plan + prune
#   C5 below the checkpoint (1)                     handoff 3-3   plan + prune
#   C6 checkpoint + 1 (3)                           handoff 3-3   plan only
# Every call except C3's real prune is hashed before/after (manifest.py) and its logical store
# digest (logical.py: status commitments + history-status) is taken before/after.
#   diff=empty              byte-identical data dir
#   diff=redb-close-only    (redb only) every file except *.redb byte-identical, *.redb size
#                           unchanged, logical digest identical. redb 4.2.0 rewrites its allocator
#                           state table on every Database close (src/db.rs close_database), so ANY
#                           command that opens the store changes the .redb bytes; the R0 control
#                           shows a plain `status` does the same.
#   diff=CHANGED            anything else
# Rows go to /w/rows.tsv; manifests and digests to /w/manifests/.
# Afterwards the data dir is started with rpc-serve (loopback, inside the container) and asked
# for status and ledger over its socket (rpcq.py); the served tip must equal the tip read before
# the first refused call.
set -uo pipefail
LABEL=$1 BACKEND=$2
N=/b/postfiat-node; D=/w/data; M=/w/manifests
R=(--retain-recent-blocks 1 --minimum-replay-window-blocks 1)
FAILS=0
cd /w || exit 2
mkdir -p "$M"
printf 'label\tbackend\tcase\tcommand\tup_to\texit\tprune_allowed\teligible_block_count\trefusal_reasons\terror\tdiff\n' > rows.tsv
x() { { printf '$'; printf ' %q' "$@"; printf '\n'; } ; "$@"; rc=$?; echo "# exit=$rc"; return $rc; }
check() { local what=$1; shift
  if "$@"; then echo "CHECK ok   $what"; else echo "CHECK FAIL $what"; FAILS=$((FAILS + 1)); fi; }
status_field() { "$N" status --data-dir "$D" | python3 -I -c 'import json,sys; d=json.load(sys.stdin); print(eval(sys.argv[1]))' "$1"; }
transfer() { # transfer <i>
  "$N" batch-transfer --data-dir "$D" --key-file /w/faucet.json --to "pfprunereview${1}0000000000000000000" \
    --amount 1000000 --batch-file "/w/b$1.json" > "/w/b$1.out" 2> "/w/b$1.err" || { cat "/w/b$1.err"; return 1; }
  "$N" apply-batch --data-dir "$D" --batch-file "/w/b$1.json" > "/w/a$1.out" 2> "/w/a$1.err" || { cat "/w/a$1.err"; return 1; }
  python3 -I -c 'import json,sys; r=json.load(open(sys.argv[1])); r=r[0] if isinstance(r,list) else r; print("block", sys.argv[2], "accepted=%s" % r.get("accepted"))' "/w/a$1.out" "$1"
}
handoff() { # handoff <from> <to>
  "$N" history-archive-handoff-create --data-dir "$D" --from-height "$1" --to-height "$2" \
    --output "/w/handoff-$1-$2.json" > /dev/null 2> "/w/handoff-$1-$2.err" \
    || { cat "/w/handoff-$1-$2.err"; FAILS=$((FAILS + 1)); return 1; }
  echo "# handoff $1-$2 created: $(sha256sum "/w/handoff-$1-$2.json" | cut -c1-16)"
}
classify() { # classify <bytes-before> <bytes-after> <logical-before> <logical-after>
  if cmp -s "$1" "$2"; then echo empty; return; fi
  diff "$1" "$2" | sed 's/^/    /' >&2
  if [ "$BACKEND" = redb ] && cmp -s "$3" "$4" \
    && cmp -s <(sed -E 's/^[0-9a-f]{64}(  +[0-9]+  .*\.redb)$/redb-bytes\1/' "$1") \
              <(sed -E 's/^[0-9a-f]{64}(  +[0-9]+  .*\.redb)$/redb-bytes\1/' "$2"); then
    echo redb-close-only
  else
    echo CHANGED
  fi
}
call() { # call <case> <plan|prune> <up_to> <handoff-file> [nohash]
  local c=$1 cmd=$2 up=$3 hf=$4 sub rc before after diff=- pa=- el=- rr=- err=-
  [ "$cmd" = plan ] && sub=history-prune-plan || sub=history-prune
  if [ "${5:-}" != nohash ]; then
    before="$M/$c-$cmd-before.sha256"; python3 -I /h/manifest.py "$D" > "$before"
    python3 -I /h/logical.py "$N" "$D" > "$M/$c-$cmd-before.logical.json"
  fi
  echo "\$ postfiat-node $sub --data-dir data --up-to-height $up --archive-handoff-file $(basename "$hf") ${R[*]}"
  "$N" "$sub" --data-dir "$D" --up-to-height "$up" --archive-handoff-file "$hf" "${R[@]}" > "/w/$c-$cmd.out" 2> "/w/$c-$cmd.err"
  rc=$?
  echo "# exit=$rc"
  if [ "${5:-}" != nohash ]; then
    after="$M/$c-$cmd-after.sha256"; python3 -I /h/manifest.py "$D" > "$after"
    python3 -I /h/logical.py "$N" "$D" > "$M/$c-$cmd-after.logical.json"
    diff=$(classify "$before" "$after" "$M/$c-$cmd-before.logical.json" "$M/$c-$cmd-after.logical.json")
    echo "# data-dir manifest $(grep -vc '^dir ' "$after") files, before/after diff: $diff"
  fi
  if [ -s "/w/$c-$cmd.out" ]; then
    python3 -I - "/w/$c-$cmd.out" <<'EOF'
import json, sys
d = json.load(open(sys.argv[1]))
keys = ("requested_prune_up_to_height", "computed_prune_up_to_height", "effective_prune_up_to_height",
        "eligible_block_count", "prune_allowed", "refusal_reasons", "pruned", "pruned_block_count")
for k in keys:
    if k in d:
        print(f"  {k}: {json.dumps(d[k])}")
EOF
    IFS=$'\t' read -r pa el rr < <(python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); print(str(d.get("prune_allowed","-")).lower(), d.get("eligible_block_count","-"), json.dumps(d["refusal_reasons"]) if "refusal_reasons" in d else "-", sep="\t")' "/w/$c-$cmd.out")
  fi
  if [ -s "/w/$c-$cmd.err" ]; then
    err=$(grep -m1 '^error' "/w/$c-$cmd.err" || head -1 "/w/$c-$cmd.err"); echo "  stderr: $err"
  fi
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$LABEL" "$BACKEND" "$c" "$sub" "$up" "$rc" "$pa" "$el" "$rr" "$err" "$diff" >> rows.tsv
}

echo "# scenario $LABEL/$BACKEND start $(date -u +%FT%TZ)"
x "$N" init --data-dir "$D" --chain-id "pr618-review-$BACKEND" --node-id validator-0 --validators 3 \
  --faucet-key-output /w/faucet.json > /w/init.out || { echo "CHECK FAIL init"; exit 1; }
transfer 1 || FAILS=$((FAILS + 1))
if [ "$BACKEND" = redb ]; then
  tip=$(status_field 'd["block_tip_hash"]'); root=$(status_field 'd["state_root"]')
  echo "\$ postfiat-node storage-rebuild-transactional --offline-confirmed --data-dir data --output-dir data/transactional-generation-v1 --expected-tip <tip h1> --expected-state-root <root h1>"
  "$N" storage-rebuild-transactional --offline-confirmed --data-dir "$D" --output-dir "$D/transactional-generation-v1" \
    --expected-tip "$tip" --expected-state-root "$root" > /w/rebuild.out 2> /w/rebuild.err
  rc=$?; echo "# exit=$rc"; [ $rc = 0 ] || { cat /w/rebuild.err; FAILS=$((FAILS + 1)); }
fi
for i in 2 3 4 5 6 7; do transfer "$i" || FAILS=$((FAILS + 1)); done
echo "# status after 7 transfer blocks:"
"$N" status --data-dir "$D" > /w/status-pre.json
python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); s=d["storage"]; print("  block_height=%s tip=%s state_root=%s" % (d["block_height"], d["block_tip_hash"], d["state_root"][:24])); print("  storage backend=%s backend_version=%s generation=%s transactional_active=%s finalized_height=%s" % (s["backend"], s["backend_version"], s["generation"], s["transactional_active"], s["finalized_height"]))' /w/status-pre.json
TIP=$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["block_tip_hash"])' /w/status-pre.json)
H=$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["block_height"])' /w/status-pre.json)
B=$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["storage"]["backend"])' /w/status-pre.json)
check "tip height 7 after 7 transfer blocks" [ "$H" = 7 ]
if [ "$BACKEND" = redb ]; then check "status reports storage backend redb" [ "$B" = redb ]
else check "status reports storage backend filesystem" [ "$B" = filesystem ]; fi
redb_files=$(find "$D" -name '*.redb' | wc -l)
echo "# redb files in data dir: $redb_files"
if [ "$BACKEND" = redb ]; then check "redb store present" [ "$redb_files" -ge 1 ]
else check "no redb store (filesystem backend)" [ "$redb_files" = 0 ]; fi

echo "## R0 control: a plain read-only status call, hashed the same way"
python3 -I /h/manifest.py "$D" > "$M/R0-status-before.sha256"
python3 -I /h/logical.py "$N" "$D" > "$M/R0-status-before.logical.json"
x "$N" status --data-dir "$D" > /dev/null
python3 -I /h/manifest.py "$D" > "$M/R0-status-after.sha256"
python3 -I /h/logical.py "$N" "$D" > "$M/R0-status-after.logical.json"
r0=$(classify "$M/R0-status-before.sha256" "$M/R0-status-after.sha256" "$M/R0-status-before.logical.json" "$M/R0-status-after.logical.json")
echo "# R0 status before/after diff: $r0"
if [ "$BACKEND" = redb ]; then check "R0: status alone changes only the .redb bytes (redb close)" [ "$r0" = redb-close-only ]
else check "R0: status alone leaves the filesystem data dir byte-identical" [ "$r0" = empty ]; fi
echo "## cases"
handoff 1 2; handoff 1 7
call C1 plan 0 /w/handoff-1-2.json
call C1 prune 0 /w/handoff-1-2.json
call C2 plan 7 /w/handoff-1-7.json
call C2 prune 7 /w/handoff-1-7.json
call C3 plan 2 /w/handoff-1-2.json
if [ "$BACKEND" = redb ]; then echo "# redb sha256 before real prune: $(find "$D" -name '*.redb' -exec sha256sum {} + | cut -c1-16)"; fi
call C3 prune 2 /w/handoff-1-2.json nohash
if [ "$BACKEND" = redb ]; then echo "# redb sha256 after real prune:  $(find "$D" -name '*.redb' -exec sha256sum {} + | cut -c1-16)"; fi
"$N" history-status --data-dir "$D" > /w/hstatus.json 2>&1 && \
  python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); print("# history-status after real prune: current_height=%s receipt_count=%s block_log_verified=%s" % (d["current_height"], d["receipt_count"], d["block_log_verified"]))' /w/hstatus.json
python3 -I /h/logical.py "$N" "$D" > "$M/C3-prune-after.logical.json"
if cmp -s "$M/C3-plan-after.logical.json" "$M/C3-prune-after.logical.json"; then
  echo "CHECK FAIL logical digest control: the real prune did not change it"; FAILS=$((FAILS + 1))
else
  echo "CHECK ok   logical digest control: the real prune changed it"
  diff "$M/C3-plan-after.logical.json" "$M/C3-prune-after.logical.json" | sed 's/^/    /'
fi
handoff 3 3
call C4 plan 2 /w/handoff-3-3.json
call C4 prune 2 /w/handoff-3-3.json
call C5 plan 1 /w/handoff-3-3.json
call C5 prune 1 /w/handoff-3-3.json
call C6 plan 3 /w/handoff-3-3.json

echo "## post-refusal startup: rpc-serve on the same data dir, status + ledger over its socket"
"$N" status --data-dir "$D" > /w/status-post.json
python3 -I -c 'import json,sys; a=json.load(open(sys.argv[1])); b=json.load(open(sys.argv[2])); print("# offline status after all calls: block_height=%s tip=%s (same as before C1: %s)" % (b["block_height"], b["block_tip_hash"][:24], a["block_tip_hash"]==b["block_tip_hash"]))' /w/status-pre.json /w/status-post.json
PORT=27618
echo "\$ postfiat-node rpc-serve --unsafe-devnet-json-storage --data-dir data --bind-host 127.0.0.1 --port $PORT --max-requests 2 &"
"$N" rpc-serve --unsafe-devnet-json-storage --data-dir "$D" --bind-host 127.0.0.1 --port "$PORT" --max-requests 2 \
  --ready-file /w/rpc.ready.json > /w/rpc-serve.out 2> /w/rpc-serve.err &
spid=$!
for _ in $(seq 1 120); do [ -s /w/rpc.ready.json ] && break; kill -0 "$spid" 2>/dev/null || break; sleep 0.5; done
check "rpc-serve wrote its ready file" [ -s /w/rpc.ready.json ]
python3 -I /h/rpcq.py "$PORT" "$TIP" 7 > /w/rpcq.out 2>&1; rc=$?
cat /w/rpcq.out; echo "# rpcq exit=$rc"
check "served status + ledger at the pre-refusal tip (height 7)" [ $rc = 0 ]
wait "$spid"; rc=$?; echo "# rpc-serve exit=$rc after --max-requests 2"
grep -m3 -i '^error' /w/rpc-serve.err
echo "# scenario $LABEL/$BACKEND end $(date -u +%FT%TZ) fails=$FAILS"
exit $(( FAILS > 0 ))
