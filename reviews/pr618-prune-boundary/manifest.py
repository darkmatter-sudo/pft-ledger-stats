#!/usr/bin/env python3
"""Recursive SHA-256 manifest of a data directory: one line per regular file,
`<sha256>  <size>  <relative path>`, sorted by path; symlinks and other non-regular
entries are listed with their type so a change in them shows up too."""

import hashlib
import os
import sys


def main():
    root = sys.argv[1]
    rows = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        rel_dir = os.path.relpath(dirpath, root)
        rows.append(f"{'dir':64}  {'-':>9}  {rel_dir}/")
        for name in sorted(filenames):
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, root)
            if os.path.islink(path) or not os.path.isfile(path):
                rows.append(f"{'non-regular':64}  {'-':>9}  {rel}")
                continue
            digest = hashlib.sha256()
            with open(path, "rb") as handle:
                for chunk in iter(lambda: handle.read(1 << 20), b""):
                    digest.update(chunk)
            rows.append(f"{digest.hexdigest()}  {os.path.getsize(path):>9}  {rel}")
    for row in sorted(rows, key=lambda r: r.split("  ")[-1]):
        print(row)


if __name__ == "__main__":
    main()
