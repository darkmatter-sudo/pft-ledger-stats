#!/usr/bin/env python3
"""Stand-in for target/debug/postfiat-rpc-sdk, used only when the REAL testnet-rpc-doctor runs.

The doctor calls it twice per SDK-validated method (testnet-rpc-doctor L258-L283, L313-L333 at the
pinned head):
  request --method M --id I --output P [...]   -> writes the same envelope as the doctor's own
                                                   raw_request (version, id, method, params {})
  validate-response --input P --expect-id I --expect-kind M --require-ok
                                                -> exit 0 only if P is a JSON object with that id,
                                                   the doctor's RPC version and ok == true
"""

import json
import sys
from pathlib import Path

RPC_VERSION = "postfiat-local-rpc-v1"


def flag(argv: list[str], name: str) -> str:
    return argv[argv.index(name) + 1]


def main(argv: list[str]) -> int:
    if argv[:1] == ["request"]:
        envelope = {
            "version": RPC_VERSION,
            "id": flag(argv, "--id"),
            "method": flag(argv, "--method"),
            "params": {},
        }
        Path(flag(argv, "--output")).write_text(
            json.dumps(envelope, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        return 0
    if argv[:1] == ["validate-response"]:
        try:
            response = json.loads(Path(flag(argv, "--input")).read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            print(f"stub sdk: unreadable response: {error}", file=sys.stderr)
            return 1
        good = (
            isinstance(response, dict)
            and response.get("version") == RPC_VERSION
            and response.get("id") == flag(argv, "--expect-id")
            and response.get("ok") is True
        )
        if not good:
            print("stub sdk: response failed validation", file=sys.stderr)
        return 0 if good else 1
    print(f"stub sdk: unsupported call {argv}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
