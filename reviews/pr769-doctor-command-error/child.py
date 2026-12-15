"""Stub child process for harness.py: write two byte files to stdout and stderr, then exit.

Usage: python3 -I child.py <stdout-file> <stderr-file> <exit> <sleep-seconds>
  <exit> is an integer exit status, or "kill" to end with SIGKILL (returncode -9 in the parent).
"""

import os
import signal
import sys
import time

out, err, code, pause = sys.argv[1:5]
with open(out, "rb") as f:
    sys.stdout.buffer.write(f.read())
with open(err, "rb") as f:
    sys.stderr.buffer.write(f.read())
sys.stdout.flush()
sys.stderr.flush()
if float(pause) > 0:
    time.sleep(float(pause))
if code == "kill":
    os.kill(os.getpid(), signal.SIGKILL)
sys.exit(int(code))
