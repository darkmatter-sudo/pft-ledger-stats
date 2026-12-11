#!/usr/bin/env bash
# task_b0bb supplementary log 06: PR #618 head moved 95585e6 -> 8002d76 (main merged in). Read-only git checks.
set -u
cd "$1" || exit 2
OLD=95585e65a7ac66bee97a1cdccc902396844e668a
NEW=$(git rev-parse origin/pr618)
T=crates/node/src/tests/governance_history_manifest_tests.rs
x() { echo "\$ $*"; "$@"; echo "# rc=$?"; }
echo "# start $(date -u +%FT%TZ)"
echo "# old head $OLD"; echo "# new head $NEW"
x git log -1 --format='%H parents=%P committer=%cI %s' "$NEW"
MB_OLD=$(git merge-base "$OLD" "$(git rev-parse "$NEW^2")" ); MB_NEW=$(git merge-base "$NEW" "$NEW^2")
echo "# merge-base(old head, main@new^2) $MB_OLD"; echo "# merge-base(new head, new^2) $MB_NEW"
echo "## PR delta files (old) vs (new), relative to the main parent"
git diff --stat "$(git merge-base "$OLD" "$NEW^2")" "$OLD" | tail -1
git diff --stat "$NEW^2" "$NEW" | tail -1
echo "## history.rs delta identical?"
a=$(git diff "$(git merge-base "$OLD" "$NEW^2")" "$OLD" -- crates/node/src/history.rs | grep '^[+-]' | grep -v '^[+-][+-]' | sha256sum)
b=$(git diff "$NEW^2" "$NEW" -- crates/node/src/history.rs | grep '^[+-]' | grep -v '^[+-][+-]' | sha256sum)
echo "old $a"; echo "new $b"; [ "$a" = "$b" ] && echo "CHECK ok   history.rs +/- lines identical" || echo "CHECK FAIL history.rs delta differs"
echo "## test file delta identical?"
a=$(git diff "$(git merge-base "$OLD" "$NEW^2")" "$OLD" -- "$T" | grep '^[+-]' | grep -v '^[+-][+-]' | sha256sum)
b=$(git diff "$NEW^2" "$NEW" -- "$T" | grep '^[+-]' | grep -v '^[+-][+-]' | sha256sum)
echo "old $a"; echo "new $b"; [ "$a" = "$b" ] && echo "CHECK ok   test file +/- lines identical" || echo "CHECK FAIL test file delta differs"
echo "## range-diff"
x git range-diff "$(git merge-base "$OLD" "$NEW^2")..$OLD" "$NEW^2..$NEW" --no-color
echo "## both tests present at new head"
x git grep -n -e 'fn metrics_burned_fee_total_keeps_pruned_burns_after_history_prune' -e 'fn history_prune_plan_refuses_a_boundary_that_removes_no_block' "$NEW" -- "$T"
echo "# end $(date -u +%FT%TZ)"
