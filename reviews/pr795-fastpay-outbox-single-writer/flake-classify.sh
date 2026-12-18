#!/usr/bin/env bash
# Derive the timing-flake retry list from per-file stress logs instead of a hand-picked list.
# Input lines (stress loop format): "<UTC time> <base|headfix> <test file> try <n> rc=<rc> <secs>s [first error line]"
# Rule: a file is retried in review-run.sh only if it failed at least once on BASE (the code before the PR)
# under the same stress. Files the PR changes are marked PR; their base and head versions differ, so both
# fail counts are printed for the reader to compare.
# Usage: flake-classify.sh <stress log>... ; prints a per-file table, then "TIMING_FLAKES=<list>".
set -euo pipefail
[ $# -ge 1 ] || { echo "usage: $0 <stress log>..." >&2; exit 2; }
PR_FILES=${PR_FILES-test_fastpay_certificate_outbox.js test_fastpay_committee_quorum.js test_fastpay_durable.js test_fastpay_outbox_single_writer.js test_fastpay_wal.js test_mutation_admission_queue.js test_proposer_routing.js}
awk -v pr=" $PR_FILES " '
  $2 ~ /^(base|headfix)$/ && $6 ~ /^rc=/ {
    f=$3; t=$2; rc=substr($6,4); files[f]=1; runs[f,t]++; if (rc != 0) fails[f,t]++
  }
  END {
    printf "%-48s %-3s %11s %11s\n", "file", "PR", "base fail", "head fail"
    n=asorti(files, s)
    for (i=1; i<=n; i++) {
      f=s[i]; b=fails[f,"base"]+0; h=fails[f,"headfix"]+0
      if (b == 0 && h == 0) continue
      printf "%-48s %-3s %5d/%-5d %5d/%-5d\n", f, (index(pr, " " f " ") ? "PR" : "-"), b, runs[f,"base"], h, runs[f,"headfix"]
      if (b > 0) list = list (list == "" ? "" : " ") f
    }
    printf "files=%d with_failures_listed_above\nTIMING_FLAKES=%s\n", n, list
  }' "$@"
