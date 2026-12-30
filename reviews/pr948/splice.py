#!/usr/bin/env python3
"""Copy named items (tests and helper fns) from the PR head version of a Rust file into the base version.

Usage: splice.py <base file> <head file> <out file> <mode: eof|mod> NAME [NAME ...]
       splice.py which <file> <line,line,...> NAME [NAME ...]   (print the NAMEs whose fn span holds a line,
         then UNMAPPED:<line> for each line outside every NAME)
  eof  insert new items at the end of the file (a test module file such as cobalt_v2/tests.rs)
  mod  insert new items before the final closing brace (an inline `mod tests { ... }` at the end of the file)
An item that already exists at base under the same name is replaced by the head version; others are inserted.
Attributes (#[test], #[tokio::test], ...) and line comments directly above the fn are carried with it.
Prints one line per name: REPLACED / ADDED. Exits 2 when a name is missing at head.
"""

import re
import sys


def skip_literal(s, i):
    """Return the index after a string/char/comment starting at s[i], or None if s[i] starts none."""
    c = s[i]
    if s.startswith("//", i):
        j = s.find("\n", i)
        return len(s) if j < 0 else j
    if s.startswith("/*", i):
        return s.index("*/", i + 2) + 2
    m = re.match(r'b?r(#*)"', s[i:])
    if m and (i == 0 or not (s[i - 1].isalnum() or s[i - 1] == "_")):
        end = '"' + m.group(1)
        return s.index(end, i + m.end()) + len(end)
    if c == '"' or s.startswith('b"', i):
        j = i + (2 if c == "b" else 1)
        while s[j] != '"':
            j += 2 if s[j] == "\\" else 1
        return j + 1
    if c == "'":
        if s[i + 1] == "\\":
            return s.index("'", i + 3) + 1
        if len(s) > i + 2 and s[i + 2] == "'":
            return i + 3
        return i + 1  # lifetime
    return None


def item_span(s, name):
    m = re.search(r"^([ \t]*)(?:pub(?:\([a-z]+\))? )?(?:async )?fn " + re.escape(name) + r"\b", s, re.M)
    if not m:
        return None
    start = m.start()
    # carry attributes and line comments directly above
    lines_before = s[:start].split("\n")[:-1]
    while lines_before and re.match(r"^\s*(#\[|//)", lines_before[-1]):
        start -= len(lines_before.pop()) + 1
    i = s.index("{", m.end())
    depth = 0
    while True:
        j = skip_literal(s, i)
        if j is not None:
            i = j
            continue
        if s[i] == "{":
            depth += 1
        elif s[i] == "}":
            depth -= 1
            if depth == 0:
                return start, i + 1
        i += 1


def which(path, lines, names):
    s = open(path).read()
    hit = set()
    covered = set()
    for name in names:
        span = item_span(s, name)
        if span is None:
            continue
        first = s.count("\n", 0, span[0]) + 1
        last = s.count("\n", 0, span[1]) + 1
        inside = {n for n in lines if first <= n <= last}
        if inside:
            hit.add(name)
            covered |= inside
    for name in names:
        if name in hit:
            print(name)
    for n in sorted(set(lines) - covered):
        print(f"UNMAPPED:{n}")
    return 0


def main():
    if len(sys.argv) >= 4 and sys.argv[1] == "which":
        return which(sys.argv[2], [int(x) for x in sys.argv[3].split(",") if x], sys.argv[4:])
    if len(sys.argv) < 6 or sys.argv[4] not in ("eof", "mod"):
        print(__doc__, file=sys.stderr)
        return 2
    base = open(sys.argv[1]).read()
    head = open(sys.argv[2]).read()
    mode = sys.argv[4]
    added = []
    for name in sys.argv[5:]:
        hs = item_span(head, name)
        if hs is None:
            print(f"MISSING-AT-HEAD {name}")
            return 2
        text = head[hs[0] : hs[1]]
        bs = item_span(base, name)
        if bs is not None:
            base = base[: bs[0]] + text + base[bs[1] :]
            print(f"REPLACED {name}")
        else:
            added.append(text)
            print(f"ADDED {name}")
    block = "".join("\n" + t + "\n" for t in added)
    if mode == "eof":
        base = base.rstrip("\n") + "\n" + block
    else:
        k = base.rstrip().rindex("}")
        base = base[:k].rstrip("\n") + "\n" + block + base[k:]
    open(sys.argv[3], "w").write(base)
    return 0


if __name__ == "__main__":
    sys.exit(main())
