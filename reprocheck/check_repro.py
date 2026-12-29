#!/usr/bin/env python3
"""check_repro.py: offline reproducibility audit of every published REPORT.md in this repo.

Every tracked REPORT.md must have exactly one row in reprocheck/manifest.tsv:

  report  folder  class  cmd  output  inputs  reason

  class A  the report is rebuilt from committed inputs: the tracked code files (*.py, *.sh, *.toml) plus
           the row's `inputs` are copied into a fresh temp dir, `cmd` runs there (bash, cwd = temp root,
           network namespace removed with `unshare -rn` when available), and the file at `output` must be
           byte-identical (sha256 + cmp) to the committed report.
  class B  the report cannot be regenerated from committed data; `reason` must say exactly why, and `inputs`
           quotes the committed files its numbers come from.

`inputs` is a space-separated list of `path=sha256`; every listed file must be tracked and have that hash
(a changed, untracked or missing input is open). Rows that name an untracked/missing report are STALE,
tracked reports without a row are UNKNOWN. Writes a TSV and a Markdown status table, prints summary counts
and exits 1 when open > 0 (2 on usage/manifest errors). Stdlib only, no network.
"""

from __future__ import annotations

import argparse
import filecmp
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

HEADER = ["report", "folder", "class", "cmd", "output", "inputs", "reason"]
CODE_RE = re.compile(r"(\.py|\.sh|(^|/)(pyproject|ruff)\.toml)$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
# a class-B reason must be specific: at least this long and not a placeholder
MIN_REASON = 30
PLACEHOLDERS = {"-", "n/a", "na", "none", "todo", "tbd", "unknown", "not regenerable", "live data"}
OK_STATES = {"PASS", "B_OK"}


@dataclass
class Row:
    line: int
    report: str
    folder: str
    klass: str
    cmd: str
    output: str
    inputs: list[tuple[str, str]]
    reason: str


@dataclass
class Result:
    report: str
    klass: str
    status: str
    detail: str = ""
    want: str = ""
    got: str = ""
    secs: float = 0.0
    notes: list[str] = field(default_factory=list)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def tracked_files(root: Path) -> list[str]:
    out = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, check=True)
    return sorted(p for p in out.stdout.decode().split("\0") if p)


def tracked_reports(files: list[str]) -> list[str]:
    return [p for p in files if p == "REPORT.md" or p.endswith("/REPORT.md")]


def report_folder(report: str) -> str:
    """Analyzer folder of a report: its first path component, '.' for the root REPORT.md."""
    return report.split("/", 1)[0] if "/" in report else "."


def parse_manifest(path: Path) -> tuple[list[Row], list[str]]:
    rows: list[Row] = []
    errors: list[str] = []
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].split("\t") != HEADER:
        return [], [f"{path.name}:1: header must be {'<TAB>'.join(HEADER)}"]
    for n, raw in enumerate(lines[1:], start=2):
        if not raw.strip() or raw.startswith("#"):
            continue
        cols = raw.split("\t")
        if len(cols) != len(HEADER):
            errors.append(f"{path.name}:{n}: expected {len(HEADER)} tab-separated columns, got {len(cols)}")
            continue
        report, folder, klass, cmd, output, inputs_s, reason = (c.strip() for c in cols)
        inputs: list[tuple[str, str]] = []
        bad = False
        for item in inputs_s.split():
            p, sep, h = item.rpartition("=")
            if not sep or not p or not SHA_RE.match(h):
                errors.append(f"{path.name}:{n}: input '{item}' is not path=sha256")
                bad = True
            else:
                inputs.append((p, h))
        if klass not in ("A", "B"):
            errors.append(f"{path.name}:{n}: class must be A or B, got '{klass}'")
            bad = True
        if folder != report_folder(report):
            want = report_folder(report)
            errors.append(f"{path.name}:{n}: folder '{folder}' does not match report (want '{want}')")
            bad = True
        if not bad:
            rows.append(Row(n, report, folder, klass, cmd, output, inputs, reason))
    seen: dict[str, int] = {}
    for r in rows:
        if r.report in seen:
            first = seen[r.report]
            errors.append(f"{path.name}:{r.line}: duplicate row for {r.report} (first at line {first})")
        seen.setdefault(r.report, r.line)
    return rows, errors


def reason_ok(reason: str) -> bool:
    return len(reason) >= MIN_REASON and reason.strip().lower() not in PLACEHOLDERS


def check_inputs(root: Path, row: Row, res: Result, tracked: set[str]) -> bool:
    ok = True
    if not row.inputs:
        res.status, res.detail = "MISSING_INPUT", "no inputs listed"
        return False
    for p, want in row.inputs:
        f = root / p
        if not f.is_file():
            res.status, res.detail = "MISSING_INPUT", f"{p} not found"
            return False
        if p not in tracked:
            res.status, res.detail = "MISSING_INPUT", f"{p} exists but is not tracked (not a committed input)"
            return False
        got = sha256(f)
        if got != want:
            res.status, res.detail = "STALE_INPUT", f"{p} sha256 {got[:12]} != manifest {want[:12]}"
            ok = False
            break
    return ok


