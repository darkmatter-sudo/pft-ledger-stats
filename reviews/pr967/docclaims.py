#!/usr/bin/env python3
"""Doc-vs-code checker for postfiatorg/postfiatl1v2 PR #967 (docs/operations/cobalt-v2-operator.md).

Read-only: reads blobs with `git ls-tree` / `git cat-file` / `git diff` from a local clone at the pinned base
(merged main e066ca43), the PR head (b0223ea7) and the unmerged PR #964 head (1eec6da4). Nothing is built and
nothing upstream is changed.

  docclaims.py tokens   <clone> <tokens.tsv>     every backticked token on an added/changed line -> verdict
  docclaims.py claims   <clone> <claims.tsv>     prose/behaviour claims (git grep checks) -> verdict
  docclaims.py controls <clone> <controls.tsv>   deliberately wrong tokens; each must get its expected verdict
  docclaims.py ccontrols <clone> <claim-controls.tsv>  deliberately wrong claim rows; each must FAIL as stated

Unit of review = one (doc line, backticked token) pair on a '+' line of `git diff BASE HEAD -- DOC`, plus one
row per prose claim in claims.tsv. Token kinds (auto-classified; tokens.tsv may override a token's kind/args):
  path    repo path -> must exist at base
  value   NAME = VALUE -> `const NAME` (or struct-literal `NAME: expr`) at base, expression evaluated,
          compared
  member  Type::member / Type.field / Type::fn() / Outer(Inner::X) / Type { a, b } / Vec<T> -> type
          defined and every member defined inside that type's struct/enum/impl blocks
  ident   bare identifier -> fn/struct/enum/trait/type/const/static/field/variant definition at base
  literal file name / magic / mode / chain id -> string or byte literal at base (0600 -> 0o600)
  frame   protocol frame name (GET-VIEW, SHARE, ...) -> named in docs/specs/cobalt-v2.md at base
  evidence benchmark figure on the load-findings lines -> occurs in the base evidence report
  notation spec math / prose notation (Z, t = 1, X_C - W, ...) -> not code-checkable, listed as UNVERIFIABLE
Verdicts: MATCH (cite file:line at base), MISMATCH (doc text vs code text side by side), NOT-FOUND,
UNVERIFIABLE. Every MISMATCH / NOT-FOUND token is re-checked at the PR #964 head and tagged PR964-ONLY if it
resolves there; every code MATCH is re-checked there too and tagged STALE-AFTER-964 if it no longer holds.
"""

import ast
import operator
import re
import subprocess
import sys

BASE = "e066ca43528ac9e77a64a7e3576026af0212b0f9"
HEAD = "b0223ea76f157c931f1dcaae453e6783e06567e7"
PR964 = "1eec6da47d508b86de22c053d0563ce799e37740"
DOC = "docs/operations/cobalt-v2-operator.md"
SPEC = "docs/specs/cobalt-v2.md"
EVIDENCE = "docs/evidence/cobalt-v2-load-2026-12-30.md"
REVS = {"base": BASE, "head": HEAD, "pr964": PR964}
FRAME_RE = re.compile(r"^(GET-[A-Z]+|SHARE|COIN|CHECK|ACCEPT|FINISH|PORTION)$")  # COB wire frames
TYPE_RE = re.compile(r"^[A-Z][A-Za-z0-9]*$")
IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
DEF_KW = r"(?:pub(?:\([a-z:]+\))?\s+)?(?:const\s+|async\s+|unsafe\s+)*"


def git(repo, *args, data=None):
    p = subprocess.run(["git", "-C", repo, *args], capture_output=True, input=data)
    if p.returncode != 0:
        raise RuntimeError(f"git {' '.join(args[:2])} rc={p.returncode}: {p.stderr.decode().strip()}")
    return p.stdout


def show(repo, rev, path):
    return git(repo, "show", f"{REVS[rev]}:{path}").decode()


