"""Tests for runguard/check_runguard.py: the old roundtime runner (main 1311bc7, line 83) is flagged, the
fixed runners and the whole repo pass, static fixtures give exact ids/reasons/line numbers, and the live
check is exercised on temp trees (owner, group/other write, symlinks, sticky parents, missing paths)."""

import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "runguard"))
import check_runguard as rg  # noqa: E402

CLI = os.path.join(ROOT, "runguard", "check_runguard.py")
OLD = os.path.join(ROOT, "tests", "fixtures", "runguard", "run_window_main_1311bc7.sh.txt")
OLD_SHA = "1311bc741b84b536e330fa1496bb5bec47ad7893"
ME = os.getuid()
TMP_ROOT = "/nonexistent"
HOMEDIR = "/".join(("", "home", "op"))  # built, so the leak scanner does not read it as a real home path


def run(*args, cwd=ROOT):
    p = subprocess.run(
        [sys.executable, "-I", CLI, *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        timeout=60,
    )
    return p.returncode, p.stdout.splitlines(), p.stderr


def scan(text, name="t.sh"):
    return rg.scan_file(name, text)


# ---------------------------------------------------------------- control: old line 83 + fixed tree
def test_fixture_is_main_1311bc7():
    if shutil.which("git") is None:
        pytest.skip("git not installed")
    p = subprocess.run(
        ["git", "show", f"{OLD_SHA}:roundtime/run_window.sh"], cwd=ROOT, capture_output=True, timeout=60
    )
    if p.returncode != 0:
        pytest.skip("commit not in this clone")
    with open(OLD, "rb") as f:
        assert f.read() == p.stdout


def test_old_line_83_flagged():
    rc, out, _ = run("static", os.path.relpath(OLD, ROOT))
    assert rc == 1
    assert out == [
        "FINDING RG-EXEC-USERDIR tests/fixtures/runguard/run_window_main_1311bc7.sh.txt:83 "
        "root unit executes $HOME/.cache/roundtime-run-$N/code/roundtime/run_host.sh: "
        "under $HOME, writable by a non-root user",
        "FAIL static: 1 file(s), 2 systemd-run line(s), 1 finding(s)",
    ]


def test_fixed_roundtime_runner_passes():
    rc, out, _ = run("static", "roundtime/run_window.sh")
    assert rc == 0
    assert out == ["OK static: 1 file(s), 2 systemd-run line(s), 0 finding(s)"]


def test_vhsaudit_runner_passes():
    rc, out, _ = run("static", "vhsaudit/run_window.sh")
    assert rc == 0
    assert out == ["OK static: 1 file(s), 1 systemd-run line(s), 0 finding(s)"]


def test_repo_wide_scan_clean():
    rc, out, _ = run("static", ".")
    assert rc == 0, out
    assert out[-1].startswith("OK static: ") and out[-1].endswith(" 0 finding(s)")


def test_fixed_runner_deploys_root_owned_and_guards_before_start():
    with open(os.path.join(ROOT, "roundtime", "run_window.sh"), encoding="utf-8") as f:
        lines = f.read().splitlines()
    assert 'VW="/var/lib/pft-roundtime/run-$N"' in lines
    assert not [s for s in lines if "systemd-run" in s and "$HOME" in s]
    deploy = [s for s in lines if "git archive $C $P" in s]
    assert len(deploy) == 2 and all("chown -R root:root" in s and "go-w" in s for s in deploy)
    start = next(i for i, s in enumerate(lines) if "sudo systemd-run" in s)
    guards = [i for i, s in enumerate(lines) if s.lstrip().startswith("must") and "check_runguard.py " in s]
    gate = next(i for i, s in enumerate(lines) if "RESULT: FAIL before start" in s)
    assert len(guards) == 3 and max(guards) < gate < start


def test_run_host_never_writes_as_root():
    with open(os.path.join(ROOT, "roundtime", "run_host.sh"), encoding="utf-8") as f:
        text = f.read()
    tees = [s for s in text.splitlines() if "tee" in s and not s.lstrip().startswith("#")]
    assert tees and all("setpriv --reuid=" in s for s in tees)


# ---------------------------------------------------------------- static fixtures, exact reasons
@pytest.mark.parametrize(
    "src,fid,reason",
    [
        ("sudo systemd-run --unit a bash ~/x.sh\n", "RG-EXEC-USERDIR",
         "root unit executes $HOME/x.sh: under $HOME, writable by a non-root user"),
        ("systemd-run --unit a /tmp/x\n", "RG-EXEC-USERDIR",
         "root unit executes /tmp/x: under /tmp, writable by a non-root user"),
        ("systemd-run python3 -I -u /var/tmp/c.py\n", "RG-EXEC-USERDIR",
         "root unit executes /var/tmp/c.py: under /var/tmp, writable by a non-root user"),
        ("systemd-run sh /dev/shm/c.sh\n", "RG-EXEC-USERDIR",
         "root unit executes /dev/shm/c.sh: under /dev/shm, writable by a non-root user"),
        (f"W={HOMEDIR}\nsystemd-run bash $W/x.sh\n", "RG-EXEC-USERDIR",
         f"root unit executes {HOMEDIR}/x.sh: under /home, writable by a non-root user"),
        ('W="${W:-/run/user/1000}"\nsystemd-run bash ${W}/x.sh\n', "RG-EXEC-USERDIR",
         "root unit executes /run/user/1000/x.sh: under /run/user, writable by a non-root user"),
        ("systemd-run -p User=root bash $HOME/x.sh\n", "RG-EXEC-USERDIR",
         "root unit executes $HOME/x.sh: under $HOME, writable by a non-root user"),
        ("systemd-run --uid=0 bash ~/x.sh\n", "RG-EXEC-USERDIR",
         "root unit executes $HOME/x.sh: under $HOME, writable by a non-root user"),
        ("systemd-run --unit a bash scripts/x.sh\n", "RG-EXEC-RELATIVE",
         "root unit executes relative path scripts/x.sh (depends on the caller's cwd)"),
        ("systemd-run --unit a bash $UNKNOWN/x.sh\n", "RG-EXEC-UNRESOLVED",
         "root unit cannot resolve $UNKNOWN/x.sh (fail closed)"),
        ("systemd-run --unit a bash /x/$N.sh\n", "RG-EXEC-UNRESOLVED",
         "root unit cannot resolve /x/$N.sh (fail closed)"),
        ("systemd-run --unit a -p Nice=10\n", "RG-EXEC-UNRESOLVED", "systemd-run without a program"),
    ],
    ids=["tilde", "tmp-program", "var-tmp-python", "dev-shm", "var-home", "default-run-user", "user-root",
         "uid-0", "relative", "unresolved", "shallow-var", "no-program"],
)  # fmt: skip
def test_static_findings(src, fid, reason):
    units, findings = scan(src)
    assert units == 1
    assert findings == [(fid, f"t.sh:{src.count(chr(10))}", reason)]


@pytest.mark.parametrize(
    "src",
    [
        "systemd-run -p User=nobody bash ~/x.sh\n",
        "systemd-run --uid nobody bash /tmp/x.sh\n",
        "systemd-run --user bash ~/x.sh\n",
        "systemd-run --unit a bash /var/lib/pft-x/run-$1/code/x.sh\n",
        'N=${2:?usage}\nsystemd-run bash /var/lib/pft-x/run-$N/code/x.sh "$N"\n',
        "systemd-run --unit a bash -c 'exec ~/x.sh'\n",
        "systemd-run --unit a -p Nice=10 --setenv=A=$(id -u) bash /usr/local/lib/x.sh ~/data\n",
        "systemd-run --unit a true\n",
        "# systemd-run bash ~/x.sh\n",
    ],
    ids=["user-nobody", "uid-nobody", "user-manager", "positional-below-fixed", "positional-var",
         "inline-c", "data-arg-not-script", "bare-name", "comment"],
)  # fmt: skip
def test_static_clean(src):
    _, findings = scan(src)
    assert findings == []


def test_static_continuation_reports_first_line():
    src = "echo a\nsudo systemd-run --unit a \\\n  -p Nice=10 \\\n  bash ~/x.sh\n"
    units, findings = scan(src)
    assert units == 1 and [f[:2] for f in findings] == [("RG-EXEC-USERDIR", "t.sh:2")]


def test_static_dir_scans_only_sh(tmp_path):
    (tmp_path / "a.sh").write_text("systemd-run bash ~/x.sh\n")
    (tmp_path / "b.txt").write_text("systemd-run bash ~/x.sh\n")
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "c.sh").write_text("systemd-run bash ~/x.sh\n")
    rc, out, _ = run("static", str(tmp_path))
    assert rc == 1
    assert len([s for s in out if s.startswith("FINDING")]) == 1 and out[-1].startswith(
        "FAIL static: 1 file(s)"
    )


