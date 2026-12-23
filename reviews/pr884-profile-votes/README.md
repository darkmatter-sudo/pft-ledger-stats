# PR #884 review: Python readers of validator-profile block certificates

Independent Linux review of [postfiatorg/postfiatl1v2 PR #884](https://github.com/postfiatorg/postfiatl1v2/pull/884)
by kwandoletcher, "python: read blocks of a validator profile chain". Prepared by an AI coding agent operated by
darkmatter-sudo. Scope: whether the Python SDK (`compact_votes.block_voters` / `accepting_voters`), the PQ wallets
(`pq_wallet.snapshot`, `pq_browser`) and the uptime observer read a validator-profile block certificate (a
`precommit` reference instead of its own votes) safely. Only a disposable six-validator loopback devnet is used: its
keys are generated in the scratch dir by the PR's own fixture tool. No live node, validator or sentry, key, wallet or
public RPC is touched; every test, the rehearsal and the readers run in throwaway containers with `--network none`.

| pin | commit |
|---|---|
| PR head | `87640fce2c32ee3cd20f9cc7ae11478226e41601` |
| PR base (`main` when the review was requested, = merge base) | `804fdb674699c5e39db2355158d9ca9dfe2c9676` |
| host | Ubuntu 22.04.5, 4 CPUs, 7.8 GiB, Docker 29.1.3 |
| test image | local `python:3.12-slim` + the host's git (read-only bind), Python 3.12.15, pytest 9.0.3 (`pip --require-hashes -r requirements-test.txt`) |
| build image | local `rust:1.95.0-bookworm`, `cargo build --locked --release`, 1 job, 4 GiB cap |

## Files

| file | what |
|---|---|
| `review-run.sh` | the runner, 9 steps: 1 pins, API state, exact six-file diff, no Rust/Cargo change; 2 hash-locked venv; 3 targeted red/green; 4 full `python/tests` at both pins; 5 adversarial cases; 6 mutants; 7 head build; 8 rehearsal (2 unpatched attempts, then the graded run); 9 main vs PR readers at every height. Ends with `RESULT fails=N` (N = failed `CHECK` lines) |
| `edge_pr884.py` | 22 adversarial cases on its own fixture (registry, certificate, signer position, quorum, precommit); PR reader vs main reader per case |
| `mutants_pr884.py` | 15 mutants, each removes one validation rule the PR adds; runs the PR's new test file against each and restores the file byte for byte |
| `poll_patch.py` | review-only patch of the rehearsal's pre-existing height-4 wait loop (finding F2); applied only for the graded rehearsal, reverted after |
| `readers_pr884.py` | reads every block of the finished rehearsal through the base tree and the head tree (offline `postfiat-node rpc --data-dir` on the stopped validator-5) and prints the per-height table |
| `fresh-clone.sh` | anonymous clone of this repo at a pin, `sha256sum -c`, anonymous postfiatl1v2 clone, the cloned runner end to end, every file of this folder as a pinned raw URL (HTTP 200, byte-identical), the review URL |
| `SHA256SUMS` | every other file of this folder at the commit that adds it |
| `logs/f2-unpatched-dev05.log`, `logs/f2-unpatched-dev06.log` | raw stdout/stderr of two unpatched dev rehearsals (same command as step 8, head build, `--network none`, scratch dir mounted at `/s`) that hit F2 |
| `logs/01-fresh-clone.log` | the recorded transcript (added in the commit after the pinned one), with the runner's out dir under `logs/01-out/` |

Run: `bash fresh-clone.sh <commit> [<review id>]` or `bash review-run.sh <postfiatl1v2 clone> <new dir> <new dir>`.

## Deviations (disclosed up front)

- **Node build profile.** The `postfiat-node` crate alone is compiled at `opt-level=1`
  (`--config 'profile.release.package.postfiat-node.opt-level=1'`); every dependency keeps the release profile.
  At the default level its rustc was cgroup-OOM-killed under the 4 GiB cap this 8 GiB host allows. The PR changes
  no Rust, so the binary only drives the devnet; its speed, not its behaviour, depends on this.
- **Rehearsal wait loop.** The pinned rehearsal can fail before it reaches the PR's code (finding F2, intermittent):
  2 of the 4 unpatched attempts made on this host before the recorded run failed in that loop
  (`logs/f2-unpatched-dev05.log`, `logs/f2-unpatched-dev06.log`; the other two passed). The graded rehearsal runs
  with `poll_patch.py`, which only retries that loop's `verify-blocks` error until the script's own 180 s deadline.
  The recorded run also makes two unpatched attempts (step 8a, informational, not graded) and prints their outcome.
- **Environment-only test failures.** 6 tests of the full suite fail at both pins in this container: 5 need `cargo`
  (4 call it directly, 1 through `scripts/release-assemble` -> `scripts/generate-cargo-sbom`) and 1 needs the GitHub
  CLI `gh` (the CI job installs Rust; the container has neither). They are identical at
  base and head and are listed with their reasons in the transcript.

## Results

Every number below is graded by a `CHECK` line of `review-run.sh` unless marked (info); the recorded values are in
`logs/01-fresh-clone.log` and its out dir `logs/01-out/`.

| step | result |
|---|---|
| 1 diff scope | exactly the six pinned files, +267 -10, 0 Rust/Cargo files; PR open at `87640fce`, merge base = base |
| 3 targeted | head: 28/28 pass; base + copied test: collection fails (`block_voters` missing); base with main's readers shimmed in: the same 28 fail -> 28 base-fail/head-pass (`logs/01-out/targeted-*.txt`) |
| 4 full suite | head passes exactly 28 more tests than base, 0 regressions; (info) dry run: base 1720 passed / 6 failed / 5 skipped, head 1748 / 6 / 5, the 6 identical and environment-only (see Deviations) |
| 5 adversarial | 22 cases (registry 5, certificate 4, signer position 4, quorum 3, precommit 6): 21 as expected, 1 finding E21 = F1 (`logs/01-out/edge-cases.md`) |
| 6 mutants | 15 mutants, each removing one validation rule the PR adds: 15/15 killed by the PR's new tests (`logs/01-out/mutants.md`) |
| 7 build | `postfiat-node` + `validator_profile_network` at head, `--locked --release`, features `new-devnet-accounts` |
| 8 rehearsal | disposable six-validator devnet: all six histories matched at all 8 heights; the PR's new check read 5/6/6/6 votes at heights 1/4/7/8 (ML-DSA-87 epochs 1-2, SLH-DSA-SHA2-256s epoch 3) (`logs/01-out/rehearsal-stdout.txt`) |
| 9 readers | every height 1-8 of that chain: PR SDK reader and PR uptime observer read >= quorum voters and agree; main's readers refuse every height (`invalid compact certificate registry`: main only accepts ML-DSA-65 keys); `pq_wallet.snapshot` main error, PR ok (`logs/01-out/readers.md`) |

## Findings

- **F1 (low): a commit without `precommit_qc` raises `KeyError`, not `ValueError`.** `block_voters` reads
  `header["consensus_v2_commit"]["precommit_qc"]` (`python/postfiat_rpc/compact_votes.py` line 109 at the head)
  after checking only that the commit is non-empty, so a block whose certificate names a precommit but whose commit
  carries only `prepare_qc` raises `KeyError: 'precommit_qc'`. Every other malformed input in the 22 cases is refused
  with the SDK's `ValueError`, which `accepting_voters` callers and the uptime observer expect. Reproduce: case E21 of
  `edge_pr884.py` (step 5). Suggested fix: `qc = header["consensus_v2_commit"].get("precommit_qc")` and raise
  `ValueError` when it is missing, plus one test case.
- **F2 (pre-existing, not in this PR): the rehearsal's height-4 catch-up loop treats a half-written store as fatal.**
  `scripts/devnet-validator-profile-check` lines 1176-1182 at the head (from #568, unchanged here) call
  `verify-blocks` on validator-5 while it is still writing its first synced block; on this host that call failed
  in 2 of 4 unpatched dev attempts ("receipt ... appears 1 time(s) in receipts but 0 time(s) in blocks", "ordered batch
  journal length 1 does not match checkpoint prefix 0 plus block count 0") and the loop raised before its 180 s
  deadline. `poll_patch.py` shows a retry-until-deadline fix. Reproduce: step 8a of the runner (intermittent).