class Tree:
    """All crates/**/*.rs blobs of one revision, loaded once with cat-file --batch."""

    def __init__(self, repo, rev):
        self.rev = rev
        names = git(repo, "ls-tree", "-r", "--name-only", REVS[rev], "--", "crates").decode().split("\n")
        self.paths = sorted(n for n in names if n.endswith(".rs"))
        self.all_paths = {n for n in names if n}
        req = "".join(f"{REVS[rev]}:{p}\n" for p in self.paths).encode()
        out, i, self.src = git(repo, "cat-file", "--batch", data=req), 0, {}
        for p in self.paths:
            hdr_end = out.index(b"\n", i)
            size = int(out[i:hdr_end].split()[2])
            self.src[p] = out[hdr_end + 1 : hdr_end + 1 + size].decode("utf-8", "replace")
            i = hdr_end + 1 + size + 1
        self.lines = {p: s.split("\n") for p, s in self.src.items()}

    def find(self, regex, needle, prefer_nontest=True):
        """(path, line, text) of lines matching regex (only files containing `needle`); non-test first."""
        rx = re.compile(regex)
        hits = [
            (p, n, t.strip())
            for p in self.paths
            if needle in self.src[p]
            for n, t in enumerate(self.lines[p], 1)
            if needle in t and rx.search(t)
        ]
        if prefer_nontest:
            hits.sort(key=lambda h: (is_test(h[0]), h[0], h[1]))
        return hits


def is_test(path):
    return "/tests/" in path or path.endswith(("_tests.rs", "/tests.rs")) or "/benches/" in path


def block_at(lines, start):
    """Lines of the brace block that opens at/after line index `start` (0-based), crude but string-aware."""
    depth, opened, out = 0, False, []
    for i in range(start, len(lines)):
        t = re.sub(r'"(\\.|[^"\\])*"', '""', lines[i].split("//")[0])
        t = re.sub(r"'(\\.|[^'\\])'", "''", t)
        out.append((i + 1, lines[i]))
        for c in t:
            if c == "{":
                depth, opened = depth + 1, True
            elif c == "}":
                depth -= 1
        if opened and depth <= 0:
            return out
        if not opened and t.rstrip().endswith(";"):
            return out
    return out


def type_defs(tree, name):
    """(kind, path, line, block lines) for struct/enum/trait/type definitions and impl blocks of `name`."""
    out = []
    head = re.compile(
        rf"^\s*(?:pub(?:\([a-z:]+\))?\s+)?(struct|enum|trait|type|union)\s+{name}\b"
        rf"|^\s*(impl)\b(?:<[^{{]*?>)?\s+(?:[\w:<>, ']+\s+for\s+)?(?:[\w:]+::)?{name}\b"
        rf"(?:<[^{{]*>)?\s*(?:where\b.*)?\{{?\s*$"
    )
    for p in tree.paths:
        if name not in tree.src[p]:
            continue
        for i, t in enumerate(tree.lines[p]):
            m = name in t and head.search(t)
            if m:
                out.append((m.group(1) or m.group(2), p, i + 1, block_at(tree.lines[p], i)))
    out.sort(key=lambda d: (is_test(d[1]), d[0] == "impl", d[1], d[2]))
    return out


def member_in(defs, member, want=None):
    """First (kind, path, line, text, where) defining `member` in one of the type's blocks (kind `want`)."""
    pats = [
        ("fn", re.compile(rf"^\s*{DEF_KW}fn\s+{member}\b")),
        ("const", re.compile(rf"^\s*{DEF_KW}const\s+{member}\s*:")),
        ("field", re.compile(rf"^\s*(?:pub(?:\([a-z:]+\))?\s+)?{member}\s*:")),
        ("variant", re.compile(rf"^\s*{member}\s*(?:[,({{]|$)")),
    ]
    for kind, path, line, block in defs:
        for n, t in block[1:]:
            for mk, rx in pats:
                if want and mk != want:
                    continue
                if mk == "fn" and kind not in ("impl", "trait"):
                    continue
                if mk in ("field", "variant") and kind not in ("struct", "enum"):
                    continue
                if mk == "variant" and kind != "enum":
                    continue
                if rx.search(t):
                    return mk, path, n, t.strip(), f"{kind} at {path}:{line}"
    return None


def ident_def(tree, name):
    rx = rf"^\s*{DEF_KW}(fn|struct|enum|trait|type|const|static|mod)\s+{name}\b"
    hits = tree.find(rx, name)
    if not hits:  # struct field: `[pub] name: Type,` (a type, not a call/initializer expression)
        hits = [
            h
            for h in tree.find(rf"^\s*(?:pub(?:\([a-z:]+\))?\s+)?{name}\s*:\s*[\w&\[(<]", name)
            if h[2].endswith(",") and not re.search(r"\w\(|::new|^\w+\s*:\s*\d", h[2])
        ]
    if not hits and name[:1].isupper():  # enum variant: `Name,` / `Name(..),` / `Name {`
        hits = tree.find(rf"^\s*{name}\s*(?:,|\(.*\),?|\{{.*)\s*$", name)
    return hits[0] if hits else None


