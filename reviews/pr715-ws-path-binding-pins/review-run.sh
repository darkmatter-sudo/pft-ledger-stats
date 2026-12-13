#!/usr/bin/env bash
# Post-merge verification of postfiatorg/postfiatl1v2 PR #715 on parent / merge / main.
# Usage: review-run.sh <postfiatl1v2 clone> <scratch dir>
#   <postfiatl1v2 clone>  any clone that has (or can fetch) the three pinned commits
#   <scratch dir>         new or empty dir for worktrees, mutant copies, npm cache and venv
# Tests run offline: node in node:22-bookworm-slim and Python in python:3.12-slim, both with
# --network none and the tree mounted read-only. Only `npm ci` (package-lock.json) and
# `pip install --require-hashes` (requirements-test.txt) use the network. The only servers
# started are the tree's own proxy-test-fixture on 127.0.0.1 inside the container.
# No live node, wallet, key, proxy or RPC is used.
# Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
set -uo pipefail
export TZ=UTC

PARENT=786cf95b4681b403a6a742390d1aa609478a198d
MERGE=2b5ab3c497a9f7193976f35ac0d2d899b438e1eb
PRHEAD=cdb4a779efc2e738eebfc5ef4313891c4a0c13cb
MAIN=95356afcc07af5f745e388700a3ac894e097b6f8   # postfiatorg/postfiatl1v2 main on 2026-12-13, after #725
NODE_IMG=node:22-bookworm-slim
PY_IMG=python:3.12-slim
HERE=$(cd "$(dirname "$0")" && pwd)

[ $# -eq 2 ] || { echo "usage: $0 <postfiatl1v2 clone> <scratch dir>" >&2; exit 2; }
for tool in git docker python3 sha256sum grep awk sed sort comm; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }
done
REPO=$(cd "$1" && pwd) || exit 2
mkdir -p "$2" && SCR=$(cd "$2" && pwd) || exit 2
if [ -n "$(ls -A "$SCR")" ]; then echo "scratch dir not empty: $SCR" >&2; exit 2; fi

fails=0
check() { # <0|1> <text>
  if [ "$1" -eq 0 ]; then echo "CHECK ok   $2"; else echo "CHECK FAIL $2"; fails=$((fails + 1)); fi
}
step() { echo; echo "## $*  ($(date -u +%FT%TZ))"; }
node_run() { # <tree dir> <cmd...> : offline node, tree read-only at /src, 300 s limit
  local tree=$1; shift
  timeout 300 docker run --rm --network none --tmpfs /tmp --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -v "$tree:/src:ro" -v "$HERE/tests:/adv:ro" -w /src "$NODE_IMG" "$@"
}
py_run() { # <tree dir> <cmd...> : offline python with the pinned venv, tree read-only at /src
  local tree=$1; shift
  timeout 600 docker run --rm --network none --tmpfs /tmp --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -e PYTHONDONTWRITEBYTECODE=1 -v "$SCR/venv:/venv:ro" -v "$tree:/src:ro" -v "$HERE/tests:/adv:ro" \
    -w /src "$PY_IMG" "$@"
}
live_nodes() { # read-only: name, state, start time of local postfiatd containers (no exec)
  docker ps -a --filter name=postfiatd --format '{{.Names}}' | sort | while read -r c; do
    docker inspect -f '{{.Name}} {{.State.Status}} {{.State.StartedAt}}' "$c"
  done
}
fail_ids() { grep -E '^CASE .* -> FAIL$' "$1" | awk '{print $2}' | sort | tr '\n' ' ' | sed 's/ $//'; }
# Expected parent RED sets: exactly the cases whose claim PR #715 introduced.
RED_WS="F04 F05 P04 P05 P06 P07 P08 P10 P11"
RED_JS="B1 B2 C1 D7 E3 F0 F2 F3 KP1 KS1 X1 X2"
RED_PY="B1 B2 C1 D7 E3 F0 F2 F3 KP1 KS1"
adversarial() { # <tree dir> <label> : run the three out-of-tree suites, outputs in $SCR/adv-<label>-*.out
  local tree=$1 label=$2
  node_run "$tree" node /adv/ws_paths.js /src/wallet-proxy > "$SCR/adv-$label-ws.out" 2>&1; rc_ws=$?
  node_run "$tree" node /adv/binding_cek_xwing.js /src/wallet-proxy > "$SCR/adv-$label-js.out" 2>&1; rc_js=$?
  py_run "$tree" /venv/py/bin/python -I /adv/binding_cek_py.py /src/python > "$SCR/adv-$label-py.out" 2>&1; rc_py=$?
  for s in ws js py; do sed "s#^#$label $s #" "$SCR/adv-$label-$s.out"; done
  echo "ADV $label ws_exit=$rc_ws js_exit=$rc_js py_exit=$rc_py"
}

