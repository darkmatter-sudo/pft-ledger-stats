#!/usr/bin/env python3
"""runguard: keep root transient units from executing code a non-root user can change.

Two modes, stdlib only, read-only:

  static PATH...      scan shell scripts (directories: every *.sh below them, .git/.venv skipped; files:
                      any name) for `systemd-run` command lines that start a ROOT unit (no -p User=/--uid
                      other than root, not --user) whose program, or the script an interpreter runs, resolves
                      to a user-writable location ($HOME, ~, /home/, /tmp/, /var/tmp/, /dev/shm/, /run/user/),
                      to a relative path, or to something the scanner cannot resolve (fail closed).
                      Variables are resolved from the plain NAME=value assignments of the same file.
  live --path P ...   for each P (file or directory): P and every parent up to / must be a real directory
                      or file (no symlink), owned by a trusted uid (root) and without group/other write (a
                      sticky parent such as /tmp is allowed as a PARENT only); a directory P is walked and
                      every entry below it must pass the same test.

One line per finding (`FINDING <id> <where> <reason>`), then one `OK`/`FAIL` summary line.
Exit 0 clean, 1 findings, 2 usage or read error.
Test hook: --trusted-uid UID (repeatable) adds uids treated like root in live mode; the runners never pass it.
"""

import argparse
import os
import re
import stat
import sys

USER_DIRS = ("$HOME", "/home/", "/tmp/", "/var/tmp/", "/dev/shm/", "/run/user/")
INTERPRETERS = {"bash", "sh", "dash", "zsh", "python", "python3", "perl", "env", "nice", "nohup"}
# systemd-run options that take the NEXT token as their value (the --opt=value form is one token)
OPT_WITH_VALUE = {
    "-p", "--property", "-u", "--unit", "-E", "--setenv", "--uid", "--gid", "-M", "--machine",
    "-H", "--host", "--description", "--slice", "--working-directory", "--nice", "--service-type",
    "--on-active", "--on-boot", "--on-startup", "--on-unit-active", "--on-unit-inactive",
    "--on-calendar", "--timer-property", "--path-property", "--socket-property", "--expand-environment",
}  # fmt: skip
ASSIGN = re.compile(r"^\s*(?:export\s+|local\s+|readonly\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$")
VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::?-([^}]*))?\}|\$([A-Za-z_][A-Za-z0-9_]*)")
SUBST = re.compile(r"\$\([^()]*\)")


def logical_lines(text):
    """(first line number, joined line) with backslash continuations joined."""
    out, buf, start = [], "", 0
    for n, line in enumerate(text.splitlines(), 1):
        if not buf:
            start = n
        if line.endswith("\\"):
            buf += line[:-1] + " "
            continue
        out.append((start, buf + line))
        buf = ""
    if buf:
        out.append((start, buf))
    return out


def unquote(v):
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        return v[1:-1]
    return v.split()[0] if v.split() else ""


def assignments(lines):
    """NAME -> list of assigned values (${NAME:-default} reads as its default)."""
    env = {}
    for _, line in lines:
        m = ASSIGN.match(line)
        if not m:
            continue
        name, val = m.group(1), unquote(m.group(2))
        if re.match(r"\$\{?[0-9@*#]", val):
            continue  # positional parameter: left unresolved ($N)
        d = re.fullmatch(r"\$\{" + name + r":?-(.*)\}", val)
        if d:
            val = d.group(1)
        env.setdefault(name, [])
        if val not in env[name]:
            env[name].append(val)
    return env


def expand(word, env, depth=0):
    """All expansions of WORD; $HOME and ~ stay as the literal marker $HOME."""
    if word == "~" or word.startswith("~/"):
        word = "$HOME" + word[1:]
    if depth > 8:
        return [word]
    m = VAR.search(word)
    while m and (m.group(1) or m.group(3)) == "HOME":
        m = VAR.search(word, m.end())
    if not m:
        return [word]
    name = m.group(1) or m.group(3)
    vals = env.get(name)
    if not vals:
        if m.group(2) is not None:
            vals = [m.group(2)]
        else:
            return [word]  # unresolved: the caller flags it
    out = []
    for v in vals:
        for e in expand(word[: m.start()] + v + word[m.end() :], env, depth + 1):
            if e not in out:
                out.append(e)
    return out


def unit_command(line):
    """Tokens after `systemd-run` up to the end of the quoted/shell command, or None."""
    i = line.find("systemd-run")
    if i < 0 or line.lstrip().startswith("#"):
        return None
    rest = SUBST.sub("$SUBST", line[i + len("systemd-run") :])
    cut = re.search(r"[\"';|&]", rest)
    return (rest[: cut.start()] if cut else rest).split()


def parse_unit(tokens):
    """(runs_as_root, program, script) from systemd-run tokens."""
    user, i = None, 0
    while i < len(tokens) and tokens[i].startswith("-"):
        t = tokens[i]
        if t == "--":
            i += 1
            break
        if t == "--user":
            user = "--user"
        val = None
        if t in OPT_WITH_VALUE and i + 1 < len(tokens):
            val, i = tokens[i + 1], i + 1
        elif "=" in t:
            t, val = t.split("=", 1)
        if t in ("-p", "--property") and val and val.startswith("User="):
            user = val[5:]
        if t == "--uid":
            user = val
        i += 1
    root = user in (None, "", "root", "0")
    prog = tokens[i] if i < len(tokens) else None
    script = None
    if prog and os.path.basename(prog) in INTERPRETERS:
        for t in tokens[i + 1 :]:
            if t == "-c":
                break  # inline command: nothing on disk to check
            if t.startswith("-") or (os.path.basename(prog) == "env" and "=" in t):
                continue
            script = t
            break
    return root, prog, script