def net_prefix(no_net: str) -> list[str]:
    if no_net == "off":
        return []
    probe = None
    if shutil.which("unshare"):
        probe = subprocess.run(["unshare", "-rn", "true"], capture_output=True)
    if probe is not None and probe.returncode == 0:
        return ["unshare", "-rn"]
    if no_net == "require":
        raise SystemExit("check_repro: --no-net require but `unshare -rn` is not available")
    return []


def rebuild(root: Path, code: list[str], row: Row, res: Result, python: str, prefix: list[str],
            parent: Path, timeout: int, keep: bool) -> None:
    work = Path(tempfile.mkdtemp(prefix="reprocheck-", dir=parent))
    try:
        for p in sorted(set(code) | {p for p, _ in row.inputs}):
            dst = work / p
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / p, dst)
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(work),
            "TZ": "UTC",
            "LC_ALL": "C.UTF-8",
            "PYTHONHASHSEED": "0",
            "PYTHONDONTWRITEBYTECODE": "1",
            "MPLBACKEND": "Agg",
            "MPLCONFIGDIR": str(work / ".mpl"),
            "PY": python,
        }
        t0 = time.monotonic()
        try:
            proc = subprocess.run(prefix + ["bash", "-c", row.cmd], cwd=work, env=env, capture_output=True,
                                  timeout=timeout)
        except subprocess.TimeoutExpired:
            res.secs = time.monotonic() - t0
            res.status, res.detail = "BUILD_FAIL", f"timeout after {timeout}s"
            return
        res.secs = time.monotonic() - t0
        out = work / row.output
        if proc.returncode != 0:
            tail = (proc.stderr or proc.stdout).decode(errors="replace").strip().splitlines()[-1:] or [""]
            res.status, res.detail = "BUILD_FAIL", f"exit {proc.returncode}: {tail[0][:160]}"
            return
        if not out.is_file():
            res.status, res.detail = "BUILD_FAIL", f"cmd exit 0 but {row.output} was not written"
            return
        res.got = sha256(out)
        same = filecmp.cmp(out, root / row.report, shallow=False)
        if res.got == res.want and same:
            res.status, res.detail = "PASS", "byte-identical (sha256 + cmp)"
        else:
            a = (root / row.report).read_bytes().splitlines()
            b = out.read_bytes().splitlines()
            diffs = (i for i, (x, y) in enumerate(zip(a, b, strict=False)) if x != y)
            first = next(diffs, min(len(a), len(b)))
            res.status = "DRIFT"
            res.detail = f"first differing line {first + 1} (committed {len(a)} lines, rebuilt {len(b)})"
    finally:
        if not keep:
            shutil.rmtree(work, ignore_errors=True)


def audit(root: Path, manifest: Path, python: str, no_net: str, parent: Path, timeout: int,
          only: list[str], keep: bool) -> tuple[list[Result], list[str]]:
    files = tracked_files(root)
    tracked = set(files)
    reports = tracked_reports(files)
    code = [p for p in files if CODE_RE.search(p)]
    rows, errors = parse_manifest(manifest)
    if errors:
        return [], errors
    prefix = net_prefix(no_net)
    by_report = {r.report: r for r in rows}
    results: list[Result] = []
    for rep in reports:
        if rep not in by_report:
            results.append(Result(rep, "?", "UNKNOWN", "tracked REPORT.md has no manifest row"))
    for row in rows:
        if only and row.report not in only:
            continue
        committed = root / row.report
        res = Result(row.report, row.klass, "", want=sha256(committed) if committed.is_file() else "")
        if row.report not in tracked or not committed.is_file():
            res.status, res.detail = "STALE", f"manifest line {row.line}: report is not a tracked file"
        elif row.klass == "B":
            if not reason_ok(row.reason):
                res.status, res.detail = "NO_REASON", "class B needs a specific reason"
            elif check_inputs(root, row, res, tracked):
                res.status, res.detail = "B_OK", row.reason
        elif not row.cmd or not row.output or row.output == "-":
            res.status, res.detail = "BAD_ROW", "class A needs cmd and output"
        elif check_inputs(root, row, res, tracked):
            rebuild(root, code, row, res, python, prefix, parent, timeout, keep)
        results.append(res)
    results.sort(key=lambda r: r.report)
    return results, []


