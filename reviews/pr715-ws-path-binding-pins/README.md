# PR #715 post-merge check: WebSocket path admission and binding pins, three trees

Independent, offline verification of [postfiatorg/postfiatl1v2 PR #715](https://github.com/postfiatorg/postfiatl1v2/pull/715)
("Restrict wallet WebSocket upgrades and reject conflicting message key bindings"; merge
`2b5ab3c497a9f7193976f35ac0d2d899b438e1eb`, first parent `786cf95b4681b403a6a742390d1aa609478a198d`, PR head
`cdb4a779efc2e738eebfc5ef4313891c4a0c13cb`) on three trees, including current `main`
`95356afcc07af5f745e388700a3ac894e097b6f8` (2026-12-13), which is after the `server.js` rewrite of
[PR #725](https://github.com/postfiatorg/postfiatl1v2/pull/725) (merge `545b5e74`, content commit `3ce43bfe0`, log 01 L15).
Prepared by an AI coding agent operated by darkmatter-sudo.

All tests ran in throwaway containers with `--network none` and the tree mounted read-only: `node:22-bookworm-slim`
(node v22.24.0) and `python:3.12-slim` (Python 3.12.15, pytest 9.0.3, from `requirements-test.txt` installed with
`--require-hashes`). The only server started is each tree's own `wallet-proxy/proxy-test-fixture.js` on 127.0.0.1 inside the
container. No live wallet proxy, node, wallet, key or RPC endpoint was used; the full 66-file wallet-proxy suite is out of
scope. The node container on the test host was only read with `docker inspect` before and after (log 01 L4, L562-563).

**Result: 74/74 checks pass (`RESULT fails=0`, log 01 L565). All four claims hold on the merge commit and on current main;
#725 moved the path check (server.js L1798 -> L1788) but kept it as the first gate of the upgrade handler.**

## Files

| file | what |
|---|---|
| `review-run.sh` | the recorded runner, steps 1-7 below; prints `CHECK ok/FAIL` lines and `RESULT fails=N` |
| `claims.sh` | claim table: 27 fixed strings located on parent / merge / main, printed as `sha:file:line` |
| `tests/ws_paths.js` | claim A: 18 raw-HTTP upgrade cases (11 paths, full pool, slot control) against the tree's own proxy fixture |
| `tests/binding_cek_xwing.js` | claims B, C, D in JavaScript: 41 cases, real ML-DSA-65 and X-Wing keys generated in-process |
| `tests/binding_cek_py.py` | claims B, C (and the pre-existing width check) in Python: 41 cases, real ML-DSA-65 (dilithium-py) |
| `mutate.py` | four hand mutants for scratch copies of main; refuses unless the old text occurs exactly once |
| `fresh-clone.sh` | anonymous re-check: clone this repo at a pinned commit, `sha256sum -c`, re-run `review-run.sh`, raw URLs |
| `logs/01-review-run.log` | recorded run 1 (2026-12-13T15:49:48Z - 15:52:15Z), runner at `d34bc230bfb3e0661249edba79e1b4af48f1c7e5` |
| `SHA256SUMS` | sha256 of every other file in this folder |

The fresh-clone transcript (`logs/02-fresh-clone.log`) is added in a later, log-only commit, so it is not listed in
`SHA256SUMS` of the commit it checks.

## 1. Claim table (log 01 L26-65)

`sha:file:line` per tree (parent `786cf95b`, merge `2b5ab3c4`, main `95356afc`). "absent" = the line does not exist.

| claim | implementing line | parent | merge | main | log 01 |
|---|---|---|---|---|---|
| A | `WS_UPGRADE_PATHS = new Set(['/', '/rpc', '/ws'])` | absent | server.js:1722 | server.js:1710 | L28 |
| A | raw `req.url.split('?', 1)[0]` path check | absent | server.js:1798 | server.js:1788 | L29 |
| A | order in the upgrade handler: path < origin < first 429 < `handleUpgrade` | - | L1798 < L1803 < L1817 < L1837 | L1788 < L1795 < L1800 < L1804 | L58, L62 |
| B (JS) | default pin store / `bindingPins` option | absent | message-protocol.js:1482 / 1486 | 1482 / 1486 | L30-31 |
| B (JS) | signature check, then rollback (1533), conflict (1537), pin advance (1539) | sig 1518, rest absent | 1526, 1533, 1537, 1539 | 1526, 1533, 1537, 1539 | L33-37, L64 |
| B (JS) | digest = SHA-256 of the canonical encoded binding | absent | message-protocol.js:1531 | 1531 | L34 |
| B (Py) | default pin store / `binding_pins` keyword | absent | message_protocol.py:1973 / 1984 | 1973 / 1984 | L38-39 |
| B (Py) | signature check, lock (2027), rollback (2029), conflict (2033), pin advance (2035) | sig 2011, rest absent | 2022, 2027, 2029, 2033, 2035 | same lines | L40-44, L64 |
| C (JS) | `requireCekCommitment = true` default | absent (`= false`) | message-protocol.js:1685 | 1685 | L45 |
| C (JS) | missing unless explicit `false` (1784); length (1787); present commitment verified (1848) | absent | 1784, 1787, 1848 | 1784, 1787, 1848 | L46-48 |
| C (Py) | `require_cek_commitment: bool = True` default | absent (`= False`) | message_protocol.py:2195 | 2195 | L49 |
| C (Py) | missing unless `is not False` (2265); length (2267); present commitment verified (2319) | absent | 2265, 2267, 2319 | 2265, 2267, 2319 | L50-52 |
| D (JS) | `binding.xwing_public_key.length !== XWING_PUBKEY_BYTES` in verify | absent | message-protocol.js:1495 | 1495 | L53 |
| D context (Py) | same width check in Python verify, already on the parent | message_protocol.py:1988 | 1999 | 1999 | L54 |

`CLAIMS rows=27 parent_present=3 merge_present=27 main_present=27` (L55, checked L57).

## 2. Focused checks named by the card (log 01 L84-130)

| command | merge | main |
|---|---|---|
| `node --test wallet-proxy/test_message_protocol.js wallet-proxy/test_p0_crash_and_resource_caps.js` | exit 0, 2 files pass, 0 fail (L100) | exit 0, 2 pass, 0 fail (L123) |
| `PYTHONPATH=python pytest -q python/tests/test_message_protocol*.py` | 39 passed, 20 subtests passed (L103) | 39 passed, 20 subtests passed (L126) |
| `python scripts/test-message-protocol-vectors.py` | exit 0, PASSED, 11 vectors (L106) | exit 0, PASSED (L129) |

`node --test` counts files; each file runs its own cases and exits non-zero on the first failure.
The vectors script reports `protoc_roundtrip=skipped-no-protoc` (no protoc in the image; its stdlib checks all ran).

## 3. Out-of-tree adversarial tests (log 01 L132-490)

Each suite prints one `CASE <id> ... expect=... got=... -> PASS|FAIL` line and exits with the number of failures.
Expected parent RED sets are fixed in `review-run.sh` and must match exactly: RED only where #715 added the claim.

| suite | parent | merge | main |
|---|---|---|---|
| `ws_paths.js` (18) | 9 FAIL = `P04 P05 P06 P07 P08 P10 P11 F04 F05` (L250-251) | 18/18 (L371) | 18/18 (L488) |
| `binding_cek_xwing.js` (41) | 12 FAIL = `B1 B2 C1 D7 E3 F0 F2 F3 KP1 KS1 X1 X2` (L252-253) | 41/41 (L372) | 41/41 (L489) |
| `binding_cek_py.py` (41) | 10 FAIL = `B1 B2 C1 D7 E3 F0 F2 F3 KP1 KS1` (L254-255) | 41/41 (L373) | 41/41 (L490) |

Parent exit codes equal the failed expectations (9 / 12 / 10, L240, L256), so RED is assertions, not crashes.
Controls that must pass on every tree (checked per tree): `S01`, `CTRL1` (JS, Py), `KP0`/`KS0` (JS, Py), `X0` (JS, Py).

**Claim A paths** (raw request target, `Origin` allowed, pool 64): `/` `/rpc` `/ws` `/rpc?x=1` -> 101; `/rpc/` `//rpc`
`/%2e%2e/rpc` `/./rpc` `/RPC` `/rpc#x` `/other` -> 404. **Full pool** (`MAX_WS_CONNECTIONS=2`, both held): `/rpc` and `/`
-> 429, `/other` and `/%2e%2e/rpc` -> 404 (F03-F06). **Slot control** S01: pool of 1, three `/other` upgrades, then `/rpc`
-> 101, so a refused path never holds a slot.

**Claim B cases**, each with its own pin store: A1-A2 identical replay (bytes and object); B1 same epoch with another
X-Wing key, B2 same epoch with a changed signed `created_at`, B3 original still accepted afterwards; C0 forward rotation
0 -> 1, C1 rollback 1 -> 0; D1-D7 bad signatures (empty store, higher epoch 5, same-epoch conflict) leave the store
byte-identical, then valid replay passes and a valid conflict is still refused; E1-E3 other chain / other account are
independent while the first account stays pinned; F0-F3 store persisted to JSON and restored keeps replay / conflict /
rollback behaviour.

**Claim C cases** for PRIVATE (`KP*`) and SEALED (`KS*`): commitment present (control), absent with default options
(refused, new), absent with explicit require (refused), absent in explicit legacy mode (opens), wrong 32-byte commitment
in default and legacy mode, 31- and 33-byte commitments in legacy mode (all refused before body decryption).

**Claim D cases**: validly signed bindings whose `key_id` is recomputed over a 1215- or 1216+1-byte X-Wing key. On the
parent the JS verifier accepted both (X1, X2 RED); merge and main refuse them with `xwing_public_key must be 1216 bytes`.
Python already refused them on the parent (L54), so its X1/X2 are GREEN on all three trees.

## 4. Mutants on main (log 01 L492-559)

`mutate.py --check` first confirms each mutant's old text occurs exactly once on main. Each mutant is applied to a scratch
copy (`cp -a` of the subdirectory), never to the tree.

| mutant | change | out-of-tree result | tree's own test (informational) | log 01 |
|---|---|---|---|---|
| M1 (JS) | drop `if (!WS_UPGRADE_PATHS.has(...)) return refuse(404);` | ws 9 FAIL incl. P11, F04, F05 (exit 9) - killed | `test_p0_crash_and_resource_caps.js` exit 1 | L498-514 |
| M2 (JS) | drop the same-epoch digest comparison (epoch compared without the binding hash) | js 4 FAIL: B1 B2 D7 F2 (exit 4) - killed | `test_message_protocol.js` exit 1 | L515-527 |
| M3 (Py) | `if digest != known[1]:` -> `if False:` (epoch without binding hash) | py 4 FAIL: B1 B2 D7 F2 (exit 4) - killed | `test_message_protocol.py` exit 1 | L528-540 |
| M4 (Py) | `require_cek_commitment: bool = True` -> `False` | py 2 FAIL: KP1 KS1 (exit 2) - killed | `test_message_protocol.py` exit 1 | L541-551 |

After the mutants: main worktree `git diff`/`status` clean and the three source blobs equal the `HEAD` blobs (L552-555);
all three suites re-run on clean main: 18/18, 41/41, 41/41 (L556-559).

## 5. Discrepancies and notes

- **No defect found** in #715 or in its state on main; no PR comment was posted and no security finding is pending.
- Under M1, `//rpc` gets 400 from a later check in main's upgrade handler instead of 101, while the other six bad paths
  upgrade with 101 (L503-511). For those six, the path check is the only gate.
- `requirements-test.txt` differs between merge and main only by `pyyaml==6.0.3` (added on main, log 01 L77-79); one venv
  built from main's file is used for all three trees. `package-lock.json` is identical on all three (L68-74).
- The Python suite uses a deterministic full-size KEM stand-in for `xwing_encap_fn`/`xwing_decap_fn`, as the tree's own
  tests do (the Python module takes the KEM as a callable). Signatures in both suites are real ML-DSA-65 with
  throwaway in-process keys that are never written to disk.
- Network use: only `npm ci` (lockfile) and `pip install --require-hashes` in step 3; everything else is `--network none`.

## Reproduce

```sh
git clone https://github.com/postfiatorg/postfiatl1v2.git l1v2
reviews/pr715-ws-path-binding-pins/review-run.sh l1v2 "$(mktemp -d)/scratch"   # needs docker; ends with RESULT fails=0
# or, end to end from an anonymous clone of this repo at a pinned commit:
reviews/pr715-ws-path-binding-pins/fresh-clone.sh <pft-ledger-stats commit>
```
