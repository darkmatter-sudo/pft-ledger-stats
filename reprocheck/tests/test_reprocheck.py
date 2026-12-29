"""Synthetic-repo tests for reprocheck/check_repro.py (no network, no real reports)."""

import hashlib
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_repro  # noqa: E402

GEN = """import sys
from pathlib import Path
src, out = Path(sys.argv[1]), Path(sys.argv[2])
rows = [int(x) for x in src.read_text().split()]
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(f"# report\\n\\nrows={len(rows)} sum={sum(rows)}\\n")
"""
HEADER = "\t".join(check_repro.HEADER)
REASON = "inputs were live RPC answers that were never committed; only the raw log hashes below exist"


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def make_repo(tmp_path: Path, names=("alpha", "beta", "gamma")) -> Path:
    root = tmp_path / "repo"
    for i, n in enumerate(names):
        d = root / n
        (d / "data").mkdir(parents=True)
        (d / "gen.py").write_text(GEN)
        (d / "data" / "in.txt").write_text(" ".join(str(i * 10 + k) for k in range(5)) + "\n")
        subprocess.run([sys.executable, str(d / "gen.py"), str(d / "data" / "in.txt"), str(d / "REPORT.md")],
                       check=True)
    (root / "reprocheck").mkdir()
    git(root, "init", "-q")
    git(root, "add", "-A")
    return root


def a_row(root: Path, n: str) -> str:
    inp = f"{n}/data/in.txt"
    cmd = f'"$PY" {n}/gen.py {inp} out/{n}.md'
    return "\t".join([f"{n}/REPORT.md", n, "A", cmd, f"out/{n}.md", f"{inp}={sha(root / inp)}", "-"])


def write_manifest(root: Path, rows) -> Path:
    m = root / "reprocheck" / "manifest.tsv"
    m.write_text(HEADER + "\n" + "\n".join(rows) + "\n")
    return m


def run(root: Path, *extra: str) -> tuple[int, dict]:
    tsv = root.parent / "status.tsv"
    rc = check_repro.main(["--root", str(root), "--work-parent", str(root.parent), "--tsv", str(tsv), *extra])
    status = {}
    for line in tsv.read_text().splitlines()[1:]:
        cols = line.split("\t")
        status[cols[0]] = cols[2]
    return rc, status


def test_pass_all_class_a(tmp_path):
    root = make_repo(tmp_path)
    write_manifest(root, [a_row(root, n) for n in ("alpha", "beta", "gamma")])
    rc, st = run(root)
    assert rc == 0
    assert set(st.values()) == {"PASS"}


def test_byte_drift_is_open(tmp_path):
    root = make_repo(tmp_path)
    write_manifest(root, [a_row(root, n) for n in ("alpha", "beta", "gamma")])
    rep = root / "beta" / "REPORT.md"
    rep.write_text(rep.read_text() + "edited by hand\n")
    rc, st = run(root)
    assert rc == 1
    assert st == {"alpha/REPORT.md": "PASS", "beta/REPORT.md": "DRIFT", "gamma/REPORT.md": "PASS"}


def test_missing_input_is_open(tmp_path):
    root = make_repo(tmp_path)
    rows = [a_row(root, n) for n in ("alpha", "beta", "gamma")]
    write_manifest(root, rows)
    (root / "gamma" / "data" / "in.txt").unlink()
    rc, st = run(root)
    assert rc == 1
    assert st["gamma/REPORT.md"] == "MISSING_INPUT"
    assert st["alpha/REPORT.md"] == "PASS"


def test_untracked_input_is_missing(tmp_path):
    root = make_repo(tmp_path)
    git(root, "rm", "-q", "--cached", "beta/data/in.txt")  # still on disk, never committed
    write_manifest(root, [a_row(root, n) for n in ("alpha", "beta", "gamma")])
    rc, st = run(root)
    assert rc == 1
    assert st["beta/REPORT.md"] == "MISSING_INPUT"
    assert st["alpha/REPORT.md"] == st["gamma/REPORT.md"] == "PASS"