# ---------- constant expressions ----------
OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.FloorDiv: operator.floordiv,
    ast.Div: operator.floordiv,
    ast.LShift: operator.lshift,
}
UNITS = {"KiB": 1024, "MiB": 1024**2, "GiB": 1024**3}


def const_expr(tree, name, depth=0):
    """(value, path, line, text) of `const NAME: T = expr;` at this revision (non-test first)."""
    hits = tree.find(rf"^\s*{DEF_KW}const\s+{name}\s*:", name)
    if not hits:
        return None
    p, n, t = hits[0]
    rhs = " ".join(x for _, x in block_at(tree.lines[p], n - 1)).split("=", 1)[1].rsplit(";", 1)[0]
    return eval_rust(tree, rhs, depth), p, n, t


def eval_rust(tree, expr, depth=0):
    e = expr.strip()
    m = re.fullmatch(r"Duration::from_(secs|millis)\((.+)\)", e)
    if m:
        v = eval_rust(tree, m.group(2), depth)
        return None if v is None else (v * 1000 if m.group(1) == "secs" else v)
    e = re.sub(
        r"\b(u8|u16|u32|u64|usize)::MAX\b",
        lambda m: str(2 ** {"u8": 8, "u16": 16, "u32": 32, "u64": 64, "usize": 64}[m.group(1)] - 1),
        e,
    )
    e = re.sub(r"\s+as\s+(u8|u16|u32|u64|usize|i64)\b", "", e)
    e = re.sub(r"(?<=\d)_(?=\d)", "", e)
    e = re.sub(r"\b(\d+)(u8|u16|u32|u64|usize)\b", r"\1", e)

    def node(n):
        if isinstance(n, ast.Constant) and isinstance(n.value, int):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in OPS:
            a, b = node(n.left), node(n.right)
            return None if a is None or b is None else OPS[type(n.op)](a, b)
        if isinstance(n, ast.Name) and depth < 5:
            r = const_expr(tree, n.id, depth + 1)
            return r[0] if r else None
        return None

    try:
        return node(ast.parse(e, mode="eval").body)
    except SyntaxError:
        return None


def doc_value(text):
    """Integer value of a doc number: 393_216, 0x43, 64 MiB, 256 KiB, 86_400_000."""
    t = text.strip().replace("_", "").replace(",", "")
    m = re.fullmatch(r"(\d+)\s*(KiB|MiB|GiB)", t)
    if m:
        return int(m.group(1)) * UNITS[m.group(2)]
    try:
        return int(t, 0)
    except ValueError:
        return None


# ---------- token extraction ----------
def added_lines(repo):
    """(head line number, text) of every '+' line of the PR diff for DOC."""
    out, n = [], 0
    for line in git(repo, "diff", "-U0", BASE, HEAD, "--", DOC).decode().split("\n"):
        m = re.match(r"^@@ -\d+(?:,\d+)? \+(\d+)", line)
        if m:
            n = int(m.group(1))
        elif line.startswith("+") and not line.startswith("+++"):
            out.append((n, line[1:]))
            n += 1
    return out


def tokens_of(text):
    if text.lstrip().startswith("```"):
        return []
    return [t for t in re.findall(r"`([^`]+)`", text)]


def override_key(tok, line_no, overrides):
    """tokens.tsv key for this token: 'L<line>:<token>' (one doc line) wins over '<token>' (every line)."""
    for key in (f"L{line_no}:{tok}", tok):
        if key in overrides:
            return key
    return None


