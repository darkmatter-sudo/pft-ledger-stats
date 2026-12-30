#!/usr/bin/env python3
"""Spec-vs-code checker for postfiatl1v2 PR #917 (stdlib + git only).

Reads one markdown spec at a pinned revision of a local postfiatl1v2 clone and
reports, for every citation in it:

  PATH    backticked repo path            -> FOUND <blob> / NOT FOUND
  IDENT   backticked code identifier      -> FOUND file:line (+ files) / NOT FOUND
  EXT     identifier named after an external `owner/repo` on the same line
          (precedent, not searched in this repo)
  TERM    backticked token in a table row or with spaces/punctuation
          (spec vocabulary, not searched)
  ID      COB-n / FPAY-n citation         -> DEFINED file:line "title" topic=...
                                             / UNDEFINED
  LINK    relative markdown link          -> OK / NOT FOUND (path or #anchor)
  URL     external link                   -> HTTP status; GitHub blob #Lx-Ly
          anchors are checked for line count and the cited symbol

External fetches go through a fetch record (JSON). `--record FILE` fetches and
writes it; `--offline FILE` replays it without network access.
"""

import argparse
import hashlib
import json
import re
import subprocess
import sys
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime, timezone

SPEC_ID_FILES = {"COB": "docs/specs/cobalt-v2.md", "FPAY": "docs/specs/fastpay-v2.md"}
BACKTICK = re.compile(r"`([^`\n]+)`")
# COB-1–COB-21 (en dash, hyphen or "to") is a range; anything else a single ID.
ID_RANGE = re.compile(r"\b(COB|FPAY)-(\d+)`?\s*(?:–|-|to)\s*`?(?:\1-)?(\d+)\b")
ID_ONE = re.compile(r"\b(COB|FPAY)-(\d+)\b")
DEF_LINE = re.compile(r"^\*\*(COB|FPAY)-(\d+)\.\s*(.*?)\*\*")
INLINE_LINK = re.compile(r"(?<!!)\[([^\]]*)\]\(([^)\s]+)\)")
REF_LINK = re.compile(r"\[([^\]]+)\]\[([^\]]+)\]")
REF_DEF = re.compile(r"^\[([^\]]+)\]:\s*(\S+)\s*$")
OWNER_REPO = re.compile(r"^[A-Za-z0-9-]+/[A-Za-z0-9_.-]+$")
IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{2,}$")
PATHLIKE = re.compile(r"^[\w.-]+(?:/[\w.-]+)+\.[A-Za-z0-9]+$")
GH_BLOB = re.compile(
    r"^https://github\.com/([^/]+)/([^/]+)/blob/([^/]+)/([^#]+?)(?:#L(\d+)(?:-L(\d+))?)?$"
)
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
STOP = set(
    "about above after again against also because before being below between both "
    "cannot could does doing during each every from further have having here itself "
    "only other same should some such than that their them then there these they "
    "this those through under until very what when where which while will with "
    "would your must never into onto upon within without".split()
)


def git(repo, *args):
    return subprocess.run(
        ["git", "-C", repo, *args], check=True, capture_output=True, text=True
    ).stdout


def git_ok(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True).returncode == 0


def show(repo, rev, path):
    return git(repo, "show", f"{rev}:{path}")


def slugify(text):
    """Python-Markdown toc default slugify (what mkdocs uses for #anchors)."""
    text = re.sub(r"`|\*\*|\*|_(?=\w)|\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^\w\s-]", "", text).strip().lower()
    return re.sub(r"[-\s]+", "-", text)


def heading_slugs(markdown):
    seen, out, fence = {}, set(), False
    for line in markdown.splitlines():
        if line.lstrip().startswith("```"):
            fence = not fence
            continue
        m = None if fence else HEADING.match(line)
        if not m:
            continue
        base = slugify(m.group(2))
        n = seen.get(base, 0)
        out.add(base if n == 0 else f"{base}_{n}")
        seen[base] = n + 1
    return out


def expand_ids(line):
    """All COB/FPAY IDs cited on one line, ranges expanded inclusively."""
    ids, spans = [], []
    for m in ID_RANGE.finditer(line):
        lo, hi = int(m.group(2)), int(m.group(3))
        ids += [f"{m.group(1)}-{n}" for n in range(lo, hi + 1)]
        spans.append(m.span())
    for m in ID_ONE.finditer(line):
        if not any(a <= m.start() < b for a, b in spans):
            ids.append(f"{m.group(1)}-{m.group(2)}")
    return ids


