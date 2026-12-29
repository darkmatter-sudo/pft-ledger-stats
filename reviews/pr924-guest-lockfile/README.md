# PR #924 review: A666 guest lockfile guard + pft-lane-export identity re-record

Independent Linux review of [postfiatorg/postfiatl1v2 PR #924](https://github.com/postfiatorg/postfiatl1v2/pull/924)
("Repair the two guest identity checks on main", goodalexander).

| pin | SHA |
|---|---|
| PR head reviewed | `3b4fade6b05e6aa5e3f8afe4d717aa17c7517023` |
| PR base | `54008568a9aa9d16df99868efcf5c53701b4bb91` |
| merge base (main the identity is recorded for) | `94c646f8d5d78326f53bfbe6d4aad1f0712c04f5` |
| A666 candidate source commit | `16d41b5ddd9a3a19921c8304dd1e658ba1f0a721` |
| bundle code (PIN) | `b1b78b9ea8fc9d575b3c40043bb408ac8dcd279e` |

Scope: lockfile and metadata checks, identity records and the public CI runs. Nothing is built for SP1: no ELF
rebuild, no proof, no keys, no node. The candidate rebuild itself is left to the PR's `open-reserve-proof-kit` job,
whose result at the head is read from the public check-runs API.

## Files

| file | what |
|---|---|
| `review.sh` | the evidence script (CHECK lines, `RESULT fails=N`) |
| `lockcmp.py` | Cargo.lock parser: package sets, checksums, dependency closure (stdlib only) |
| `fresh-clone.sh` | anonymous clone of this repo at PIN, sha256 of the bundle, then one `review.sh` run |
| `logs/01-fresh-clone-review.log` | the single recorded run (fresh clone at PIN, 40 CHECK ok, 0 FAIL) |
| `logs/out/` | everything `review.sh` wrote: `lockfile.diff`, `orig.lock`, `repl.lock`, `pkgsets.json`, `meta-*.err`, `mutant-*.diff`, `identity-fields.txt`, `run-*-identity.txt`, `head-checks.txt`, `pr-files.txt` |
| `SHA256SUMS` | sha256 of every file above |

Reproduce (needs rustup toolchain 1.95.0, git, curl, jq, python3; `gh` signed in only for the job-log lines):

```
git clone https://github.com/postfiatorg/postfiatl1v2 l1v2
curl -sO https://raw.githubusercontent.com/darkmatter-sudo/pft-ledger-stats/b1b78b9ea8fc9d575b3c40043bb408ac8dcd279e/reviews/pr924-guest-lockfile/fresh-clone.sh
bash fresh-clone.sh b1b78b9ea8fc9d575b3c40043bb408ac8dcd279e l1v2 work
```

## Claims (log = `logs/01-fresh-clone-review.log`)

| # | PR claim / card item | result | log lines |
|---|---|---|---|
| 1 | head, base, merge base and source commit pinned; 8 files changed | confirmed | 25-41 |
| 2 | source-commit guest lock lacks 18 packages (x509-parser, p384, rsa and what they bring in) | confirmed: 301 vs 319 packages, +18 / -0, all 18 in the dependency closure of x509-parser+p384+rsa (only `reserve-proof-types` pulls them in) | 46-78 |
| 3 | the other 301 packages are unchanged | confirmed: 0 checksum and 0 source differences; `lockfile.diff` has 201 added and 0 removed lines | 47, 69, 73 |
| 4 | replacement pins data-encoding 2.11.1 | confirmed | 53, 71, 78 |
| 5 | data-encoding 2.12.0 published 28 Dec 2026 21:35:33 UTC | confirmed (crates.io created_at 2026-12-28T21:35:33.484914Z; 2.11.1 2026-08-03) | 81-85 |
| 6 | source-commit lock fails `cargo +1.95.0 metadata --locked` (red) | confirmed: rc 101, "cannot update the lock file" | 88-89 |
| 7 | the PR's lock passes it (green) and is not rewritten | confirmed: rc 0, byte-identical afterwards | 90-92 |
| 8 | guard stops an incomplete lock (mutant M1: x509-parser block deleted) | confirmed: rc 101 | 95-98 |
| 9 | guard stops a version bump with a stale checksum (M2: 2.12.0 + 2.11.1 checksum) | confirmed: rc 101, "checksum ... changed" | 99-102 |
| 10 | guard limitation (M3: 2.12.0 with its real crates.io checksum) | rc 0: `metadata --locked` proves the lock is complete and consistent, not that it equals the recorded build's lock | 103-106 |
| 11 | committed ELF sha256 = program-info.json = releases.json latest; vkey the same in both; inventory entry matches | confirmed: `76c834f0…b90e`, `0x007b5c4f…a33e` | 114-122, 132 |
| 12 | every changed program-info.json field, old -> new | elf_sha256, program_vkey, source_commit (f9cf859 -> 94c646f8); 13 other fields unchanged | 125-129 |
| 13 | unchanged `cargo_lock_sha256` is still right | confirmed: equals `programs/pft-lane-export/Cargo.lock` at 94c646f8 (and at f9cf859) | 123-124 |
| 14 | releases.json appends one release, earlier entries and empty verifier_pins unchanged | confirmed: 31 -> 32 | 130-131 |
| 15 | runs 52386245662 and 52400269974 built 94c646f8 and failed only at "Compare with the committed identity" | confirmed (unauthenticated API) | 135-146 |
| 16 | releases.json artifact ids/digests are those runs' artifacts | confirmed | 139-146 |
| 17 | both runs rebuilt `76c834f0…` twice (build-a = build-b) with key `0x007b5c4f…`, against committed `c4101db5…` | confirmed from the job logs (signed-in `gh`, read-only) | 147-157 |
| 18 | at the PR head `open-reserve-proof-kit` and `build-lane-export-identity` pass | confirmed (check-runs API; `test` was still in progress) | 159-180 |

Not checked here (outside the card): that data-encoding 2.12.0 is the cause of the ELF change, and the PR body's
statement that the completed lock holds every version compiled in run 52379105641; both need an SP1 rebuild or that
job's compile list.

## Deviations

- Job log lines (claim 17) come from `gh run view --log`: GitHub serves Actions logs only to signed-in users. The
  script prints `SKIP` for that step without `gh`; all other checks use anonymous endpoints.
- The A666 lock is compared at the PR head; main has moved on to `0a6e617e` since, which the PR does not include.