def classify(tok, line_no, overrides):
    key = override_key(tok, line_no, overrides)
    if key:
        return overrides[key]
    if re.match(r"^(crates|docs|benchmarks)/", tok):
        return ("path", "")
    m = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+)", tok)
    if m and re.search(r"[a-z_]{2}|[A-Z_]{4}", m.group(1)):
        return ("value", "")
    if FRAME_RE.match(tok):
        return ("frame", "")
    if (
        "::" in tok
        or "." in tok
        and IDENT_RE.match(tok.split(".")[0])
        and TYPE_RE.match(tok.split(".")[0])
        or re.fullmatch(r"\w+\s*\{.*\}|Vec<\w+>", tok)
    ):
        return ("member", "")
    if IDENT_RE.match(tok.rstrip("()")) and (("_" in tok and len(tok) > 3) or re.search(r"[a-z][A-Z]", tok)):
        return ("ident", tok[:-2] if tok.endswith("()") else tok)
    if IDENT_RE.match(tok) and TYPE_RE.match(tok) and len(tok) > 2:
        return ("ident", "")
    if 83 <= line_no <= 90:
        return ("evidence", "")
    return ("notation", "")


def read_tsv(path):
    rows = []
    with open(path, encoding="utf-8") as f:
        header = f.readline().rstrip("\n").split("\t")
        for n, line in enumerate(f, 2):
            if line.strip() and not line.startswith("#"):
                cells = line.rstrip("\n").split("\t")
                if len(cells) != len(header):
                    raise SystemExit(f"{path}:{n}: {len(cells)} cells, header has {len(header)}")
                rows.append(dict(zip(header, cells, strict=True)))
    return rows


# ---------- per-kind checks: return (verdict, evidence lines) ----------
def chk_path(ctx, tree, tok):
    p = tok.rstrip("/")
    if p in tree.all_paths:
        return "MATCH", [f"file exists @{tree.rev}: {p}"]
    if any(x.startswith(p + "/") for x in tree.all_paths) or ctx["tree_dirs"](tree.rev, p):
        return "MATCH", [f"directory exists @{tree.rev}: {p}/"]
    return "NOT-FOUND", [f"no such path @{tree.rev}: {p}"]


def chk_value(ctx, tree, tok):
    name, val = [x.strip() for x in tok.split("=", 1)]
    want = doc_value(val)
    c = const_expr(tree, name)
    if c:
        got, p, n, t = c
        if want is None and val in ("true", "false"):
            return "NOT-FOUND", [f"doc value {val!r} is not numeric"]
        ok = got is not None and want is not None and got == want
        return ("MATCH" if ok else "MISMATCH"), [
            f"doc  : {tok}  (= {want})",
            f"code : {p}:{n}: {t}  (= {got})",
        ]
    # struct-literal default / assignment: `name: expr,` or `name = expr;`
    hits = tree.find(rf"^\s*(?:self\.)?{name}\s*[:=]\s*[^=:]", name)
    hits = [
        h for h in hits if not re.search(rf"\b{name}\s*:\s*(u8|u16|u32|u64|usize|bool|Option|Vec|&)", h[2])
    ]
    if val in ("true", "false"):
        lit = [h for h in hits if re.search(rf"\b{name}\s*[:=]\s*{val}\b", h[2])]
        return (
            ("MATCH", [f"code : {p}:{n}: {t}" for p, n, t in lit[:3]])
            if lit
            else ("NOT-FOUND", [f"no '{name} = {val}' / '{name}: {val}' assignment @{tree.rev}"])
        )
    for p, n, t in hits:
        rhs = re.split(rf"\b{name}\s*[:=]\s*", t, maxsplit=1)[1].rstrip(",;")
        got = eval_rust(tree, rhs)
        if got is not None:
            ok = got == want
            return ("MATCH" if ok else "MISMATCH"), [
                f"doc  : {tok}  (= {want})",
                f"code : {p}:{n}: {t}  (= {got})",
            ]
    return "NOT-FOUND", [f"no const/initializer for {name} @{tree.rev}"]


CALL = "QQCALL"  # marks `name()` in a token: the member must be a fn


def split_member(tok):
    """List of (Type, [members]) to resolve, plus bare identifiers, for one member-kind token."""
    t = tok.replace("()", CALL)
    m = re.fullmatch(r"(\w+)\s*\{\s*(.*?)\s*\}", t)
    if m:
        return [(m.group(1), [x.strip() for x in m.group(2).split(",")])], []
    m = re.fullmatch(r"Vec<(\w+)>", t)
    if m:
        return [], [m.group(1)]
    parts = re.findall(r"[A-Za-z_][\w]*(?:(?:::|\.)[A-Za-z_]\w*)+|[A-Za-z_]\w*", t)
    pairs, bare = [], []
    for p in parts:
        seg = re.split(r"::|\.", p)
        if len(seg) == 1:
            bare.append(seg[0])
        else:
            for i in range(len(seg) - 1):
                pairs.append((seg[i], [seg[i + 1]]))
    return pairs, bare