step "1. guard, pins"
echo "# live node containers (before): read-only docker inspect"
BEFORE=$(live_nodes); echo "${BEFORE:-<none>}"
git -C "$REPO" fetch -q origin main 2>/dev/null || true
echo "parent=$PARENT merge=$MERGE pr_head=$PRHEAD main(pinned)=$MAIN origin/main(now)=$(git -C "$REPO" rev-parse origin/main 2>/dev/null)"
for c in "$PARENT" "$MERGE" "$PRHEAD" "$MAIN"; do
  git -C "$REPO" cat-file -e "$c^{commit}" 2>/dev/null; check $? "commit $c present"
done
[ "$(git -C "$REPO" rev-parse "$MERGE^1")" = "$PARENT" ] && [ "$(git -C "$REPO" rev-parse "$MERGE^2")" = "$PRHEAD" ]
check $? "merge $MERGE parents = $PARENT (first) + $PRHEAD (PR head)"
git -C "$REPO" merge-base --is-ancestor "$MERGE" "$MAIN"; check $? "merge is an ancestor of main $MAIN"
git -C "$REPO" log -1 --date=iso-strict-local --format='merge: %H %cd %s' "$MERGE"
git -C "$REPO" log -1 --date=iso-strict-local --format='main:  %H %cd %s' "$MAIN"
echo "# commits merge..main touching the claim files (PR #725 = server.js rewrite)"
git -C "$REPO" log --date=iso-strict-local --format='%h %cd %s' "$MERGE..$MAIN" -- wallet-proxy/server.js wallet-proxy/message-protocol.js python/postfiat_rpc/message_protocol.py
git -C "$REPO" diff --stat "$PARENT" "$MERGE"
for t in parent:$PARENT merge:$MERGE main:$MAIN; do
  git -C "$REPO" worktree add -q --detach "$SCR/${t%%:*}" "${t#*:}" || exit 2
done