def classify(path):
    """None if PATH is acceptable for a root unit to execute, else (id, reason)."""
    for d in USER_DIRS:
        if path == d.rstrip("/") or path.startswith(d if d.endswith("/") else d + "/"):
            return "RG-EXEC-USERDIR", f"executes {path}: under {d.rstrip('/')}, writable by a non-root user"
    if "$" in path:
        # a run number etc. below a fixed directory two levels deep is left to the live check
        fixed = path[: path.index("$")].rsplit("/", 1)[0]
        if not (fixed.startswith("/") and fixed.count("/") >= 2 and ".." not in fixed):
            return "RG-EXEC-UNRESOLVED", f"cannot resolve {path} (fail closed)"
        return None
    if "/" in path and not path.startswith("/"):
        return "RG-EXEC-RELATIVE", f"executes relative path {path} (depends on the caller's cwd)"
    return None


def scan_file(fname, text):
    lines = logical_lines(text)
    env = assignments(lines)
    units, findings = 0, []
    for n, line in lines:
        tokens = unit_command(line)
        if tokens is None:
            continue
        units += 1
        root, prog, script = parse_unit(tokens)
        if not root:
            continue
        if prog is None:
            findings.append(("RG-EXEC-UNRESOLVED", f"{fname}:{n}", "systemd-run without a program"))
            continue
        for word in [w for w in (prog, script) if w]:
            for path in expand(word, env):
                c = classify(path)
                if c:
                    findings.append((c[0], f"{fname}:{n}", f"root unit {c[1]}"))
    return units, findings


def shell_files(path):
    if os.path.isfile(path):
        return [path]
    out = []
    for d, dirs, files in os.walk(path):
        dirs[:] = sorted(x for x in dirs if x not in (".git", ".venv", "__pycache__", ".ruff_cache"))
        out += [os.path.join(d, f) for f in sorted(files) if f.endswith(".sh")]
    return out


def cmd_static(paths):
    files = units = 0
    findings = []
    for p in paths:
        if not os.path.exists(p):
            print(f"runguard: no such path {p}", file=sys.stderr)
            return 2
        for f in shell_files(p):
            try:
                with open(f, encoding="utf-8", errors="replace") as fh:
                    text = fh.read()
            except OSError as e:
                print(f"runguard: {f}: {e.strerror}", file=sys.stderr)
                return 2
            files += 1
            u, fs = scan_file(os.path.normpath(f), text)
            units += u
            findings += fs
    for fid, where, reason in findings:
        print(f"FINDING {fid} {where} {reason}")
    verdict = "FAIL" if findings else "OK"
    print(f"{verdict} static: {files} file(s), {units} systemd-run line(s), {len(findings)} finding(s)")
    return 1 if findings else 0


def entry_issue(st, trusted, parent):
    mode = stat.S_IMODE(st.st_mode)
    if stat.S_ISLNK(st.st_mode):
        return "RG-LIVE-SYMLINK", "is a symlink"
    if st.st_uid not in trusted:
        return "RG-LIVE-OWNER", f"owned by uid {st.st_uid}"
    sticky_parent = parent and stat.S_ISDIR(st.st_mode) and mode & stat.S_ISVTX
    if mode & 0o022 and not sticky_parent:
        return "RG-LIVE-WRITABLE", f"group/other-writable (mode {mode:04o})"
    return None


def check_live(path, trusted):
    """(entries checked, findings) for PATH, its parents and, for a directory, everything below it."""
    p = os.path.normpath(os.path.abspath(path))
    try:
        top = os.lstat(p)
    except OSError as e:
        return 0, [("RG-LIVE-MISSING", p, e.strerror)]
    chain, d = [], os.path.dirname(p)
    while True:
        chain.append(d)
        if d == "/":
            break
        d = os.path.dirname(d)
    checked, findings = 0, []
    for i, e in enumerate([p] + chain):
        st = top if i == 0 else os.lstat(e)
        checked += 1
        r = entry_issue(st, trusted, parent=i > 0)
        if r:
            findings.append((r[0], e, r[1]))
    if stat.S_ISDIR(top.st_mode):
        for d, dirs, files in os.walk(p, followlinks=False):
            dirs.sort()
            for name in dirs + sorted(files):
                e = os.path.join(d, name)
                checked += 1
                r = entry_issue(os.lstat(e), trusted, parent=False)
                if r:
                    findings.append((r[0], e, r[1]))
    return checked, findings


def cmd_live(paths, trusted):
    total, bad = 0, []
    for p in paths:
        n, fs = check_live(p, trusted)
        total += n
        bad += fs
    for fid, where, reason in bad:
        print(f"FINDING {fid} {where} {reason}")
    verdict = "FAIL" if bad else "OK"
    print(
        f"{verdict} live: {len(paths)} path(s), {total} entr(y/ies) incl. parents checked "
        f"(owner uid in {sorted(trusted)}, no group/other write, no symlink), {len(bad)} finding(s)"
    )
    return 1 if bad else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="mode", required=True)
    s = sub.add_parser("static", help="scan shell scripts for root systemd-run lines")
    s.add_argument("paths", nargs="+")
    li = sub.add_parser("live", help="check ownership/permissions of deployed code")
    li.add_argument("--path", action="append", required=True)
    li.add_argument("--trusted-uid", type=int, action="append", default=[], help="test hook")
    a = ap.parse_args(argv)
    if a.mode == "static":
        return cmd_static(a.paths)
    return cmd_live(a.path, {0, *a.trusted_uid})


if __name__ == "__main__":
    sys.exit(main())
