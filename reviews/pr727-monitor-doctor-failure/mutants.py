"""Hand-written mutants of scripts/testnet-monitor-snapshot at PR #727 head b9d77ce1: the hunk the PR adds
in main() (L898-L907) and the rpc_doctor_failed rule it relies on (L570-L571, unchanged).

Usage: python3 -I mutants.py list
       python3 -I mutants.py apply <monitor script> <id>   (rewrites the file in place)
Each mutant's old text must occur exactly once in the head file; apply exits 3 otherwise.
"""

import sys

UNLINK = "    doctor_report.unlink(missing_ok=True)\n"
EXCEPT = "    except RuntimeError:\n"
GUARD = "        if not doctor_report.is_file():\n            raise\n"
TRY = "    try:\n        run_local(command)\n" + EXCEPT + GUARD
RULE = '    if doctor.get("doctor_ok") is not True:\n'

# id, old text, new text, note
MUTANTS = [
    ("M1", UNLINK, "", "keep an earlier run's report (no unlink)"),
    ("M2", GUARD, "        pass\n", "never re-raise: a failure without a report reaches load_json"),
    ("M3", EXCEPT, "    except Exception:\n", "catch every exception, not only RuntimeError"),
    ("M4", TRY, "    run_local(command)\n", "drop the try/except (the base behaviour)"),
    (
        "M5",
        UNLINK + TRY,
        TRY + UNLINK,
        "unlink AFTER the doctor ran (deletes this run's report)",
    ),
    (
        "M6",
        GUARD,
        "        if not doctor_report.exists():\n            raise\n",
        "exists() instead of is_file()",
    ),
    (
        "M7",
        GUARD,
        "        if not doctor_report.is_file():\n            return 1\n",
        "return 1 quietly instead of raising",
    ),
    (
        "M8",
        RULE,
        '    if doctor.get("doctor_ok") is False:\n',
        "rpc_doctor_failed only for an explicit false",
    ),
    (
        "M9",
        UNLINK,
        "    if doctor_report.is_file():\n        doctor_report.unlink()\n",
        "unlink only regular files",
    ),
]
# M3: run_local raises only RuntimeError for a non-zero exit; any other exception from subprocess.run
# (doctor missing or not executable) is caught, then re-raised by the is_file() guard because the
# report was unlinked just before. Equivalent for every harness case.
# M6: exists() differs from is_file() only when a directory sits at the report path, and then head's
# unlink() fails with IsADirectoryError before the doctor starts (case f31), so the guard is never
# reached with a directory there unless the DOCTOR creates it (case f25): KILLABLE, not equivalent.
# M9 is NOT equivalent: a symlink to a file is_file() and is still unlinked, but a directory at the
# path is skipped instead of raising IsADirectoryError (case f31).
EQUIVALENT = ("M3",)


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
            flat = lambda s: " / ".join(x.strip() for x in s.splitlines()) or "(deleted)"  # noqa: E731
            print(f"{mid}\t{flat(old)}\t->\t{flat(new)}\t# {note}{eq}")
    else:
        apply(sys.argv[2], sys.argv[3])
