#!/usr/bin/env python3
"""Run a command, then print its exit code, wall time and the peak RSS of its largest descendant process.

Usage: peakmem_run.py CMD [ARG ...]   (exit code = the command's)
"""
import resource
import subprocess
import sys
import time

start = time.monotonic()
rc = subprocess.call(sys.argv[1:])
wall = time.monotonic() - start
peak_kib = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
print(f"PEAKMEM cmd={' '.join(sys.argv[1:])!r} rc={rc} wall_s={wall:.1f} peak_rss_mib={peak_kib / 1024:.0f}", flush=True)
sys.exit(rc)
