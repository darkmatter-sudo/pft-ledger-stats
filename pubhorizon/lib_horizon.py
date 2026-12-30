"""Shared helpers for pubhorizon/ (Python 3 stdlib only).

complete_ledgers is the server_info field that says which ledgers a server can serve. rippled-family
servers print it as comma-separated ranges or single indexes ("9250054-9341352", "5-9,12,20-30"), or the
literal string "empty" when they hold nothing. parse_segments() turns it into a sorted list of inclusive
(lo, hi) tuples; "", None and "empty" all mean no ledgers.
"""

import json
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

UA = "pft-ledger-stats-pubhorizon/1 (read-only audit; github.com/darkmatter-sudo/pft-ledger-stats)"
RETRY_HTTP = {429, 500, 502, 503, 504}
RETRY_RPC = {"tooBusy", "noNetwork", "internal"}


def utcnow():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_segments(text):
    """'a-b,c,d-e' -> [(a, b), (c, c), (d, e)] sorted; '', None, 'empty' -> []. ValueError if malformed."""
    if text is None:
        return []
    text = text.strip()
    if text in ("", "empty"):
        return []
    segs = []
    for part in text.split(","):
        part = part.strip()
        if not part:
            raise ValueError(f"empty range in {text!r}")
        if "-" in part:
            lo_s, hi_s = part.split("-", 1)
            lo, hi = int(lo_s), int(hi_s)
        else:
            lo = hi = int(part)
        if lo < 0 or hi < lo:
            raise ValueError(f"bad range {part!r} in {text!r}")
        segs.append((lo, hi))
    segs.sort()
    return segs


def floor_tip(segs):
    """Lowest and highest held ledger, or (None, None) when nothing is held."""
    if not segs:
        return None, None
    return segs[0][0], max(hi for _, hi in segs)


def held(ledger, segs):
    """True when `ledger` lies inside any segment (bounds inclusive)."""
    return any(lo <= ledger <= hi for lo, hi in segs)


def rpc(url, method, params, timeout=20, retries=5, backoff=2.0, sleep=time.sleep):
    """JSON-RPC POST with retry/backoff on transport errors, HTTP 429/5xx and result.status=="error"
    with a transient error code. Returns (result_or_None, attempts, errors) where errors lists one short
    string per failed attempt. A definite RPC error (e.g. lgrNotFound) is returned as the result."""
    body = json.dumps({"method": method, "params": [params]}).encode()
    errors = []
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(
                url, data=body, headers={"Content-Type": "application/json", "User-Agent": UA}
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                doc = json.loads(resp.read())
            result = doc.get("result")
            if not isinstance(result, dict):
                errors.append("no result object")
            elif result.get("status") == "error" and result.get("error") in RETRY_RPC:
                errors.append(f"rpc {result.get('error')}")
            else:
                return result, attempt, errors
        except urllib.error.HTTPError as e:
            errors.append(f"http {e.code}")
            if e.code not in RETRY_HTTP:
                return None, attempt, errors
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            errors.append(f"{type(e).__name__}: {str(e)[:120]}")
        if attempt < retries:
            sleep(backoff * 2 ** (attempt - 1))
    return None, retries, errors