def chk_member(ctx, tree, tok):
    pairs, bare = split_member(tok)
    ev, verdict = [], "MATCH"
    bare = [b[: -len(CALL)] if b.endswith(CALL) else b for b in bare]
    for typ, members in pairs:
        defs = ctx["types"](tree, typ)
        if not defs:
            # first segment may be a field (`first_incomplete.check_signers`): resolve via its declared type
            f = ident_def(tree, typ)
            fm = f and re.search(rf"\b{typ}\s*:\s*(?:Option<)?(\w+)", f[2])
            if fm:
                ev.append(f"field {typ} @{tree.rev} {f[0]}:{f[1]}: {f[2]}")
                defs = ctx["types"](tree, fm.group(1))
                typ = fm.group(1)
        if not defs:
            return "NOT-FOUND", ev + [f"type {typ} not defined @{tree.rev}"]
        for mem in members:
            want = "fn" if mem.endswith(CALL) else None
            mem = mem[: -len(CALL)] if want else mem
            hit = member_in(defs, mem, want)
            if not hit:
                where = ", ".join(f"{k} {p}:{n}" for k, p, n, _ in defs[:4])
                return "NOT-FOUND", ev + [
                    f"member {typ}::{mem} not defined in any {typ} block @{tree.rev} ({where})"
                ]
            if hit[0] == "field" and f"{typ}::{mem}" in tok:
                ev.append(f"note: the guide writes `{typ}::{mem}` for a struct field (Rust: `{typ}.{mem}`)")
            ev.append(f"{hit[0]} {typ}::{mem} @{tree.rev} {hit[1]}:{hit[2]}: {hit[3][:130]} (in {hit[4]})")
    for b in bare:
        h = ident_def(tree, b)
        if not h:
            return "NOT-FOUND", ev + [f"{b} not defined @{tree.rev}"]
        ev.append(f"def {b} {h[0]}:{h[1]}: {h[2][:140]}")
    return verdict, ev


def chk_ident(ctx, tree, tok):
    h = ident_def(tree, tok)
    if h:
        return "MATCH", [f"def {tok} {h[0]}:{h[1]}: {h[2][:150]}"]
    calls = tree.find(rf"\b{tok}\b", tok)
    tail = [f"(mentions only: {p}:{n}: {t[:120]})" for p, n, t in calls[:2]]
    return "NOT-FOUND", [f"no definition of {tok} @{tree.rev}"] + tail


def chk_literal(ctx, tree, tok, arg):
    """arg = 'REGEX' or 'PATH @@ REGEX' (default: the token as a string literal anywhere in crates/)."""
    path, rx = arg.split(" @@ ", 1) if " @@ " in arg else ("", arg or re.escape(f'"{tok}"'))
    words = re.findall(r"[A-Za-z0-9]{3,}", re.sub(r"\\.", " ", rx))
    hits = [h for h in tree.find(rx, max(words, key=len) if words else "") if h[0].startswith(path)]
    if hits:
        p, n, t = hits[0]
        note = " (test code only)" if is_test(p) else ""
        return "MATCH", [f"literal /{rx}/ @{tree.rev} {p}:{n}: {t[:150]}{note}"]
    return "NOT-FOUND", [f"literal /{rx}/ not found in {path or 'crates'} @{tree.rev}"]


def chk_frame(ctx, tree, tok):
    spec = ctx["text"](tree.rev, SPEC)
    for n, t in enumerate(spec, 1):
        if re.search(rf"(?<![\w-]){re.escape(tok)}(?![\w-])", t):
            return "MATCH", [f"frame name in {SPEC}:{n} @{tree.rev}: {t.strip()[:140]}"]
    return "NOT-FOUND", [f"{tok} not named in {SPEC} @{tree.rev}"]