step "2. claim table (claims.sh) and order checks"
"$HERE/claims.sh" "$SCR/parent" "$SCR/merge" "$SCR/main" | tee "$SCR/claims.out"
check "${PIPESTATUS[0]}" "claims.sh ran"
grep -q '^CLAIMS rows=27 parent_present=3 merge_present=27 main_present=27$' "$SCR/claims.out"
check $? "every claim row found on merge and main; parent has only the 3 pre-existing rows"
for t in merge main; do
  f="$SCR/$t/wallet-proxy/server.js"
  up=$(grep -n "^server.on('upgrade'" "$f" | cut -d: -f1)
  pth=$(grep -nF "WS_UPGRADE_PATHS.has(req.url.split('?', 1)[0])" "$f" | cut -d: -f1)
  org=$(awk -v s="$up" 'NR>s && /websocketOriginAllowed\(req\)/ {print NR; exit}' "$f")
  cap=$(awk -v s="$up" 'NR>s && /429/ {print NR; exit}' "$f")
  hs=$(awk -v s="$up" 'NR>s && /handleUpgrade\(/ {print NR; exit}' "$f")
  echo "$t server.js upgrade handler L$up: path check L$pth < origin L$org < first 429 L$cap < handleUpgrade L$hs"
  [ "$up" -lt "$pth" ] && [ "$pth" -lt "$org" ] && [ "$org" -lt "$cap" ] && [ "$cap" -lt "$hs" ]
  check $? "$t: raw path check is the first gate of the upgrade handler (before origin, caps, handshake)"
  j="$SCR/$t/wallet-proxy/message-protocol.js"
  sig=$(grep -nF "throw new MessageProtocolError('MessageKeyBinding ML-DSA-65 signature invalid');" "$j" | cut -d: -f1)
  pin=$(grep -nF "bindingPins.set(scope" "$j" | cut -d: -f1)
  p="$SCR/$t/python/postfiat_rpc/message_protocol.py"
  psig=$(grep -nF 'raise MessageProtocolError("MessageKeyBinding ML-DSA-65 signature invalid")' "$p" | cut -d: -f1)
  ppin=$(grep -nF 'pins[scope] = (binding.key_epoch, digest)' "$p" | cut -d: -f1)
  echo "$t pin after signature: JS sig L$sig < set L$pin; Py sig L$psig < set L$ppin"
  [ "$sig" -lt "$pin" ] && [ "$psig" -lt "$ppin" ]; check $? "$t: pins advance only after the signature check (JS and Python)"
done

step "3. dependencies (network): npm ci per tree, pinned Python venv"
mkdir -p "$SCR/npm-cache" "$SCR/venv"
for t in parent merge main; do
  sha256sum "$SCR/$t/wallet-proxy/package-lock.json" "$SCR/$t/requirements-test.txt" | sed "s#$SCR/##"
  docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp -e npm_config_cache=/npmcache \
    -v "$SCR/npm-cache:/npmcache" -v "$SCR/$t/wallet-proxy:/wp" -w /wp "$NODE_IMG" \
    npm ci --ignore-scripts --no-audit --no-fund --loglevel=error >/dev/null 2>&1
  check $? "$t: npm ci"
done
echo "# requirements-test.txt merge -> main (package lines):"
diff <(grep -E '^[a-z]' "$SCR/merge/requirements-test.txt") <(grep -E '^[a-z]' "$SCR/main/requirements-test.txt")
docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp -v "$SCR/venv:/venv" \
  -v "$SCR/main/requirements-test.txt:/req.txt:ro" "$PY_IMG" \
  sh -c 'python -m venv /venv/py && /venv/py/bin/pip install -q --disable-pip-version-check --no-cache-dir --require-hashes -r /req.txt' >/dev/null 2>&1
check $? "venv: pip install --require-hashes -r main/requirements-test.txt (used for all three trees)"
py_run "$SCR/main" /venv/py/bin/python -c 'import sys, pytest, Crypto, dilithium_py; print("python", sys.version.split()[0], "pytest", pytest.__version__, "pycryptodome", Crypto.__version__)'
docker run --rm "$NODE_IMG" node --version

