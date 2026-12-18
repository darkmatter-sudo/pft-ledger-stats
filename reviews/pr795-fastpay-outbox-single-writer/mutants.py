#!/usr/bin/env python3
"""Mutants of wallet-proxy/fastpay-certificate-outbox.js at PR #795 head 37a55507.

Usage: mutants.py list                 -> "<id> <head line> <what>" per mutant
       mutants.py apply <id> <file>    -> rewrite <file> with that one mutant; prints the before/after line(s)
Each mutant is an exact head text that must occur exactly once (exit 3 otherwise). The runner restores the
file with git checkout after every mutant and checks its sha256 against the head blob.
"""
import sys

MUTANTS = [
    ("M01", "persist(): drop the lock check before every write",
     "    if (this.closed) throw new Error('FastPay certificate outbox is closed');\n    this.assertLockHeld();\n    const parent",
     "    if (this.closed) throw new Error('FastPay certificate outbox is closed');\n    const parent"),
    ("M02", "writeCheckpoint(): drop the lock check before the WAL checkpoint rename",
     "      this.assertLockHeld();\n      fs.renameSync(temp, this.filePath);",
     "      fs.renameSync(temp, this.filePath);"),
    ("M03", "staleLockContent(): drop the own-pid (container restart) takeover",
     "&& (owner.pid === process.pid || !processAlive(owner.pid))",
     "&& (!processAlive(owner.pid))"),
    ("M04", "staleLockContent(): invert the LOCK_STALE_MS age test",
     "if (Date.now() - stat.mtimeMs > LOCK_STALE_MS) return content;",
     "if (Date.now() - stat.mtimeMs < LOCK_STALE_MS) return content;"),
    ("M05", "staleLockContent(): drop the in-process heldLocks guard",
     "  if (heldLocks.has(content)) return null;\n",
     ""),
    ("M06", "close(): remove the lock file without checking it is still ours",
     "if (lockContent(this.lock.path) === this.lock.content) fs.rmSync(this.lock.path, { force: true });",
     "fs.rmSync(this.lock.path, { force: true });"),
    ("M07", "acquireLock(): open the lock with 'w' instead of exclusive 'wx'",
     "fd = fs.openSync(lockPath, 'wx', 0o600);",
     "fd = fs.openSync(lockPath, 'w', 0o600);"),
    ("M08", "assertLockHeld(): do not mark the outbox failed when the lock is lost",
     "    if (lockContent(this.lock.path) !== this.lock.content) {\n      this.failed = true;\n",
     "    if (lockContent(this.lock.path) !== this.lock.content) {\n"),
    ("M09", "processAlive(): treat EPERM (pid exists, other user) as dead",
     "return error.code === 'EPERM';",
     "return false;"),
    ("M10", "staleLockContent(): drop the same-host condition of the fast pid takeover",
     "if (owner?.schema === LOCK_SCHEMA && owner.host === os.hostname()\n",
     "if (owner?.schema === LOCK_SCHEMA\n"),
    ("M11", "removeStaleLock(): skip the re-check that the moved file is the lock judged stale",
     "    if (fs.readFileSync(aside, 'utf8') !== staleContent) {",
     "    if (false) {"),
    ("M12", "staleLockContent(): treat a non-JSON / still-being-written lock as stale",
     "try { owner = JSON.parse(content); } catch { /* a lock still being written is live */ }",
     "try { owner = JSON.parse(content); } catch { return content; }"),
]


def line_of(text, needle):
    return text[: text.index(needle)].count("\n") + 1


def main():
    if len(sys.argv) >= 2 and sys.argv[1] == "list":
        for mid, what, _old, _new in MUTANTS:
            print(f"{mid} {what}")
        return 0
    if len(sys.argv) != 4 or sys.argv[1] != "apply":
        print(__doc__, file=sys.stderr)
        return 2
    mid, path = sys.argv[2], sys.argv[3]
    found = [m for m in MUTANTS if m[0] == mid]
    if not found:
        print(f"unknown mutant {mid}", file=sys.stderr)
        return 2
    _mid, what, old, new = found[0]
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    count = text.count(old)
    if count != 1:
        print(f"MUTANT {mid} text occurs {count} times (want 1)", file=sys.stderr)
        return 3
    start = line_of(text, old)
    end = start + old.rstrip("\n").count("\n")
    print(f"MUTANT {mid} {what}: head L{start}" + (f"-L{end}" if end != start else ""))
    mutated = text.replace(old, new, 1)
    before = text.split("\n")
    after = mutated.split("\n")
    for i in range(start, end + 1):
        print(f"MUTANT {mid}   - L{i}: {before[i - 1]}")
    new_end = start + new.rstrip("\n").count("\n") if new else start - 1
    for i in range(start, new_end + 1):
        print(f"MUTANT {mid}   + L{i}: {after[i - 1]}")
    if not new:
        print(f"MUTANT {mid}   + (line removed)")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(mutated)
    return 0


if __name__ == "__main__":
    sys.exit(main())