def chk_evidence(ctx, tree, tok, arg):
    ev = ctx["text"](tree.rev, EVIDENCE)
    needles = arg.split(" || ") if arg else [tok]
    for needle in needles:
        parts = needle.split(" && ")
        for n, t in enumerate(ev, 1):
            if all(x in t for x in parts):
                return "MATCH", [
                    f"figure {' + '.join(map(repr, parts))} in {EVIDENCE}:{n} @{tree.rev}: {t.strip()[:150]}"
                ]
    return "NOT-FOUND", [f"figure {' / '.join(map(repr, needles))} not in {EVIDENCE} @{tree.rev}"]


def check_token(ctx, tree, kind, tok, arg=""):
    if kind == "path":
        return chk_path(ctx, tree, tok)
    if kind == "value":
        return chk_value(ctx, tree, arg or tok)
    if kind == "member":
        return chk_member(ctx, tree, arg or tok)
    if kind == "ident":
        return chk_ident(ctx, tree, arg or tok)
    if kind == "literal":
        return chk_literal(ctx, tree, tok, arg)
    if kind == "frame":
        return chk_frame(ctx, tree, arg or tok)
    if kind == "evidence":
        return chk_evidence(ctx, tree, tok, arg)
    if kind == "notation":
        return "UNVERIFIABLE", [f"notation/prose, not a code token{': ' + arg if arg else ''}"]
    return "NOT-FOUND", [f"unknown kind {kind!r}"]


def make_ctx(repo):
    trees, texts, types, dirs = {}, {}, {}, {}

    def tree(rev):
        if rev not in trees:
            trees[rev] = Tree(repo, rev)
        return trees[rev]

    def text(rev, path):
        if (rev, path) not in texts:
            texts[(rev, path)] = show(repo, rev, path).split("\n")
        return texts[(rev, path)]

    def typ(t, name):
        if (t.rev, name) not in types:
            types[(t.rev, name)] = type_defs(t, name)
        return types[(t.rev, name)]

    def tree_dirs(rev, path):
        if (rev, path) not in dirs:
            dirs[(rev, path)] = bool(git(repo, "ls-tree", REVS[rev], "--", path).strip())
        return dirs[(rev, path)]

    return {"tree": tree, "text": text, "types": typ, "tree_dirs": tree_dirs}


def judge(ctx, kind, tok, arg):
    v, ev = check_token(ctx, ctx["tree"]("base"), kind, tok, arg)
    tag = ""
    if v in ("MISMATCH", "NOT-FOUND") and kind not in ("evidence", "frame", "notation"):
        v2, ev2 = check_token(ctx, ctx["tree"]("pr964"), kind, tok, arg)
        if v2 == "MATCH":
            tag = " PR964-ONLY"
            ev += ["re-check at PR #964 head:"] + ["  " + x for x in ev2]
        else:
            ev += [f"re-check at PR #964 head: {v2} too"]
    return v, tag, ev


