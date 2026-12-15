"""Rebuild the exact text postfiat-node's print_usage() writes to stderr, from the Rust source of a
pinned postfiatl1v2 tree (crates/node/src/main_parts/runtime_helpers.rs), without building the node.

print_usage() is one eprintln!(r#"usage: ... "#) whose raw string holds two format arguments,
{faucet_usage} and {transfer_usage}, bound to FAUCET_USAGE_LINE and TRANSFER_USAGE_LINES; each const
has a debug_assertions and a release variant. eprintln! adds one trailing newline.

Usage: python3 -I usage_from_source.py <tree> stats
       python3 -I usage_from_source.py <tree> write <out-dir>   (writes usage-debug.txt, usage-release.txt)
stats prints one JSON line per profile: bytes, lines, `usage:` lines, lines starting `error: `,
unindented lines, and sha256.
"""

import hashlib
import json
import re
import sys
from pathlib import Path

SRC = "crates/node/src/main_parts/runtime_helpers.rs"


def rust_str(body):
    """Decode a plain Rust string literal body: \\n, \\\\, \\" and the backslash-newline continuation."""
    body = re.sub(r"\\\n[ \t]*", "", body)  # line continuation also eats leading whitespace
    out, i = [], 0
    while i < len(body):
        c = body[i]
        if c == "\\":
            nxt = body[i + 1]
            out.append({"n": "\n", "\\": "\\", '"': '"', "t": "\t"}[nxt])
            i += 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


def consts(src, name):
    """Return {'debug': value, 'release': value} for a cfg-split &str const."""
    found = {}
    pat = re.compile(
        r"#\[cfg\((not\()?debug_assertions\)?\)\]\s*const " + name + r': &str = "((?:[^"\\]|\\.)*)";',
        re.S,
    )
    for m in pat.finditer(src):
        found["release" if m.group(1) else "debug"] = rust_str(m.group(2))
    if set(found) != {"debug", "release"}:
        raise SystemExit(f"{name}: expected a debug and a release variant, got {sorted(found)}")
    return found


def usage_texts(tree):
    src = (Path(tree) / SRC).read_text(encoding="utf-8")
    fn = src.index("fn print_usage()")
    start = src.index('r#"', fn) + 3
    end = src.index('"#', start)
    raw = src[start:end]
    if not raw.startswith("usage:\n"):
        raise SystemExit("print_usage raw string does not start with 'usage:\\n'")
    placeholders = sorted(set(re.findall(r"\{[a-z_]+\}", raw)))
    if placeholders != ["{faucet_usage}", "{transfer_usage}"]:
        raise SystemExit(f"unexpected format arguments {placeholders}")
    if "{{" in raw or "}}" in raw:
        raise SystemExit("escaped braces present; this rebuild does not handle them")
    faucet, transfer = consts(src, "FAUCET_USAGE_LINE"), consts(src, "TRANSFER_USAGE_LINES")
    out = {}
    for prof in ("debug", "release"):
        out[prof] = (
            raw.replace("{faucet_usage}", faucet[prof]).replace("{transfer_usage}", transfer[prof]) + "\n"
        )
    return out, src[:fn].count("\n") + 1


def stats(text):
    lines = text.splitlines()
    return {
        "bytes": len(text.encode("utf-8")),
        "lines": len(lines),
        "usage_lines": sum(1 for ln in lines if ln == "usage:"),
        "contains_newline_usage_newline": text.count("\nusage:\n"),
        "error_space_lines": sum(1 for ln in lines if ln.startswith("error: ")),
        "error_anywhere": sum(1 for ln in lines if "error:" in ln.lower()),
        "unindented_nonblank": [ln[:60] for ln in lines if ln and not ln.startswith(" ")],
        "blank_lines": sum(1 for ln in lines if not ln),
        "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
    }


if __name__ == "__main__":
    texts, line = usage_texts(sys.argv[1])
    if sys.argv[2] == "stats":
        for prof, text in texts.items():
            print(json.dumps({"profile": prof, "print_usage_line": line, **stats(text)}, sort_keys=True))
    elif sys.argv[2] == "write":
        for prof, text in texts.items():
            (Path(sys.argv[3]) / f"usage-{prof}.txt").write_text(text, encoding="utf-8")
    else:
        raise SystemExit("usage: usage_from_source.py <tree> stats|write <dir>")