def test_changed_input_hash_is_stale_input(tmp_path):
    root = make_repo(tmp_path)
    write_manifest(root, [a_row(root, n) for n in ("alpha", "beta", "gamma")])
    (root / "alpha" / "data" / "in.txt").write_text("1 2 3\n")
    rc, st = run(root)
    assert rc == 1
    assert st["alpha/REPORT.md"] == "STALE_INPUT"


@pytest.mark.parametrize("reason", ["", "-", "n/a", "live data", "short reason"])
def test_class_b_missing_reason_is_open(tmp_path, reason):
    root = make_repo(tmp_path)
    inp = "gamma/data/in.txt"
    b = "\t".join(["gamma/REPORT.md", "gamma", "B", "collect + gen", "-", f"{inp}={sha(root / inp)}", reason])
    write_manifest(root, [a_row(root, "alpha"), a_row(root, "beta"), b])
    rc, st = run(root)
    assert rc == 1
    assert st["gamma/REPORT.md"] == "NO_REASON"


def test_class_b_with_reason_and_hashes_is_ok(tmp_path):
    root = make_repo(tmp_path)
    inp = "gamma/data/in.txt"
    b = "\t".join(["gamma/REPORT.md", "gamma", "B", "collect + gen", "-", f"{inp}={sha(root / inp)}", REASON])
    write_manifest(root, [a_row(root, "alpha"), a_row(root, "beta"), b])
    rc, st = run(root)
    assert rc == 0
    assert st["gamma/REPORT.md"] == "B_OK"


def test_stale_and_unknown_rows(tmp_path):
    root = make_repo(tmp_path)
    gen = f"alpha/gen.py={sha(root / 'alpha/gen.py')}"
    ghost = "\t".join(["ghost/REPORT.md", "ghost", "B", "x", "-", gen, REASON])
    write_manifest(root, [a_row(root, "alpha"), a_row(root, "beta"), ghost])  # no row for gamma
    rc, st = run(root)
    assert rc == 1
    assert st["ghost/REPORT.md"] == "STALE"
    assert st["gamma/REPORT.md"] == "UNKNOWN"
    assert st["alpha/REPORT.md"] == st["beta/REPORT.md"] == "PASS"


def test_untracked_report_row_is_stale(tmp_path):
    root = make_repo(tmp_path)
    git(root, "rm", "-q", "--cached", "beta/REPORT.md")  # file still on disk, but not published
    write_manifest(root, [a_row(root, n) for n in ("alpha", "beta", "gamma")])
    rc, st = run(root)
    assert rc == 1
    assert st["beta/REPORT.md"] == "STALE"


def test_unlisted_input_fails_build(tmp_path):
    """Only listed inputs reach the sandbox, so an incomplete input list cannot pass by accident."""
    root = make_repo(tmp_path)
    row = a_row(root, "alpha").split("\t")
    row[5] = f"alpha/gen.py={sha(root / 'alpha/gen.py')}"  # data/in.txt left out
    write_manifest(root, ["\t".join(row), a_row(root, "beta"), a_row(root, "gamma")])
    rc, st = run(root)
    assert rc == 1
    assert st["alpha/REPORT.md"] == "BUILD_FAIL"


def test_manifest_errors_exit_2(tmp_path, capsys):
    root = make_repo(tmp_path)
    bad_folder = a_row(root, "alpha").replace("\talpha\tA\t", "\tbeta\tA\t", 1)
    write_manifest(root, [bad_folder, a_row(root, "alpha").replace("\tA\t", "\tC\t", 1)])
    assert check_repro.main(["--root", str(root), "--work-parent", str(tmp_path)]) == 2
    out = capsys.readouterr().out
    assert "folder 'beta' does not match" in out
    assert "class must be A or B" in out