def write_tsv(path: Path, results: list[Result]) -> None:
    lines = ["report\tclass\tstatus\tcommitted_sha256\trebuilt_sha256\tseconds\tdetail"]
    for r in results:
        lines.append("\t".join([r.report, r.klass, r.status, r.want or "-", r.got or "-", f"{r.secs:.1f}",
                                r.detail.replace("\t", " ")]))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def md_escape(s: str) -> str:
    return s.replace("|", "\\|")


def write_md(path: Path, results: list[Result], counts: dict[str, int]) -> None:
    out = ["# reprocheck status", "", summary_line(counts), "",
           "| report | class | status | committed sha256 | detail |", "|---|---|---|---|---|"]
    for r in results:
        short = (r.want or "-")[:16]
        out.append(f"| `{r.report}` | {r.klass} | {r.status} | `{short}` | {md_escape(r.detail)} |")
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def tally(results: list[Result]) -> dict[str, int]:
    c = {"reports": len(results), "A_pass": 0, "B_ok": 0, "open": 0}
    for r in results:
        if r.status == "PASS":
            c["A_pass"] += 1
        elif r.status == "B_OK":
            c["B_ok"] += 1
        else:
            c["open"] += 1
            c[r.status] = c.get(r.status, 0) + 1
    return c


def summary_line(c: dict[str, int]) -> str:
    fixed = ("reports", "A_pass", "B_ok", "open")
    extra = " ".join(f"{k}={v}" for k, v in sorted(c.items()) if k not in fixed)
    return (f"SUMMARY reports={c['reports']} A_pass={c['A_pass']} B_ok={c['B_ok']} open={c['open']}"
            + (f" ({extra})" if extra else ""))


def resolve_python(spec: str, cwd: Path) -> tuple[str, str]:
    """(absolute interpreter path, "") or ("", error) for --python.

    `cmd` runs with cwd = a temp rebuild dir, so a relative path such as .venv/bin/python must be made
    absolute against the directory check_repro was started from, or every class-A rebuild fails with exit
    127. A bare name (python3) is looked up on PATH. Symlinks are kept: a venv's bin/python is a symlink and
    resolving it would drop the venv's site-packages.
    """
    if os.sep in spec or (os.altsep and os.altsep in spec):
        path = os.path.normpath(os.path.join(cwd, spec))
        if not os.path.exists(path):
            return "", f"--python {spec}: no such file ({path})"
        if not os.path.isfile(path) or not os.access(path, os.X_OK):
            return "", f"--python {spec}: not an executable file ({path})"
        return path, ""
    found = shutil.which(spec)
    if not found:
        return "", f"--python {spec}: not found on PATH"
    return os.path.abspath(found), ""


def main(argv: list[str] | None = None) -> int:
    here = Path(__file__).resolve().parent
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, default=here.parent, help="repo root (default: ..)")
    ap.add_argument("--manifest", type=Path, default=None, help="default: <root>/reprocheck/manifest.tsv")
    ap.add_argument("--python", default=sys.executable,
                    help="interpreter exported to cmd as $PY; a relative path is resolved against the "
                         "current directory, a bare name on PATH")
    ap.add_argument("--no-net", choices=["auto", "require", "off"], default="auto",
                    help="run cmd under `unshare -rn` (auto: when available)")
    ap.add_argument("--work-parent", type=Path, default=None,
                    help="parent of temp rebuild dirs (default ~/.cache; /tmp may be noexec)")
    ap.add_argument("--timeout", type=int, default=900, help="per-report rebuild timeout, seconds")
    ap.add_argument("--only", action="append", default=[], help="check only this report (repeatable)")
    ap.add_argument("--tsv", type=Path, help="write status TSV here")
    ap.add_argument("--md", type=Path, help="write Markdown status here")
    ap.add_argument("--keep", action="store_true", help="keep temp rebuild dirs (debugging)")
    a = ap.parse_args(argv)
    root = a.root.resolve()
    python, err = resolve_python(a.python, Path.cwd())
    if err:
        print(f"check_repro: {err}", file=sys.stderr)
        return 2
    manifest = a.manifest or root / "reprocheck" / "manifest.tsv"
    if not manifest.is_file():
        print(f"check_repro: manifest not found: {manifest.name}", file=sys.stderr)
        return 2
    parent = a.work_parent or Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    parent.mkdir(parents=True, exist_ok=True)
    results, errors = audit(root, manifest, python, a.no_net, parent, a.timeout, a.only, a.keep)
    if errors:
        for e in errors:
            print(f"MANIFEST ERROR {e}")
        return 2
    counts = tally(results)
    for r in results:
        print(f"{r.status:<13} {r.klass}  {r.report}  [{r.secs:.1f}s] {r.detail}")
    print(summary_line(counts))
    if a.tsv:
        write_tsv(a.tsv, results)
    if a.md:
        write_md(a.md, results, counts)
    return 1 if counts["open"] else 0


if __name__ == "__main__":
    sys.exit(main())