step "4. focused checks named by the card, offline, on merge and main"
for t in merge main; do
  node_run "$SCR/$t" node --test wallet-proxy/test_message_protocol.js wallet-proxy/test_p0_crash_and_resource_caps.js > "$SCR/focus-$t-node.out" 2>&1; rc=$?
  grep -E '^(ok|not ok) |^# (tests|pass|fail|cancelled|skipped) ' "$SCR/focus-$t-node.out" | sed "s#^#$t node: #"
  grep -E '^# *PASS |^# test_message_protocol:' "$SCR/focus-$t-node.out" | sed "s#^#$t node: #"
  np=$(awk '/^# pass /{print $3}' "$SCR/focus-$t-node.out"); nf=$(awk '/^# fail /{print $3}' "$SCR/focus-$t-node.out")
  echo "FOCUS $t node_test exit=$rc files_pass=$np files_fail=$nf"
  [ "$rc" -eq 0 ] && [ "$np" = 2 ] && [ "$nf" = 0 ]; check $? "$t: node --test (2 files) exit 0, 2 pass, 0 fail"
  py_run "$SCR/$t" sh -c 'PYTHONPATH=python /venv/py/bin/pytest -q -p no:cacheprovider python/tests/test_message_protocol*.py' > "$SCR/focus-$t-pytest.out" 2>&1; rc=$?
  tail -1 "$SCR/focus-$t-pytest.out" | sed "s#^#$t pytest: #"
  echo "FOCUS $t pytest exit=$rc $(tail -1 "$SCR/focus-$t-pytest.out")"
  [ "$rc" -eq 0 ] && tail -1 "$SCR/focus-$t-pytest.out" | grep -qE '^[0-9]+ passed' && ! tail -1 "$SCR/focus-$t-pytest.out" | grep -qE 'failed|error'
  check $? "$t: pytest test_message_protocol*.py exit 0, no failures"
  py_run "$SCR/$t" /venv/py/bin/python scripts/test-message-protocol-vectors.py > "$SCR/focus-$t-vectors.out" 2>&1; rc=$?
  tail -1 "$SCR/focus-$t-vectors.out" | sed "s#^#$t vectors: #"
  echo "FOCUS $t vectors exit=$rc"
  [ "$rc" -eq 0 ] && grep -q 'vectors PASSED' "$SCR/focus-$t-vectors.out"; check $? "$t: test-message-protocol-vectors.py exit 0, PASSED"
done