@pytest.mark.parametrize("victim", ["alpha", "beta", "gamma"])
def test_one_byte_mutation_flags_only_that_report(tmp_path, victim):
    root = make_repo(tmp_path)
    write_manifest(root, [a_row(root, n) for n in ("alpha", "beta", "gamma")])
    rep = root / victim / "REPORT.md"
    data = bytearray(rep.read_bytes())
    i = data.index(b"sum=") + 4
    data[i] = ord("9") if data[i] != ord("9") else ord("8")  # exactly one byte
    rep.write_bytes(bytes(data))
    rc, st = run(root)
    assert rc == 1
    assert st == {f"{n}/REPORT.md": ("DRIFT" if n == victim else "PASS") for n in ("alpha", "beta", "gamma")}


def test_markdown_and_summary(tmp_path, capsys):
    root = make_repo(tmp_path)
    inp = "gamma/data/in.txt"
    b = "\t".join(["gamma/REPORT.md", "gamma", "B", "collect + gen", "-", f"{inp}={sha(root / inp)}", REASON])
    write_manifest(root, [a_row(root, "alpha"), a_row(root, "beta"), b])
    md = tmp_path / "status.md"
    rc = check_repro.main(["--root", str(root), "--work-parent", str(tmp_path), "--md", str(md)])
    assert rc == 0
    assert "SUMMARY reports=3 A_pass=2 B_ok=1 open=0" in capsys.readouterr().out
    text = md.read_text()
    assert "| `gamma/REPORT.md` | B | B_OK |" in text
    assert text.count("| A | PASS |") == 2


def fake_venv(tmp_path: Path) -> Path:
    """tmp_path/venvx/bin/python: a symlink to this interpreter, like a venv's bin/python."""
    b = tmp_path / "venvx" / "bin"
    b.mkdir(parents=True)
    (b / "python").symlink_to(sys.executable)
    return b / "python"


def test_relative_python_is_resolved_against_cwd(tmp_path, monkeypatch):
    # regression: a relative --python reached cmd unchanged, and cmd runs in a temp dir -> BUILD_FAIL exit 127
    root = make_repo(tmp_path)
    write_manifest(root, [a_row(root, n) for n in ("alpha", "beta", "gamma")])
    fake_venv(tmp_path)
    monkeypatch.chdir(tmp_path)
    rc, st = run(root, "--python", "venvx/bin/python")
    assert rc == 0
    assert set(st.values()) == {"PASS"}


def test_resolve_python_keeps_venv_symlink(tmp_path):
    py = fake_venv(tmp_path)
    got, err = check_repro.resolve_python("venvx/bin/python", tmp_path)
    assert (got, err) == (str(py), "")  # absolute, symlink not followed (venv site-packages stay visible)
    got, err = check_repro.resolve_python("./venvx/../venvx/bin/python", tmp_path)
    assert (got, err) == (str(py), "")


def test_resolve_python_bare_name_uses_path(tmp_path, monkeypatch):
    py = fake_venv(tmp_path)
    monkeypatch.setenv("PATH", str(py.parent))
    assert check_repro.resolve_python("python", Path("/")) == (str(py), "")
    got, err = check_repro.resolve_python("no-such-python-xyz", tmp_path)
    assert got == "" and err == "--python no-such-python-xyz: not found on PATH"


@pytest.mark.parametrize("spec", ["missing/bin/python", "data.txt"])
def test_bad_python_path_is_a_usage_error(tmp_path, monkeypatch, capsys, spec):
    root = make_repo(tmp_path)
    write_manifest(root, [a_row(root, n) for n in ("alpha", "beta", "gamma")])
    (tmp_path / "data.txt").write_text("not a program\n")
    monkeypatch.chdir(tmp_path)
    rc = check_repro.main(["--root", str(root), "--work-parent", str(tmp_path), "--python", f"./{spec}"])
    err = capsys.readouterr().err
    assert rc == 2
    want = "no such file" if spec.startswith("missing") else "not an executable file"
    assert f"check_repro: --python ./{spec}: {want} ({tmp_path / spec})" in err
    assert not (tmp_path / "status.tsv").exists()
