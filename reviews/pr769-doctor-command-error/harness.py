"""Run run_command() of scripts/testnet-validator-doctor (postfiatl1v2 PR #769 review) on real child
processes, one tree at a time.

Usage: python3 -I -B harness.py <tree> <usage-dir> <scratch-dir> run     -> one JSON line per case
       python3 -I -B harness.py <tree> <usage-dir> <scratch-dir> wants   -> expected base/head per case
  <tree>       extracted postfiatl1v2 tree (base, head or a mutant)
  <usage-dir>  holds usage-debug.txt / usage-release.txt from usage_from_source.py (the node's real
               print_usage text rebuilt from the pinned Rust source)
  <scratch-dir> new dir for the payload files the stub child (child.py) writes back

Every case is a real child process (child.py) started by run_command itself through subprocess.run with
text=True and pipes; nothing is patched. The expected values ("wants") are written from the case
parts, not by parsing the output: base = the whole stripped stream's last 1000 characters; head = the
text before the node's usage block plus the node's closing `error: ` lines (PR #769 description),
then the same 1000-character cap. redact_text() is the tree's own (PR #769 does not change it).
"""

import importlib.machinery
import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ERR = (
    "error: status failed: integrity MAC mismatch in genesis `/data/genesis.json`; "
    "refusing to load possibly tampered state"
)
CLOSE1 = "error: transactional storage clean shutdown failed: lock held"
CLOSE2 = "error: transactional storage clean shutdown failed: registry poisoned"
SHORT_USAGE = (
    "usage:\n  postfiat-node status [--data-dir PATH]\n\nDirect state mutation commands are debug-only.\n"
)

# Matrix parts. prefix = what the node prints before its usage block; "kind" says which head result
# the PR description promises for that prefix.
PREFIXES = {
    "err": ERR + "\n",
    "warn_err": "warning: data dir is group-writable\nwarning: clock skew 3s\n" + ERR + "\n",
    "multiline_err": "error: verify-state failed: block 12 mismatch\n  caused by: state root differs\n",
    "long_err": "error: " + "Z" * 1200 + "\n",
    "quoted_usage_err": "error: bad flag --x\nusage:\n  --data-dir PATH\n",
    "blank_before_usage": ERR + "\n\n",
    "warn_only": "warning: only a warning\n",
    "nothing": "",
}
USAGES = ("none", "debug", "release", "short")
CLOSINGS = {"none": [], "close1": [CLOSE1], "close2": [CLOSE1, CLOSE2]}


def usage_text(usage_dir, name):
    if name == "none":
        return ""
    if name == "short":
        return SHORT_USAGE
    return (Path(usage_dir) / f"usage-{name}.txt").read_text(encoding="utf-8")


def base_want(stderr, stdout, redact):
    message = (stderr or stdout).strip()
    return redact(message[-1000:] if message else "command failed")


def head_spec(prefix, closing, redact):
    message = "\n".join([prefix.rstrip(), *closing])
    return redact(message[-1000:] if message else "command failed")


