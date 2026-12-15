"""Hand-written mutants of run_command() in scripts/testnet-validator-doctor at PR #769 head 58975ad2
(the lines the PR adds, L150-L153, plus the unchanged cap line L154).

Usage: python3 -I mutants.py list
       python3 -I mutants.py apply <doctor script> <id>   (rewrites the file in place)
Each mutant's old text must occur exactly once in the head file; apply exits 3 otherwise.
"""

import sys

SPLIT = '        before, usage_line, usage = message.rpartition("\\nusage:\\n")\n'
IF = "        if usage_line:\n"
KEEP = '            closing = [line for line in usage.splitlines() if line.startswith("error: ")]\n'
JOIN = '            message = "\\n".join([before.rstrip(), *closing])\n'
CAP = '        result["error"] = redact_text(message[-1000:] if message else "command failed")\n'

# id, old text, new text, note
MUTANTS = [
    ("M1", SPLIT, SPLIT.replace("rpartition", "partition"), "cut at the FIRST marker, not the last"),
    ("M2", SPLIT, SPLIT.replace('"\\nusage:\\n"', '"usage:\\n"'), "marker without the leading newline"),
    ("M3", KEEP, KEEP.replace('"error: "', '"error"'), "keep any line starting 'error' (error:x, errors:)"),
    (
        "M4",
        KEEP,
        KEEP.replace("line.startswith", "line.lstrip().startswith"),
        "keep indented error lines too",
    ),
    ("M5", KEEP, "            closing = []\n", "drop the closing error lines"),
    ("M6", JOIN, JOIN.replace("before.rstrip()", "before"), "no rstrip of the text before the marker"),
    (
        "M7",
        JOIN,
        JOIN.replace("[before.rstrip(), *closing]", "[*closing, before.rstrip()]"),
        "closing lines first",
    ),
    ("M8", CAP, CAP.replace("message[-1000:]", "message[:1000]"), "cap keeps the first 1000 characters"),
    ("M9", IF, "        if usage:\n", "test the remainder instead of the separator"),
    ("M10", KEEP, KEEP.replace("usage.splitlines()", 'usage.split("\\n")'), "split on \\n only"),
]
# M9 is NOT equivalent: with no marker rpartition returns ("", "", message), so `usage` is the whole
# message and the branch would run on every failure (it was listed as equivalent in dry run 1).
# M10: text=True already turns \r\n and \r into \n; the two differ only when a line holds \v \f
# \x1c-\x1e \x85 \u2028 or \u2029. No harness case does, so M10 is equivalent for these inputs.
EQUIVALENT = ("M10",)


def apply(path, mutant_id):
    _, old, new, _ = next(m for m in MUTANTS if m[0] == mutant_id)
    with open(path, encoding="utf-8") as f:
        text = f.read()
    count = text.count(old)
    if count != 1:
        print(f"{mutant_id}: old text occurs {count} times, expected 1", file=sys.stderr)
        sys.exit(3)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text.replace(old, new))


if __name__ == "__main__":
    if sys.argv[1] == "list":
        for mid, old, new, note in MUTANTS:
            eq = " [equivalent]" if mid in EQUIVALENT else ""
            print(f"{mid}\t{old.strip()}\t->\t{new.strip()}\t# {note}{eq}")
    else:
        apply(sys.argv[2], sys.argv[3])
