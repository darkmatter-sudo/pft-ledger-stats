"""Item map of postfiatorg/postfiatl1v2 PR #964 ("cobalt v2: close seven review follow-ups from PRs #955,
#956, and #957") at the card head: for each of the seven follow-ups, the production functions (file:line
of `fn`, function end, and how many lines of base..head diff fall inside the function) and the regression
tests (file:line, test target, whether the test exists at base). Test names come from the PR body's
seven-item table; the two names the body gives that no longer exist at head are mapped to their head
successors (renamed in 4a1a766d and 1e5eec93, see the PR conversation) and reported as RENAMED. Tests that
later review rounds added for an item are companions. A mapped function with 0 diff lines is one the body
cites that the later rounds left unchanged at head.

Read-only: `git show` / `git diff` / `git grep` on a local clone, `gh pr view` for the body.
Usage: python3 map_pr964.py <postfiatl1v2 clone> <out.tsv>
Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
"""

import re
import subprocess
import sys

HEAD = "1e5eec933113491f38e8627f893045993298547b"
BASE = "e066ca43528ac9e77a64a7e3576026af0212b0f9"
BODY_PIN = "169512b2be820fa66a44f9d289dc329635d890bb"  # commit the PR body's table links to

NET = "crates/network/src/cobalt_v2.rs"
BLK = "crates/consensus_cobalt/src/v2/blocks.rs"
SLT = "crates/consensus_cobalt/src/v2/slots.rs"
SST = "crates/consensus_cobalt/src/v2/start_state.rs"
SYN = "crates/consensus_cobalt/src/v2/sync.rs"

# item -> (source follow-up, kind, production [(file, fn name)], tests [(body name, head name or None, role)])
ITEMS = [
    (
        "1",
        "#955 #1 COB-20 K-scaled allowance only for members",
        "production",
        [
            (NET, "gets_scaled_charges"),
            (NET, "set_view_members"),
            (NET, "set_coin_participants"),
            (NET, "set_active_coin_keys"),
            (NET, "meter_stranger"),
        ],
        [
            ("followup_955_1_only_members_get_k_scaled_allowance", None, "body"),
            (
                "connection_point_allowances_scale_with_active_coin_keys_removal_and_restart",
                None,
                "body (updated)",
            ),
            (
                "review_964_point2_coin_holder_outside_view_keeps_k_scaled_allowance",
                None,
                "companion r1 point 2",
            ),
            (
                "review_964_r2_point2a_non_view_coin_holder_remembers_penalty_across_disconnect",
                None,
                "companion r2 point 2a",
            ),
        ],
    ),
    (
        "2",
        "#955 #2 COB-20 multi-subset holder + 5-round catch-up burst",
        "test-only",
        [],
        [
            (
                "followup_955_2_multi_subset_and_five_round_catchup_hits_queue_depth_64",
                "followup_955_2_multi_subset_and_five_round_catchup_exceeds_old_512_limit",
                "body",
            )
        ],
    ),
    (
        "3",
        "#955 #3 COB-20 downward K removal rescales scores",
        "production",
        [(NET, "update_config"), (NET, "rescale_for_config")],
        [("followup_955_3_downward_k_removal_rescales_honest_member_score_proportionally", None, "body")],
    ),
    (
        "4",
        "#956 #1 COB-11 may_vote U_cap >= 255*P coupling per due PQ setting",
        "production",
        [
            (BLK, "eval_pq_block_transition"),
            (BLK, "unknown_due_changes"),
            (BLK, "unknown_effective_changes"),
            (BLK, "may_vote"),
        ],
        [
            ("followup_956_1_may_vote_abstains_on_pq_quota_coupling_violation", None, "body"),
            (
                "review_964_point3_illegal_pq_step_and_pair_remembered_across_later_blocks_and_replay",
                None,
                "companion r1 point 3",
            ),
        ],
    ),
    (
        "5",
        "#956 #2 COB-11 PQ proof step checked against the value in force",
        "production",
        [
            (SLT, "setting_transition_allowed_with_in_force"),
            (SLT, "advance_in_force"),
            (SLT, "tick_batch"),
            (SLT, "pq_in_force_context"),
            (SLT, "mark_block_final_at"),
            (BLK, "genesis"),
        ],
        [
            (
                "followup_956_2_in_force_step_rule_prevents_4_to_8_to_16_in_one_block",
                "followup_956_2_sequential_4_to_8_to_16_applies_identically_in_one_or_two_blocks",
                "body",
            ),
            ("followup_956_2_slots_engine_checks_pq_proof_step_against_in_force_value", None, "body"),
            (
                "review_964_r2_point1_single_open_change_per_pq_setting_and_restart_parity",
                None,
                "companion r2 point 1",
            ),
        ],
    ),
    (
        "6",
        "#956 #3 COB-11 invalid ratified setting sets rules_known = false",
        "production",
        [(SLT, "apply")],
        [
            ("followup_956_3_out_of_range_ratified_setting_sets_rules_known_false", None, "body"),
            (
                "review_964_r2_point3_slot_state_apply_sets_rules_known_false_on_illegal_pq_step_and_out_of_range",
                None,
                "companion r2 point 3",
            ),
        ],
    ),
    (
        "7",
        "#957 #1 apply_post_c_block skips trust-view decode when empty",
        "production",
        [(SST, "apply_post_c_block")],
        [("followup_957_1_apply_post_c_block_skips_trust_view_decode_when_empty", None, "body")],
    ),
]
# PR files whose functions are expected to appear somewhere in the map (others are reported, not failed)
UNUSED_OK = {SYN}