def definitions(text):
    """ID -> (line, title, section text) for `**ID. Title.**` lines only."""
    lines = text.splitlines()
    starts = [(i, DEF_LINE.match(l)) for i, l in enumerate(lines)]
    starts = [(i, m) for i, m in starts if m]
    out = {}
    for k, (i, m) in enumerate(starts):
        end = starts[k + 1][0] if k + 1 < len(starts) else len(lines)
        out[f"{m.group(1)}-{m.group(2)}"] = (
            i + 1,
            m.group(3).rstrip(". "),
            "\n".join(lines[i:end]),
        )
    return out


def words(text):
    return {w for w in re.findall(r"[a-z]{5,}", text.lower()) if w not in STOP}


ITEM = re.compile(r"^\s*(?:[*-]|\d+\.)\s")


def block_start(lines, idx):
    """First line (0-based) of the bullet, list item or paragraph holding idx."""
    a = idx
    while a > 0 and lines[a - 1].strip() and not ITEM.match(lines[a]):
        a -= 1
    return a


def sentence_at(lines, idx, token):
    """The sentence of the block holding line idx that cites token."""
    a = block_start(lines, idx)
    b = idx
    while b + 1 < len(lines) and lines[b + 1].strip() and not ITEM.match(lines[b + 1]):
        b += 1
    text = " ".join(l.strip() for l in lines[a : b + 1])
    for sent in re.split(r"(?<=[.!?])\s+(?=[A-Z*(\[`])", text):
        if re.search(rf"\b{re.escape(token)}\b", sent):
            return sent
    return text


def topic(claim, section):
    shared = sorted(words(claim) & words(section))
    label = "MATCH" if len(shared) >= 3 else ("WEAK" if shared else "NONE")
    return label, shared


def external_spans(line, refdefs):
    """Spans of link texts whose target is an external URL."""
    spans = []
    for m in INLINE_LINK.finditer(line):
        if m.group(2).startswith(("http://", "https://")):
            spans.append(m.span(1))
    for m in REF_LINK.finditer(line):
        if refdefs.get(m.group(2), (0, ""))[1].startswith(("http://", "https://")):
            spans.append(m.span(1))
    return spans


def classify_tokens(line, in_table, external=False, ext_spans=()):
    """Yield (kind, token) for every backticked token on a spec line.

    A token is EXT when it sits in the text of an external link, or follows a
    backticked `owner/repo` earlier in the same paragraph or list item (the
    caller carries `external` across wrapped lines)."""
    for m in BACKTICK.finditer(line):
        tok = m.group(1).strip()
        if OWNER_REPO.match(tok) and "." not in tok.split("/")[-1]:
            external = True
            yield "OWNER", tok
            continue
        if any(a <= m.start() < b for a, b in ext_spans):
            yield "EXT", tok
            continue
        if ID_ONE.search(tok):
            continue
        if PATHLIKE.match(tok):
            yield "PATH", tok
        elif external:
            yield "EXT", tok
        elif in_table or not IDENT.match(tok):
            yield "TERM", tok
        else:
            yield "IDENT", tok


def find_ident(repo, rev, ident, exclude):
    try:
        out = git(repo, "grep", "-n", "-w", "-I", "-F", ident, rev, "--", ".", f":!{exclude}")
    except subprocess.CalledProcessError:
        return None
    hits = []
    for line in out.splitlines():
        _, path, num, _ = line.split(":", 3)
        hits.append((path, int(num)))
    hits.sort(key=lambda h: (not h[0].startswith("crates/"), h[0], h[1]))
    return hits


def in_code(path):
    return path.startswith("crates/")


class Fetcher:
    """Fetches external URLs, or replays a fetch record (--offline)."""

    def __init__(self, offline=None):
        self.offline = offline
        self.records = {}
        if offline:
            with open(offline) as f:
                self.records = {r["url"]: r for r in json.load(f)["records"]}

    def get(self, url, keep=None):
        if self.offline is not None:
            rec = self.records.get(url)
            if rec is None:
                return {"url": url, "status": "NOT_RECORDED"}
            return rec
        rec = {"url": url, "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
        body, status, tries = b"", None, 0
        for tries in range(1, 4):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "pr917-speccheck/1"})
                with urllib.request.urlopen(req, timeout=30) as r:
                    status, body = r.status, r.read()
                break
            except urllib.error.HTTPError as e:
                status = e.code
                break
            except (urllib.error.URLError, TimeoutError) as e:
                status = f"ERROR {type(e).__name__}"
        rec.update(status=status, tries=tries, bytes=len(body), sha256=hashlib.sha256(body).hexdigest())
        if keep:
            lines = body.decode("utf-8", "replace").splitlines()
            lo, hi = keep
            rec["line_count"] = len(lines)
            rec["lines"] = {str(n): lines[n - 1] for n in range(lo, min(hi, len(lines)) + 1)}
        self.records[url] = rec
        return rec

    def dump(self, path):
        with open(path, "w") as f:
            json.dump({"records": [self.records[u] for u in sorted(self.records)]}, f, indent=1, sort_keys=True)
            f.write("\n")


