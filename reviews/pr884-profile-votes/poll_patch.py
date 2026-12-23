#!/usr/bin/env python3
"""Review-only patch of scripts/devnet-validator-profile-check (unchanged by PR #884, from #568).

At height 4 the rehearsal starts validator-5 and polls `verify-blocks` on its data dir until it holds 3 blocks. While
the node is still writing its first synced block, `verify-blocks` can fail on a half-written store (seen here:
"receipt ... appears 1 time(s) in receipts but 0 time(s) in blocks", "ordered batch journal length 1 does not match
checkpoint prefix 0 plus block count 0"), and the loop turns that into a fatal error before the 180 s deadline. This
patch retries such an error until the same deadline; nothing else changes.
Usage: poll_patch.py <tree> apply|check
"""
import sys
from pathlib import Path

OLD = '''            while (
                json.loads(run("verify-blocks", "--data-dir", dirs[5]))["block_count"]
                < 3
            ):
'''
NEW = '''            def synced_blocks():  # review patch: retry a half-written store until the deadline
                try:
                    return json.loads(run("verify-blocks", "--data-dir", dirs[5]))["block_count"]
                except RuntimeError as error:
                    print(f"review patch: verify-blocks not ready: {str(error)[:160]}", flush=True)
                    return -1

            while synced_blocks() < 3:
'''
path = Path(sys.argv[1]) / "scripts/devnet-validator-profile-check"
text = path.read_text()
if sys.argv[2] == "apply":
    assert text.count(OLD) == 1, "poll loop not found exactly once"
    path.write_text(text.replace(OLD, NEW))
    print("poll patch applied")
else:
    print("patched" if NEW in text else "unpatched")
