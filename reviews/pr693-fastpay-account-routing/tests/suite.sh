#!/bin/sh
# Runs every wallet-proxy/test_*.js of the tree at /src as its own process (same discovery, cwd
# and 120 s limit as the tree's run_tests.js, which stops at the first failure), so one failing
# file cannot hide the rest. Prints "FILE <name> rc=<rc> <secs>s" per file and
# "SUITE files=N pass=P fail=F". Exit 0 only if F=0.
cd /src || exit 2
n=0; p=0; f=0
for path_ in wallet-proxy/test_*.js; do
  t=${path_#wallet-proxy/}
  s=$(date +%s)
  timeout 120 node "wallet-proxy/$t" > "/tmp/$t.out" 2>&1; rc=$?
  echo "FILE $t rc=$rc $(( $(date +%s) - s ))s"
  n=$((n + 1)); if [ "$rc" -eq 0 ]; then p=$((p + 1)); else f=$((f + 1)); tail -3 "/tmp/$t.out" | sed "s#^#  $t: #"; fi
done
echo "SUITE files=$n pass=$p fail=$f"
[ "$f" -eq 0 ]