def cases(usage_dir, redact):
    out = []
    for pname, prefix in PREFIXES.items():
        for uname in USAGES:
            for cname, closing in CLOSINGS.items():
                usage = usage_text(usage_dir, uname)
                stderr = prefix + usage + "".join(line + "\n" for line in closing)
                bw = base_want(stderr, "", redact)
                if uname == "none" and pname == "quoted_usage_err":
                    # The error text quotes its own "usage:" line and NO node usage block follows. The
                    # PR's marker test still fires, so head keeps only the text before that line.
                    hw, kind = head_spec("error: bad flag --x\n", closing, redact), "other"
                elif uname == "none":
                    hw, kind = bw, "unchanged"  # no usage block: path untouched
                elif pname == "nothing":
                    hw, kind = bw, "unchanged"  # usage: is the first line, so no "\nusage:\n"
                else:
                    hw = head_spec(prefix, closing, redact)
                    kind = "fixed" if hw != bw else "unchanged"
                out.append(
                    dict(
                        id=f"m-{pname}-{uname}-{cname}",
                        stderr=stderr,
                        stdout="",
                        rc="1",
                        want_base=bw,
                        want_head=hw,
                        kind=kind,
                    )
                )
    dbg = usage_text(usage_dir, "debug")
    full = ERR + "\n" + dbg + CLOSE1 + "\n"
    two = [ERR, CLOSE1]

    unset = object()

    def edge(
        eid, stderr="", stdout="", rc="1", want_head=unset, kind="fixed", note="", want_base=unset, **kw
    ):
        bw = want_base
        if bw is unset:
            bw = base_want(
                stderr.replace("\r\n", "\n").replace("\r", "\n"),
                stdout.replace("\r\n", "\n").replace("\r", "\n"),
                redact,
            )
        if want_head is unset:
            want_head = bw
        e = dict(
            id="e-" + eid,
            stderr=stderr,
            stdout=stdout,
            rc=rc,
            want_base=bw,
            want_head=want_head,
            kind=kind,
            note=note,
        )
        e.update(kw)
        out.append(e)

    j = "\n".join
    edge(
        "crlf",
        full.replace("\n", "\r\n"),
        want_head=j(two),
        note="CRLF line ends: text mode turns them into \\n",
    )
    edge("cr_only", full.replace("\n", "\r"), want_head=j(two), note="bare CR line ends, same")
    edge("stdout_only", "", full, want_head=j(two), note="stderr empty: the same parse runs on stdout")
    edge(
        "stderr_ws_stdout_err",
        "\n",
        full,
        kind="unchanged",
        note="stderr is one newline (truthy) so stdout is never read: 'command failed' at base and head",
    )
    edge("stderr_ws_only", " \n\t\n", "", kind="unchanged", note="whitespace only: 'command failed'")
    edge("empty", "", "", kind="unchanged", note="no output at all")
    edge(
        "stderr_wins_over_stdout",
        full,
        '{"ok":false}\n',
        want_head=j(two),
        note="stdout ignored when stderr has text",
    )
    edge(
        "two_usage_blocks",
        ERR + "\n" + dbg + "error: middle\n" + dbg + CLOSE1 + "\n",
        want_head=head_spec(ERR + "\n" + dbg + "error: middle\n", [CLOSE1], redact),
        kind="other",
        note="two full usage blocks: the LAST one is cut, so the first block's tail is what remains",
    )
    edge(
        "usage_trailing_space",
        ERR + "\nusage: \n  x\n" + CLOSE1 + "\n",
        kind="unchanged",
        note="'usage: ' with a trailing space is not the node's marker",
    )
    edge(
        "usage_capital",
        ERR + "\nUsage:\n  x\n" + CLOSE1 + "\n",
        kind="unchanged",
        note="'Usage:' is not the marker",
    )
    edge(
        "usage_last_line",
        ERR + "\nusage:\n",
        kind="unchanged",
        note="'usage:' as the very last line: strip() removes its newline, so no match",
    )
    edge(
        "usage_first_then_close",
        dbg + CLOSE1 + "\n",
        kind="unchanged",
        note="usage first (the `help` command with a close error): no line before it, unchanged",
    )
    edge(
        "closing_indented",
        ERR + "\n" + SHORT_USAGE + "  error: indented\n",
        want_head=ERR,
        note="indented error line after usage is dropped",
    )
    edge(
        "closing_no_space",
        ERR + "\n" + SHORT_USAGE + "error:nospace\n",
        want_head=ERR,
        note="'error:' without space dropped",
    )
    edge(
        "closing_capital",
        ERR + "\n" + SHORT_USAGE + "Error: capital\n",
        want_head=ERR,
        note="'Error: ' dropped",
    )
    edge(
        "closing_errors_word",
        ERR + "\n" + SHORT_USAGE + "errors: 3\n",
        want_head=ERR,
        note="'errors: ' dropped",
    )
    edge(
        "closing_between_usage_lines",
        ERR + "\nusage:\n  a\nerror: inside\n  b\n",
        want_head=ERR + "\nerror: inside",
        note="an error: line anywhere after the marker is kept, in order",
    )
    edge(
        "redact_in_prefix",
        'error: peer 203.0.113.7 sent {"private_key_hex": "abcd"}\n' + SHORT_USAGE,
        want_head='error: peer <ip> sent {"<redacted-secret-field>": "<redacted>"}',
        note="IP and secret field in the kept error line are redacted",
    )
    edge(
        "redact_in_closing",
        ERR + "\n" + SHORT_USAGE + "error: close via 198.51.100.9 failed\n",
        want_head=ERR + "\nerror: close via <ip> failed",
        note="IP in the kept closing line is redacted",
    )
    edge(
        "localhost_kept",
        "error: rpc 127.0.0.1:5005 refused\n" + SHORT_USAGE,
        want_head="error: rpc 127.0.0.1:5005 refused",
        note="127.0.0.1 is not redacted (unchanged rule)",
    )
    edge(
        "cap_cuts_first_line",
        "error: " + "Z" * 980 + "\n" + dbg + CLOSE1 + "\n",
        want_head=head_spec("error: " + "Z" * 980 + "\n", [CLOSE1], redact),
        note="joined text > 1000: the cap drops the start of the first error line, closing line kept whole",
    )
    edge(
        "unicode_path",
        "error: status failed: missing `/data/ñé/genesis.json`\n" + SHORT_USAGE,
        want_head="error: status failed: missing `/data/ñé/genesis.json`",
        note="non-ASCII UTF-8 kept",
    )
    edge(
        "rc2_pq_policy",
        "error: pq_policy_invalid\n" + dbg,
        rc="2",
        want_head="error: pq_policy_invalid",
        note="exit 2 (pq_policy_invalid) goes through the same branch",
    )
    edge(
        "rc101_panic",
        "thread 'main' panicked at src/main.rs:1:1:\nboom\nnote: run with RUST_BACKTRACE=1\n",
        rc="101",
        kind="unchanged",
        note="panic text, no usage block",
    )
    edge(
        "killed", full, rc="kill", want_head=j(two), note="SIGKILL after writing: returncode -9, same branch"
    )
    edge(
        "exit0_with_usage",
        dbg,
        rc="0",
        kind="no-error",
        want_base=None,
        want_head=None,
        note="exit 0: no error key at base or head",
    )
    edge(
        "big_stdout",
        full,
        "x" * (1 << 20),
        want_head=j(two),
        note="1 MiB on stdout and 70 KB on stderr through the pipes",
    )
    edge(
        "timeout",
        full,
        rc="1",
        sleep="3",
        timeout=0.5,
        kind="unchanged",
        want_base="command timed out after 0.5s",
        want_head="command timed out after 0.5s",
        note="timeout path: own message, untouched",
    )
    edge(
        "non_utf8",
        ERR + "\n\udcff\n" + dbg,
        kind="exception",
        want_base="EXC UnicodeDecodeError",
        want_head="EXC UnicodeDecodeError",
        note="invalid UTF-8 byte: subprocess.run(text=True) raises before run_command parses (pre-existing)",
    )
    return out