def check_url(fetcher, url, label):
    """One URL. GitHub blob anchors also need the cited symbol in range."""
    m = GH_BLOB.match(url)
    page = fetcher.get(url)
    res = {"url": url, "status": page["status"]}
    if not m or not m.group(5):
        res["result"] = "OK" if page["status"] == 200 else "FAIL"
        return res
    owner, repo, ref, path, lo, hi = m.groups()
    lo = int(lo)
    hi = int(hi) if hi else lo
    raw = f"https://raw.githubusercontent.com/{owner}/{repo}/{ref}/{path}"
    rec = fetcher.get(raw, keep=(lo, hi))
    symbol = label.split("::")[-1] if label else ""
    if not IDENT.match(symbol or ""):
        symbol = ""
    res.update(raw=raw, raw_status=rec["status"], lines=f"L{lo}-L{hi}", symbol=symbol or None)
    if rec["status"] != 200:
        res["result"] = "FAIL"
    elif rec.get("line_count", 0) < hi:
        res["result"] = f"ANCHOR PAST EOF ({rec.get('line_count')} lines)"
    elif symbol and not any(re.search(rf"\b{re.escape(symbol)}\b", t) for t in rec["lines"].values()):
        res["result"] = f"ANCHOR MOVED ({symbol} not in L{lo}-L{hi})"
    else:
        res["result"] = "OK" if page["status"] == 200 else "FAIL"
    return res


def check(repo, rev, spec_path, fetcher, spec_rev=None):
    spec = show(repo, spec_rev or rev, spec_path)
    lines = spec.splitlines()
    spec_dir = spec_path.rsplit("/", 1)[0]
    defs, rows = {}, []
    for prefix, path in SPEC_ID_FILES.items():
        try:
            defs[prefix] = (path, definitions(show(repo, rev, path)))
        except subprocess.CalledProcessError:
            defs[prefix] = (path, {})
    refdefs = {}
    for n, line in enumerate(lines, 1):
        m = REF_DEF.match(line)
        if m:
            refdefs[m.group(1)] = (n, m.group(2))
    ident_cache, url_labels, external = {}, {}, False
    for n, line in enumerate(lines, 1):
        if not line.strip() or ITEM.match(line):
            external = False
        if REF_DEF.match(line):
            continue
        in_table = line.lstrip().startswith("|")
        for kind, tok in classify_tokens(line, in_table, external, external_spans(line, refdefs)):
            if kind == "OWNER":
                external = True
                continue
            row = {"kind": kind, "token": tok, "spec_line": n}
            if kind == "PATH":
                row["result"] = "FOUND" if git_ok(repo, "cat-file", "-e", f"{rev}:{tok}") else "NOT FOUND"
            elif kind == "IDENT":
                if tok not in ident_cache:
                    ident_cache[tok] = find_ident(repo, rev, tok, spec_path)
                hits = ident_cache[tok]
                code = [h for h in hits or [] if in_code(h[0])]
                if code:
                    row["result"] = "FOUND"
                    row["first"] = f"{code[0][0]}:{code[0][1]}"
                    row["files"] = len({h[0] for h in code})
                elif hits:
                    row["result"] = "NOT FOUND IN crates/"
                    row["first"] = f"{hits[0][0]}:{hits[0][1]}"
                else:
                    row["result"] = "NOT FOUND"
            else:
                row["result"] = "NOT SEARCHED"
            rows.append(row)
        singles = set(expand_ids(ID_RANGE.sub("", line)))
        for cid in expand_ids(line):
            prefix = cid.split("-")[0]
            path, table = defs[prefix]
            row = {"kind": "ID", "token": cid, "spec_line": n}
            if cid in table:
                dline, title, section = table[cid]
                if cid in singles:
                    label, shared = topic(sentence_at(lines, n - 1, cid), section)
                else:
                    label, shared = "RANGE", []
                row.update(result="DEFINED", where=f"{path}:{dline}", title=title, topic=label, shared=shared)
            else:
                row["result"] = "UNDEFINED"
            rows.append(row)
        targets = [(m.group(1), m.group(2)) for m in INLINE_LINK.finditer(line)]
        for text, ref in REF_LINK.findall(line):
            if ref in refdefs:
                url_labels.setdefault(refdefs[ref][1], (text.strip("`"), n))
                targets.append((text, None))
            else:
                rows.append({"kind": "LINK", "token": f"[{text}][{ref}]", "spec_line": n, "result": "UNDEFINED REF"})
        for text, target in targets:
            if target is None:
                continue
            if target.startswith(("http://", "https://")):
                url_labels.setdefault(target, (text.strip("`"), n))
                continue
            rows.append(check_relative(repo, rev, spec_dir, target, n))
    for url in sorted({u for _, u in refdefs.values()} | set(url_labels)):
        label, first = url_labels.get(url, ("", None))
        res = check_url(fetcher, url, label)
        res.update(kind="URL", token=url, spec_line=first)
        rows.append(res)
    return rows