def cmd_tokens(repo, tsv):
    overrides = {r["token"]: (r["kind"], r["arg"]) for r in read_tsv(tsv)}
    used, ctx = set(), make_ctx(repo)
    lines = added_lines(repo)
    head_doc = show(repo, "head", DOC).split("\n")
    counts, rows, n_tok, colon = {}, [], 0, []
    for n, text in lines:
        if head_doc[n - 1] != text:
            raise SystemExit(f"diff line {n} does not match {DOC}:{n} at head")
        for tok in tokens_of(text):
            n_tok += 1
            kind, arg = classify(tok, n, overrides)
            used.add(override_key(tok, n, overrides))
            v, tag, ev = judge(ctx, kind, tok, arg)
            if any(e.startswith("note: the guide writes") for e in ev):
                colon.append(f"L{n} `{tok}`")
            if v == "MATCH" and kind not in ("evidence", "frame", "notation"):
                v2, ev2 = check_token(ctx, ctx["tree"]("pr964"), kind, tok, arg)
                if v2 != "MATCH":  # the guide line would go stale once #964 merges
                    tag = " STALE-AFTER-964"
                    ev += [f"re-check at PR #964 head: {v2}"] + ["  " + x for x in ev2]
            counts[v] = counts.get(v, 0) + 1
            cite = re.search(r"((?:crates|docs|benchmarks)/[\w/.-]+?)(?::(\d+))?(?=[:\s]|$)", "\n".join(ev))
            cite = (
                f"{cite.group(1)}:{cite.group(2)}"
                if cite and cite.group(2)
                else (cite.group(1) if cite else "-")
            )
            rows.append((n, tok, kind, v + tag, cite))
            print(f"\n### {DOC}:{n} `{tok}` [{kind}]")
            print("\n".join("  " + e for e in ev))
            print(f"VERDICT {v}{tag} L{n} `{tok}`")
    unused = sorted(set(overrides) - used)
    print()
    print(
        f"COUNT added lines={len(lines)} lines-with-tokens={len({r[0] for r in rows})} tokens={n_tok} "
        f"rows={len(rows)}"
    )
    print(
        "COUNT verdicts "
        + " ".join(f"{k}={counts.get(k, 0)}" for k in ("MATCH", "MISMATCH", "NOT-FOUND", "UNVERIFIABLE"))
    )
    kinds = {}
    for r in rows:
        kinds[r[2]] = kinds.get(r[2], 0) + 1
    print("COUNT kinds " + " ".join(f"{k}={kinds[k]}" for k in sorted(kinds)))
    pr964 = [r for r in rows if r[3].endswith("PR964-ONLY")]
    print(f"COUNT pr964-only={len(pr964)} " + ", ".join(f"L{r[0]} `{r[1]}`" for r in pr964))
    print(f"COUNT field-written-with-colons={len(colon)} " + ", ".join(colon))
    stale = [r for r in rows if r[3].endswith("STALE-AFTER-964")]
    print(f"COUNT stale-after-964={len(stale)} " + ", ".join(f"L{r[0]} `{r[1]}`" for r in stale))
    fails = 0
    if unused:
        fails += 1
        print(f"CHECK FAIL tokens.tsv rows never used: {unused}")
    raw = sum(len(re.findall(r"`[^`]+`", t)) for _, t in lines if not t.lstrip().startswith("```"))
    ok = raw == n_tok == len(rows)
    fails += not ok
    print(
        f"CHECK {'ok  ' if ok else 'FAIL'} reconcile: grep count of backticked tokens on added lines={raw}, "
        f"table rows={len(rows)}"
    )
    print("\nTABLE line\ttoken\tkind\tverdict\tbase citation")
    for r in rows:
        print("TABLE " + "\t".join([f"L{r[0]}", r[1], r[2], r[3], r[4]]))
    print(f"RESULT fails={fails}")
    return 1 if fails else 0


def run_check(ctx, repo, spec):
    """REV~PATHSPECS~EXPECT~PATTERN, EXPECT present|absent (git grep -E -n)."""
    rev, paths, expect, pattern = spec.split("~", 3)
    p = subprocess.run(
        ["git", "-C", repo, "grep", "-n", "-E", "-e", pattern, REVS[rev], "--", *paths.split(",")],
        capture_output=True,
        text=True,
    )
    if p.returncode not in (0, 1):
        return False, [f"git grep rc={p.returncode}: {p.stderr.strip()}"]
    hits = [x.split(":", 3)[1:] for x in p.stdout.splitlines()]
    lines = [f"{expect} /{pattern}/ in {paths} @{rev}: {len(hits)} hit(s)"]
    lines += [f"  {rev} {h[0]}:{h[1]}: {h[2].strip()[:150]}" for h in hits[:6]]
    if len(hits) > 6:
        lines.append(f"  ... {len(hits) - 6} more")
    return (bool(hits) if expect == "present" else not hits), lines


def eval_claim(ctx, repo, row, doc):
    """(verdict or None if the row is inconsistent, evidence, reason)"""
    out = []
    try:
        n = int(row["line"])
    except ValueError:
        return None, out, f"bad line {row['line']!r}"
    if not (0 < n <= len(doc)) or row["anchor"] not in doc[n - 1]:
        return None, out, f"anchor not on {DOC}:{n} at head"
    out.append(f'doc {DOC}:{n} @head: "{row["anchor"]}"')
    failed = []
    for spec in row["checks"].split(" ;; ") if row["checks"] != "-" else []:
        ok, lines = run_check(ctx, repo, spec)
        out += [("  ok   " if ok else "  FAIL ") + lines[0]] + ["       " + x for x in lines[1:]]
        if not ok:
            failed.append(lines[0])
    v = row["verdict"]
    if v not in ("MATCH", "MISMATCH", "UNVERIFIABLE", "PR964-ONLY"):
        return None, out, f"bad verdict {v!r}"
    if failed:
        return None, out, f"check failed: {failed[0]}"
    if v != "UNVERIFIABLE" and row["checks"] == "-":
        return None, out, f"verdict {v} needs at least one check"
    return v, out, ""


