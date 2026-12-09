#!/usr/bin/env python3
"""Ask a running `postfiat-node rpc-serve` for status and ledger over its socket (one
newline-terminated postfiat-local-rpc-v1 JSON request per connection, as rpc-probe sends)
and check both report the expected tip. Usage: rpcq.py <port> <expected-tip-hash> <height>"""

import json
import socket
import sys


def ask(port, method, params):
    request = {
        "version": "postfiat-local-rpc-v1",
        "id": f"pr618-{method}",
        "method": method,
        "params": params,
    }
    with socket.create_connection(("127.0.0.1", port), timeout=30) as sock:
        sock.sendall(json.dumps(request).encode() + b"\n")
        sock.shutdown(socket.SHUT_WR)
        data = b""
        while not data.endswith(b"\n"):
            chunk = sock.recv(65536)
            if not chunk:
                break
            data += chunk
    return json.loads(data)


def find(obj, key):
    if isinstance(obj, dict):
        if key in obj:
            return obj[key]
        for value in obj.values():
            hit = find(value, key)
            if hit is not None:
                return hit
    return None


def main():
    port, tip, height = int(sys.argv[1]), sys.argv[2], int(sys.argv[3])
    ok = True
    status = ask(port, "status", {})
    s_height, s_tip = find(status, "block_height"), find(status, "block_tip_hash")
    print(f"served status: ok={status.get('ok')} block_height={s_height} block_tip_hash={s_tip}")
    ok &= status.get("ok") is True and s_height == height and s_tip == tip
    ledger = ask(port, "ledger", {"limit": 1})
    l_index, l_hash = find(ledger, "ledger_index"), find(ledger, "ledger_hash")
    print(f"served ledger: ok={ledger.get('ok')} ledger_index={l_index} ledger_hash={l_hash}")
    ok &= ledger.get("ok") is True and l_index == height and l_hash == tip
    print("served tip matches pre-refusal tip:", ok)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