def check_relative(repo, rev, spec_dir, target, n):
    path, _, anchor = target.partition("#")
    parts = []
    for p in (spec_dir + "/" + path).split("/") if path else spec_dir.split("/"):
        if p == "..":
            parts.pop()
        elif p and p != ".":
            parts.append(p)
    full = "/".join(parts) if path else None
    row = {"kind": "LINK", "token": target, "spec_line": n, "resolved": full}
    if full and not git_ok(repo, "cat-file", "-e", f"{rev}:{full}"):
        row["result"] = "NOT FOUND (path)"
    elif anchor and full and anchor not in heading_slugs(show(repo, rev, full)):
        row["result"] = f"NOT FOUND (#{anchor})"
    else:
        row["result"] = "OK"
    return row


def render(rows):
    out = []
    for r in rows:
        head = f"{r['kind']:<5} spec:L{r.get('spec_line') or '-':<4} {r['token']}"
        if r["kind"] == "ID" and r["result"] == "DEFINED":
            tail = f"DEFINED {r['where']} \"{r['title']}\" topic={r['topic']} shared={','.join(r['shared']) or '-'}"
        elif r["kind"] == "IDENT" and r["result"] == "FOUND":
            tail = f"FOUND {r['first']} ({r['files']} files in crates/)"
        elif r["kind"] == "IDENT" and "first" in r:
            tail = f"{r['result']} (only {r['first']})"
        elif r["kind"] == "URL":
            tail = f"http={r['status']}"
            if "raw" in r:
                tail += f" raw_http={r['raw_status']} {r['lines']} symbol={r['symbol'] or '-'}"
            tail += f" -> {r['result']}"
        else:
            tail = r["result"]
        out.append(f"{head} -> {tail}" if r["kind"] != "URL" else f"{head} {tail}")
    return out


def summary(rows):
    counts = {}
    for r in rows:
        key = f"{r['kind']} {r['result'].split(' (')[0]}"
        counts[key] = counts.get(key, 0) + 1
    weak = sum(1 for r in rows if r.get("topic") in ("WEAK", "NONE"))
    return [f"COUNT {k}: {v}" for k, v in sorted(counts.items())] + [f"COUNT ID topic WEAK/NONE: {weak}"]


def findings(rows):
    bad = ("NOT FOUND", "UNDEFINED", "FAIL", "ANCHOR")
    return [r for r in rows if r["result"].startswith(bad) or r.get("topic") in ("WEAK", "NONE")]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True, help="local postfiatl1v2 clone")
    ap.add_argument("--rev", required=True, help="commit SHA to check")
    ap.add_argument("--spec", default="docs/specs/validator-set-changes-live-v1.md")
    ap.add_argument("--spec-rev", help="read the spec from this commit (default --rev)")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--record", help="fetch external URLs and write this fetch record")
    g.add_argument("--offline", help="replay this fetch record, no network")
    ap.add_argument("--json", help="also write rows as JSON here")
    a = ap.parse_args(argv)
    rev = git(a.repo, "rev-parse", "--verify", a.rev + "^{commit}").strip()
    spec_rev = git(a.repo, "rev-parse", "--verify", (a.spec_rev or a.rev) + "^{commit}").strip()
    fetcher = Fetcher(offline=a.offline)
    rows = check(a.repo, rev, a.spec, fetcher, spec_rev)
    print(f"REV {rev} SPEC {a.spec}@{spec_rev} MODE {'offline' if a.offline else 'record'}")
    for line in render(rows) + summary(rows):
        print(line)
    print(f"FINDINGS {len(findings(rows))}")
    if a.record:
        fetcher.dump(a.record)
    if a.json:
        with open(a.json, "w") as f:
            json.dump(rows, f, indent=1, sort_keys=True)
            f.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
