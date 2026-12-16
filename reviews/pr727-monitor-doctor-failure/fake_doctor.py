#!/usr/bin/env python3
"""Scripted stand-in for scripts/testnet-rpc-doctor (harness.py copies it into a tree as that path).

testnet-monitor-snapshot starts it as a real child process with the doctor's own argv. It appends
its argv to $FAKE_DOCTOR_CALLS and then does what the JSON spec in $FAKE_DOCTOR_SPEC says:
  report   null = write nothing; {"json": X} = write X as the doctor would; {"raw": "text"} = write
           text as-is; {"dir": true} = create a directory at the --output path
  stdout, stderr   text to print
  exit     exit code (default 0); "kill" = SIGKILL itself after the other steps
"""

import json
import os
import signal
import sys
from pathlib import Path


def main(argv: list[str]) -> int:
    spec = json.loads(Path(os.environ["FAKE_DOCTOR_SPEC"]).read_text(encoding="utf-8"))
    with open(os.environ["FAKE_DOCTOR_CALLS"], "a", encoding="utf-8") as calls:
        calls.write(json.dumps(argv) + "\n")
    output = Path(argv[argv.index("--output") + 1])
    report = spec.get("report")
    if report is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        if "json" in report:
            output.write_text(json.dumps(report["json"], indent=2, sort_keys=True) + "\n", encoding="utf-8")
        elif "raw" in report:
            output.write_text(report["raw"], encoding="utf-8")
        elif report.get("dir"):
            output.mkdir()
    sys.stdout.write(spec.get("stdout", ""))
    sys.stderr.write(spec.get("stderr", ""))
    sys.stdout.flush()
    sys.stderr.flush()
    code = spec.get("exit", 0)
    if code == "kill":
        os.kill(os.getpid(), signal.SIGKILL)
    return int(code)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