def cmd_claims(repo, tsv):
    ctx, rows = make_ctx(repo), read_tsv(tsv)
    doc = show(repo, "head", DOC).split("\n")
    added = {n for n, _ in added_lines(repo)}
    fails, counts, table = 0, {}, []
    for row in rows:
        v, out, reason = claim_reason(ctx, repo, row, doc, added)
        print(f"\n### {row['id']} {DOC}:{row['line']} [{row['verdict']}] {row['note']}")
        print("\n".join(out))
        if v is None:
            fails += 1
            print(f"CHECK FAIL {row['id']}: {reason}")
        else:
            counts[v] = counts.get(v, 0) + 1
            print(f"CHECK ok   {row['id']} {v}")
            cites = re.findall(r"^\s+(\w+) ((?:crates|docs)/[\w/.-]+:\d+):", "\n".join(out), re.M)
            cite = "; ".join(f"{p} @{r}" for r, p in cites[:4]) or "-"
            table.append("\t".join([row["id"], f"L{row['line']}", row["anchor"], v, cite]))
    print("\nCTABLE id\tline\tclaim\tverdict\tcitations")
    for t in table:
        print("CTABLE " + t)
    print()
    print(
        f"COUNT claims={len(rows)} "
        + " ".join(f"{k}={counts.get(k, 0)}" for k in ("MATCH", "MISMATCH", "UNVERIFIABLE", "PR964-ONLY"))
    )
    print(f"RESULT fails={fails}")
    return 1 if fails else 0


def claim_reason(ctx, repo, row, doc, added):
    """(verdict or None, evidence, reason) for one claims.tsv-shaped row, incl. the added-line rule."""
    v, out, reason = eval_claim(ctx, repo, row, doc)
    if row["line"].isdigit() and int(row["line"]) not in added:
        v, reason = None, f"line {row['line']} is not an added/changed line"
    return v, out, reason


def cmd_ccontrols(repo, tsv):
    ctx, rows, fails = make_ctx(repo), read_tsv(tsv), 0
    doc = show(repo, "head", DOC).split("\n")
    added = {n for n, _ in added_lines(repo)}
    for row in rows:
        v, out, reason = claim_reason(ctx, repo, row, doc, added)
        print(f"\n### claim control {row['id']} {DOC}:{row['line']} {row['note']}")
        print("\n".join(out))
        if v is not None:
            fails += 1
            print(f"CHECK FAIL claim control {row['id']} passed; it must FAIL")
        elif row["expect_reason"] not in reason:
            fails += 1
            print(f"CHECK FAIL claim control {row['id']} failed for another reason: {reason}")
        else:
            print(f"CONTROL FAIL {row['id']}: {reason}")
            print(f"CHECK ok   claim control {row['id']} FAILs for the expected reason")
    print(f"\nCOUNT claim-controls={len(rows)} failed-as-expected={len(rows) - fails}")
    print(f"RESULT fails={fails}")
    return 1 if fails else 0


def cmd_controls(repo, tsv):
    ctx, rows, fails = make_ctx(repo), read_tsv(tsv), 0
    for r in rows:
        v, tag, ev = judge(ctx, r["kind"], r["token"], r["arg"])
        print(f"\n### control {r['id']} `{r['token']}` [{r['kind']}] {r['note']}")
        print("\n".join("  " + e for e in ev))
        got = v + tag
        ok = got == r["expect"]
        fails += not ok
        print(f"CONTROL {r['id']} verdict {got}")
        print(f"CHECK {'ok  ' if ok else 'FAIL'} control {r['id']} expected {r['expect']}, got {got}")
    print(f"\nCOUNT controls={len(rows)} as-expected={len(rows) - fails}")
    print(f"RESULT fails={fails}")
    return 1 if fails else 0


def main(argv):
    cmds = {"tokens": cmd_tokens, "claims": cmd_claims, "controls": cmd_controls, "ccontrols": cmd_ccontrols}
    if len(argv) == 4 and argv[1] in cmds:
        return cmds[argv[1]](argv[2], argv[3])
    print(__doc__.split("\n\n")[1], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