def test_static_missing_path_exit_2(tmp_path):
    rc, _, err = run("static", str(tmp_path / "nope"))
    assert rc == 2 and "no such path" in err


def test_usage_exit_2():
    assert run()[0] == 2
    assert run("live")[0] == 2


# ---------------------------------------------------------------- live mode on temp trees
@pytest.fixture
def tree(tmp_path):
    base = tmp_path / "run-01"
    (base / "code" / "roundtime").mkdir(parents=True)
    for d in (tmp_path, base, base / "code", base / "code" / "roundtime"):
        os.chmod(d, 0o755)
    for n in ("run_host.sh", "collect.py"):
        f = base / "code" / "roundtime" / n
        f.write_text("#\n")
        os.chmod(f, 0o644)
    return base / "code"


def live(path, trusted=(ME,)):
    """Findings inside pytest's temp root only: the dirs above it belong to the test environment."""
    n, findings = rg.check_live(str(path), {0, *trusted})
    return n, [f for f in findings if f[1].startswith(TMP_ROOT)]


@pytest.fixture(autouse=True)
def tmp_root(tmp_path):
    global TMP_ROOT
    TMP_ROOT = str(tmp_path)


def test_live_clean_tree(tree):
    n, findings = live(tree)
    assert findings == [] and n >= 4 + 3