fails = 0


def check(ok, text):
    global fails
    print(("CHECK ok   " if ok else "CHECK FAIL ") + text)
    if not ok:
        fails += 1


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True).stdout


def fn_spans(src, name):
    """All 1-based (start, end) spans of `fn name`; end = first later line equal to the same indent + '}'."""
    lines = src.split("\n")
    rx = re.compile(r"^(\s*)(?:pub(?:\([a-z]+\))? )?(?:const )?fn " + re.escape(name) + r"\b")
    out = []
    for i, line in enumerate(lines):
        m = rx.match(line)
        if not m:
            continue
        ind = m.group(1)
        end = next((j for j in range(i + 1, len(lines)) if lines[j] == ind + "}"), None)
        out.append((i + 1, end + 1 if end is not None else None))
    return out


def new_side_changed(repo, path):
    """Set of head line numbers added/changed in base..head for path (from -U0 hunk headers)."""
    changed = set()
    for line in git(repo, "diff", "-U0", BASE, HEAD, "--", path).split("\n"):
        m = re.match(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", line)
        if m:
            start, n = int(m.group(1)), int(m.group(2) or "1")
            changed.update(range(start, start + n))
    return changed


def target_of(path):
    crate = {
        "network": "postfiat-network",
        "consensus_cobalt": "postfiat-consensus-cobalt",
        "node": "postfiat-node",
    }[path.split("/")[1]]
    if "/tests/" in path and path.startswith("crates/node/tests/"):
        return f"{crate} --test {path.rsplit('/', 1)[1][:-3]}"
    return f"{crate} --lib"


def find_test(repo, rev, name):
    out = subprocess.run(
        ["git", "-C", repo, "grep", "-n", "-E", r"fn " + name + r"\(", rev, "--", "crates"],
        capture_output=True, text=True,
    ).stdout  # fmt: skip
    hits = [h[len(rev) + 1 :] for h in out.split("\n") if h]
    return [(h.split(":")[0], int(h.split(":")[1])) for h in hits]


def main():
    if len(sys.argv) != 3:
        print("usage: map_pr964.py <postfiatl1v2 clone> <out.tsv>", file=sys.stderr)
        sys.exit(2)
    repo, out_tsv = sys.argv[1], sys.argv[2]
    print(f"pr964 item map - head {HEAD} base {BASE} (PR body table pinned to {BODY_PIN})")
    body = subprocess.run(
        ["gh", "pr", "view", "964", "-R", "postfiatorg/postfiatl1v2", "--json", "body", "-q", ".body"],
        capture_output=True, text=True,
    ).stdout  # fmt: skip
    check(len(body) > 1000, f"PR body fetched ({len(body)} chars)")
    hdr = "item source kind role what head_file:line fn_end diff_lines_in_fn target at_base note"
    rows = [tuple(hdr.split())]
    files_cache, changed_cache, used_files = {}, {}, set()
    for item, source, kind, prods, tests in ITEMS:
        print(f"\n## item {item}: {source} ({kind})")
        if kind == "production":
            check(len(prods) > 0, f"item {item}: production functions listed")
        else:
            check(len(prods) == 0, f"item {item}: test-only (no production function mapped)")
        any_changed = False
        for path, name in prods:
            used_files.add(path)
            src = files_cache.setdefault(path, git(repo, "show", f"{HEAD}:{path}"))
            changed = changed_cache.setdefault(path, new_side_changed(repo, path))
            spans = fn_spans(src, name)
            ok = len(spans) == 1 and spans[0][1] is not None
            check(ok, f"item {item}: fn {name} defined once in {path} at head ({len(spans)} found)")
            if not ok:
                continue
            s, e = spans[0]
            n = len([x for x in changed if s <= x <= e])
            any_changed |= n > 0
            base_src = git(repo, "show", f"{BASE}:{path}")
            at_base = "yes" if fn_spans(base_src, name) else "no (new)"
            print(f"  prod {name:42s} {path}:{s}-{e}  diff lines in fn: {n}  at base: {at_base}")
            rows.append(
                (item, source, kind, "production", name, f"{path}:{s}", str(e), str(n), "-", at_base, "-")
            )
        if kind == "production":
            check(any_changed, f"item {item}: base..head changes at least one mapped production function")
        for body_name, head_name, role in tests:
            name = head_name or body_name
            if role == "body":
                check(body_name in body, f"item {item}: PR body names {body_name}")
            hits = find_test(repo, HEAD, name)
            check(len(hits) == 1, f"item {item}: test {name} defined once at head ({len(hits)} found)")
            if len(hits) != 1:
                continue
            path, line = hits[0]
            base_hits = find_test(repo, BASE, name)
            at_base = "yes" if base_hits else "no (new)"
            note = "-"
            if head_name:
                gone = find_test(repo, HEAD, body_name)
                check(not gone, f"item {item}: body name {body_name} absent at head (RENAMED -> {head_name})")
                note = f"RENAMED from body name {body_name}"
            tgt = target_of(path)
            print(f"  test {name}\n       {path}:{line}  target: {tgt}  at base: {at_base}  role: {role}")
            rows.append(
                (item, source, kind, f"test ({role})", name, f"{path}:{line}", "-", "-", tgt, at_base, note)
            )
    print("\n## PR production files not covered by any mapped function")
    prod_files = [
        f for f in git(repo, "diff", "--name-only", BASE, HEAD).split()
        if not re.search(r"(_tests\.rs|/tests\.rs|/tests/)", f)
    ]  # fmt: skip
    for f in prod_files:
        if f not in used_files:
            print(f"  {f} (changed by the later review-round commits; not one of the seven body items)"
                  if f not in UNUSED_OK else f"  {f} (expected: later review rounds)")  # fmt: skip
    with open(out_tsv, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write("\t".join(r) + "\n")
    print(f"\nwrote {len(rows) - 1} rows")
    n_items = len({r[0] for r in rows[1:]})
    check(n_items == 7, f"all 7 items have at least one row ({n_items})")
    print(f"\nRESULT fails={fails}")
    sys.exit(0 if fails == 0 else 1)


if __name__ == "__main__":
    main()
