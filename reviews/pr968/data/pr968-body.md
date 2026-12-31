## Summary

Adds the merged-`main` (`e066ca43`) real-`ext4` before/after verification record (`docs/evidence/cobalt-v2-main-e066ca43-2026-12-31.md`) and raw JSON artifacts (`benchmarks/cobalt-v2-main-e066ca43-2026-12-31/`) for the three degraded Cobalt v2 scenarios from Issue #925 Item #2 (`full_pruned_50_amend_20tps`, `full_pruned_100_amend_20tps`, and `fault_max_flood_confirmed_20tps`, plus same-box real-ext4 `off_20tps` baseline).

### Key Results (`e066ca43` on Real `ext4` vs `82ada8a9` Pre-#962 Baseline)

| Scenario | Build & Disk | Finality p50 / p95 (vs `off_20tps`) | Honest Cobalt CPU | Cobalt Disk Writes (`write_bytes`) | Cobalt Blocks | Listed / Ratified |
|---|---|---:|---:|---:|---:|---:|
| `full_pruned_50_amend_20tps` | `82ada8a9` (`tmpfs`) | +8.0% / +2.9% | 150.6–151.9 s | 0.0 MB (`tmpfs`) | 421/540 | **0 / 50 (stalled)** |
| `full_pruned_50_amend_20tps` | **`e066ca43` (`ext4`)** | **+7.8% / -0.4%** | **3.8–4.3 s** (`35–40×` faster) | 449.4–694.8 MB | **375/375** | **2 / 52 (PASS)** |
| `full_pruned_100_amend_20tps` | `82ada8a9` (`tmpfs`) | +8.4% / -0.6% | 241.1–242.3 s | 0.0 MB (`tmpfs`) | 341/538 | **0 / 100 (stalled)** |
| `full_pruned_100_amend_20tps` | **`e066ca43` (`ext4`)** | **+8.7% / -1.9%** | **5.4–6.1 s** (`39–45×` faster) | 800.5–949.1 MB | **369/369** | **2 / 102 (PASS)** |
| `fault_max_flood_confirmed_20tps` | `82ada8a9` (`tmpfs`) | +11.9% / +3.7% | 101.0–225.1 s | 0.0 MB (`tmpfs`) | 499–542/542 | **0 / 0 (stalled)** |
| `fault_max_flood_confirmed_20tps` | **`e066ca43` (`ext4`)** | **+7.9% / +5.8%** | **9.1–10.4 s** (`10–25×` faster) | **772.0–865.9 MB** | **388/388** | **0 / 0 (stalled — caveat)** |

- **Populated stores (`50` & `100` finished slots) pass on real `ext4`:** PR #962 eliminated the CPU cliff (`35–45×` faster), restored `100%` L1 block tracking and `2/2` amendment ratification, and kept L1 payment finality well within `< +20%`.
- **Honest confirmed-flood caveat reproduced on `main` (`e066ca43`):** Under continuous confirmed `3.50 MiB` (`MAX_CHECK_BYTES`) `CHECK` flooding (`1,250` frames / `4,593.4 MB` / `53` reconnects from `validator-5`), honest CPU dropped `10–25×` and L1 payments stayed well inside `< +20%`, **but Cobalt amendment ratification still stalled (`0/2`)** due to `~7.6 MiB` single-piece v4 snapshot ext4 fsync amplification (`772.0–865.9 MB`/validator, `~4.13 GB` aggregate) combined with `72.86–144.38 MB`/validator Cobalt TCP sync saturation (`charge_drops = 0`).

### Validation & Pre-PR Review
- Timestamped pre-run predictions recorded before execution (`2026-12-31T12:49:30Z`) and preserved verbatim.
- `python3 scripts/test-validator-doctor-invocations`: `test_validator_doctor_invocations=ok failures=0`.
- **Triple-GO on frozen commit `53d416a4`:** Hostile Neon (`GO`), read-only Kimi (`GO`), Z.AI GLM-5.4 (`GO`), verifying all 4 raw JSON files, binary (`KiB`/`MiB`) vs decimal (`MB`) conversions, percentage deltas, and absolute `COBALT_LOAD_OUT_DIR` reproduction command.