def load(tree):
    script = str(Path(tree) / "scripts" / "testnet-validator-doctor")
    loader = importlib.machinery.SourceFileLoader("testnet_validator_doctor", script)
    spec = importlib.util.spec_from_loader("testnet_validator_doctor", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def encode(text):
    return text.encode("utf-8", "surrogateescape")


def run(tree, usage_dir, scratch):
    mod = load(tree)
    scratch = Path(scratch)
    scratch.mkdir(parents=True, exist_ok=True)
    for i, case in enumerate(cases(usage_dir, mod.redact_text)):
        out, err = scratch / f"{i:03d}.out", scratch / f"{i:03d}.err"
        out.write_bytes(encode(case["stdout"]))
        err.write_bytes(encode(case["stderr"]))
        cmd = [
            sys.executable,
            "-I",
            "-B",
            str(HERE / "child.py"),
            str(out),
            str(err),
            case["rc"],
            case.get("sleep", "0"),
        ]
        try:
            res = mod.run_command(cmd, timeout_seconds=case.get("timeout", 20.0))
        except Exception as error:  # recorded, never hidden: compare.py checks it against the want
            res = {"exception": type(error).__name__}
        print(json.dumps({"id": case["id"], "result": res}, sort_keys=True, ensure_ascii=False))


def wants(tree, usage_dir):
    mod = load(tree)
    for case in cases(usage_dir, mod.redact_text):
        print(
            json.dumps(
                {k: case.get(k) for k in ("id", "kind", "want_base", "want_head", "note")},
                sort_keys=True,
                ensure_ascii=False,
            )
        )


if __name__ == "__main__":
    tree, usage_dir, scratch, what = sys.argv[1:5]
    if what == "run":
        run(tree, usage_dir, scratch)
    elif what == "wants":
        wants(tree, usage_dir)
    else:
        raise SystemExit("usage: harness.py <tree> <usage-dir> <scratch> run|wants")
