#!/usr/bin/env bash
# task_e654 verification: anonymous re-application of mutation M1 at the PR #659 merge commit, git diff --stat
set -uo pipefail
export TZ=UTC
PIN=9ca696c4b053f3952516b322ec334fd7ee8c268b
MERGE=134378772d7c3fbeac00d19799a1099af4ea8ce6
W=$(mktemp -d -p "$HOME/.cache"); chmod 755 "$W"; cd "$W" || exit 1
fails=0; x() { echo "\$ $*"; "$@"; rc=$?; echo "# exit=$rc"; [ $rc = 0 ] || fails=$((fails+1)); }
echo "# date $(date -u +%FT%TZ)"
x git -c credential.helper= clone -q https://github.com/darkmatter-sudo/pft-ledger-stats.git ev
x git -C ev checkout -q "$PIN"
x git -C ev rev-parse HEAD
x sha256sum ev/reviews/pr659-reveal-pruning/mutate.py
x grep -F "mutate.py" ev/reviews/pr659-reveal-pruning/SHA256SUMS
x git init -q l1v2
x git -C l1v2 -c credential.helper= fetch -q --depth 1 https://github.com/postfiatorg/postfiatl1v2.git "$MERGE"
x git -C l1v2 checkout -q FETCH_HEAD
x git -C l1v2 rev-parse HEAD
echo "\$ python3 -I mutate.py l1v2 revert-reveal-pruning"
python3 -I ev/reviews/pr659-reveal-pruning/mutate.py l1v2 revert-reveal-pruning; rc=$?; echo "# exit=$rc"; [ $rc = 0 ] || fails=$((fails+1))
x git -C l1v2 diff --stat
x git -C l1v2 diff --numstat
x git -C l1v2 status --short
echo "# upstream fastpay_pruning_tests.rs at $MERGE, panic sites of the two upstream M1 failures"
x sed -n '50,58p;232,240p' l1v2/crates/execution/src/fastpay_pruning_tests.rs
cd "$HOME" && rm -rf "$W"
echo "# m1-diffstat fails=$fails"