def test_live_clean_tree_cli(tree, tmp_path):
    rc, out, _ = run("live", "--path", str(tree), "--trusted-uid", str(ME))
    assert not [s for s in out if s.startswith("FINDING") and str(tmp_path) in s]
    above = [s for s in out if s.startswith("FINDING")]
    assert (rc, out[-1].split(" live: ")[0]) == ((1, "FAIL") if above else (0, "OK"))
    assert out[-1].startswith(("OK live: 1 path(s), ", "FAIL live: 1 path(s), "))


def test_live_owner_without_trusted_uid(tree):
    if ME == 0:
        pytest.skip("running as root")
    rc, out, _ = run("live", "--path", str(tree))
    assert rc == 1
    assert f"FINDING RG-LIVE-OWNER {tree} owned by uid {ME}" in out
    assert f"FINDING RG-LIVE-OWNER {tree}/roundtime/run_host.sh owned by uid {ME}" in out


def test_live_group_writable_file(tree):
    f = tree / "roundtime" / "run_host.sh"
    os.chmod(f, 0o664)
    assert live(tree)[1] == [("RG-LIVE-WRITABLE", str(f), "group/other-writable (mode 0664)")]


def test_live_other_writable_dir(tree):
    os.chmod(tree / "roundtime", 0o757)
    assert live(tree)[1] == [
        ("RG-LIVE-WRITABLE", str(tree / "roundtime"), "group/other-writable (mode 0757)")
    ]


def test_live_writable_parent(tree):
    os.chmod(tree.parent, 0o775)
    assert live(tree)[1] == [("RG-LIVE-WRITABLE", str(tree.parent), "group/other-writable (mode 0775)")]


def test_live_symlink_inside(tree, tmp_path):
    (tmp_path / "evil.sh").write_text("#\n")
    os.symlink(tmp_path / "evil.sh", tree / "roundtime" / "lib.sh")
    assert live(tree)[1] == [("RG-LIVE-SYMLINK", str(tree / "roundtime" / "lib.sh"), "is a symlink")]


def test_live_path_is_symlink(tree, tmp_path):
    link = tmp_path / "code-link"
    os.symlink(tree, link)
    assert live(link)[1] == [("RG-LIVE-SYMLINK", str(link), "is a symlink")]


def test_live_symlinked_parent(tree, tmp_path):
    link = tmp_path / "run-link"
    os.symlink(tree.parent, link)
    assert live(link / "code")[1] == [("RG-LIVE-SYMLINK", str(link), "is a symlink")]


def test_live_sticky_parent_allowed_only_as_parent(tmp_path):
    sticky = tmp_path / "sticky"
    sticky.mkdir()
    os.chmod(tmp_path, 0o755)
    os.chmod(sticky, 0o1777)
    code = sticky / "code"
    code.mkdir()
    os.chmod(code, 0o755)
    assert live(code)[1] == []
    assert live(sticky)[1] == [("RG-LIVE-WRITABLE", str(sticky), "group/other-writable (mode 1777)")]


def test_live_missing(tmp_path):
    n, findings = live(tmp_path / "nope")
    assert n == 0 and [f[0] for f in findings] == ["RG-LIVE-MISSING"]


def test_live_real_root_owned_path():
    p = os.path.realpath("/usr/bin/env")
    rc, out, _ = run("live", "--path", p)
    assert rc == 0 and out[-1].endswith(" 0 finding(s)")
