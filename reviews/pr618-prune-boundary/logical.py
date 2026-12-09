#!/usr/bin/env python3
"""Logical digest of a postfiat-node data dir through the node's own read commands:
`status` (tip, state root, storage commitments) and `history-status` (counts, verification).
Per-process I/O counters are left out. Usage: logical.py <postfiat-node> <data-dir>"""

import json
import subprocess
import sys

STATUS = ("block_height", "block_tip_hash", "state_root")
STORAGE = (
    "backend",
    "generation",
    "finalized_height",
    "finalized_block_hash",
    "finalized_state_root",
    "ordered_batch_count",
    "ordered_history_accumulator",
    "transactional_active",
)
HISTORY = (
    "current_height",
    "block_tip_hash",
    "receipt_count",
    "archived_batch_count",
    "ordered_batch_count",
    "block_log_verified",
    "partial_history_ready",
)


def run(node, *args):
    return json.loads(subprocess.run([node, *args], check=True, capture_output=True, text=True).stdout)


def main():
    node, data_dir = sys.argv[1:3]
    status = run(node, "status", "--data-dir", data_dir)
    history = run(node, "history-status", "--data-dir", data_dir)
    digest = {
        "status": {k: status.get(k) for k in STATUS},
        "storage": {k: (status.get("storage") or {}).get(k) for k in STORAGE},
        "history_status": {k: history.get(k) for k in HISTORY},
    }
    print(json.dumps(digest, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