step "5. out-of-tree adversarial tests on parent (RED where new), merge and main (GREEN)"
sha256sum "$HERE"/tests/* | sed "s#$HERE/##"
for t in parent merge main; do
  adversarial "$SCR/$t" "$t"
  for s in ws:S01 js:CTRL1 py:CTRL1 js:KP0 js:KS0 py:KP0 py:KS0 js:X0 py:X0; do
    grep -q "^CASE ${s#*:} .* -> PASS$" "$SCR/adv-$t-${s%%:*}.out"; check $? "$t: control ${s%%:*} ${s#*:} PASS"
  done
  if [ "$t" = parent ]; then
    for s in "ws:$RED_WS" "js:$RED_JS" "py:$RED_PY"; do
      want=${s#*:}; got=$(fail_ids "$SCR/adv-$t-${s%%:*}.out")
      echo "parent ${s%%:*} FAIL set: [$got] expected [$want]"
      [ "$got" = "$want" ]; check $? "parent RED ${s%%:*}: fails exactly on the cases PR #715 introduced"
    done
    [ "$rc_ws" -eq 9 ] && [ "$rc_js" -eq 12 ] && [ "$rc_py" -eq 10 ]
    check $? "parent exit codes = failed expectations (assertions, not crashes): ws 9, js 12, py 10"
  else
    grep -q '^WSPATHS total=18 failed=0$' "$SCR/adv-$t-ws.out" && [ "$rc_ws" -eq 0 ]; check $? "$t GREEN ws paths 18/18"
    grep -q '^JSBINDING total=41 failed=0$' "$SCR/adv-$t-js.out" && [ "$rc_js" -eq 0 ]; check $? "$t GREEN JS binding/CEK/X-Wing 41/41"
    grep -q '^PYBINDING total=41 failed=0$' "$SCR/adv-$t-py.out" && [ "$rc_py" -eq 0 ]; check $? "$t GREEN Python binding/CEK 41/41"
  fi
done

step "6. mutation on main: four hand mutants in scratch copies, then clean re-verify"
python3 -B "$HERE/mutate.py" --check "$SCR/main"; check $? "every mutant's old text occurs exactly once on main"
for m in M1:wallet-proxy/server.js:ws:P11 M2:wallet-proxy/message-protocol.js:js:B1 \
         M3:python/postfiat_rpc/message_protocol.py:py:B1 M4:python/postfiat_rpc/message_protocol.py:py:KP1; do
  IFS=: read -r name file suite case_id <<<"$m"
  mut="$SCR/mut-$name"; sub=${file%%/*}
  # Python mutants also get scripts/ docs/ proto/: the tree's own test module reads them.
  if [ "$sub" = python ]; then subs="python scripts docs proto"; else subs=$sub; fi
  mkdir -p "$mut" && for d in $subs; do cp -a "$SCR/main/$d" "$mut/"; done
  python3 -B "$HERE/mutate.py" "$name" "$mut/$file"; check $? "$name applied to scratch copy"
  diff -u "$SCR/main/$file" "$mut/$file" | sed "s#$SCR/##g" | grep -E '^[-+]'
  case $suite in
    ws) node_run "$mut" node /adv/ws_paths.js /src/wallet-proxy > "$SCR/mut-$name.out" 2>&1; rc=$?
        node_run "$mut" node wallet-proxy/test_p0_crash_and_resource_caps.js > "$SCR/mut-$name-own.out" 2>&1; own=$? ;;
    js) node_run "$mut" node /adv/binding_cek_xwing.js /src/wallet-proxy > "$SCR/mut-$name.out" 2>&1; rc=$?
        node_run "$mut" node wallet-proxy/test_message_protocol.js > "$SCR/mut-$name-own.out" 2>&1; own=$? ;;
    py) py_run "$mut" /venv/py/bin/python -I /adv/binding_cek_py.py /src/python > "$SCR/mut-$name.out" 2>&1; rc=$?
        py_run "$mut" sh -c 'PYTHONPATH=python /venv/py/bin/pytest -q -p no:cacheprovider python/tests/test_message_protocol.py' > "$SCR/mut-$name-own.out" 2>&1; own=$? ;;
  esac
  grep -E '^CASE .* -> FAIL$|^(WSPATHS|JSBINDING|PYBINDING) ' "$SCR/mut-$name.out" | sed "s#^#$name #"
  echo "MUTANT $name out-of-tree exit=$rc; tree's own test exit=$own (informational)"
  [ "$rc" -ge 1 ] && [ "$rc" -le 100 ] && grep -q "^CASE $case_id .* -> FAIL$" "$SCR/mut-$name.out"
  check $? "$name killed by out-of-tree $suite suite ($case_id FAIL, exit $rc)"
  rm -rf "$mut"
done
git -C "$SCR/main" diff --quiet HEAD && [ -z "$(git -C "$SCR/main" status --porcelain --untracked-files=no)" ]
check $? "main worktree clean after mutants (git diff/status)"
for f in wallet-proxy/server.js wallet-proxy/message-protocol.js python/postfiat_rpc/message_protocol.py; do
  [ "$(git -C "$SCR/main" hash-object "$f")" = "$(git -C "$SCR/main" rev-parse "HEAD:$f")" ]; check $? "main $f blob == HEAD blob"
done
adversarial "$SCR/main" main-reverify >/dev/null
grep -h '^\(WSPATHS\|JSBINDING\|PYBINDING\) ' "$SCR"/adv-main-reverify-*.out | sed 's#^#main re-verify #'
[ "$rc_ws" -eq 0 ] && [ "$rc_js" -eq 0 ] && [ "$rc_py" -eq 0 ]; check $? "main re-verified clean after mutants: ws 18/18, JS 41/41, Python 41/41"

step "7. guard after"
AFTER=$(live_nodes); echo "${AFTER:-<none>}"
[ "$BEFORE" = "$AFTER" ]; check $? "live node containers unchanged (same state and start time)"
for t in parent merge main; do git -C "$REPO" worktree remove --force "$SCR/$t"; done
git -C "$REPO" worktree prune

echo
echo "RESULT fails=$fails"
[ "$fails" -eq 0 ]
