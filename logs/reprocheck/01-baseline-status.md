# reprocheck status

SUMMARY reports=30 A_pass=23 B_ok=3 open=4 (DRIFT=1 MISSING_INPUT=3)

| report | class | status | committed sha256 | detail |
|---|---|---|---|---|
| `REPORT.md` | A | PASS | `e35afa36b72eac7b` | byte-identical (sha256 + cmp) |
| `acctchurn/REPORT.md` | A | PASS | `7fd1599e8a4e9ffe` | byte-identical (sha256 + cmp) |
| `acctflags/REPORT.md` | A | PASS | `c30b4f7cdb63b125` | byte-identical (sha256 + cmp) |
| `dormancy/report/REPORT.md` | A | PASS | `ea7648e61037a41c` | byte-identical (sha256 + cmp) |
| `dunl/report/REPORT.md` | A | PASS | `b3d247955a1547c1` | byte-identical (sha256 + cmp) |
| `endpoints/report/REPORT.md` | A | PASS | `0e69d9e8a19dda3b` | byte-identical (sha256 + cmp) |
| `govern/report/REPORT.md` | A | PASS | `15e0ddca9b50596f` | byte-identical (sha256 + cmp) |
| `growth/REPORT.md` | B | B_OK | `9a494311385cd833` | hand-written narrative: no script in the repo writes growth/REPORT.md (analyze_growth.py/charts_growth.py emit growth.json, hourly.csv, sizing.csv and PNGs only); its figures are quoted from growth/data/final/growth.json, which the CMD rebuilds byte-identically (analyze_growth.py --check prints IDENTICAL) and SHA256SUMS pins |
| `hashverify/REPORT.md` | A | PASS | `467307e0a3a6f4ba` | byte-identical (sha256 + cmp) |
| `issued/report/REPORT.md` | A | PASS | `43acacca2e776166` | byte-identical (sha256 + cmp) |
| `keyposture/REPORT.md` | A | PASS | `428f2dcdc88b167b` | byte-identical (sha256 + cmp) |
| `memattr/REPORT.md` | A | PASS | `baa157c89633f8a0` | byte-identical (sha256 + cmp) |
| `nftflow/REPORT.md` | A | PASS | `7685986a88b2d62a` | byte-identical (sha256 + cmp) |
| `nunl/report/REPORT.md` | A | MISSING_INPUT | `624995629a3c207d` | data/nunl/final/nunl.jsonl exists but is not tracked (not a committed input) |
| `objlife/REPORT.md` | B | B_OK | `232245543328b2d2` | hand-written narrative: no script in the repo writes objlife/REPORT.md (added by hand in d252c53, citing committed files by line); its numbers come from objlife/data/analysis.json and transitions.csv, which the CMD rebuilds byte-identically from the committed A/B/tx data and SHA256SUMS pins |
| `payflow/REPORT.md` | A | PASS | `2d15c636492346c1` | byte-identical (sha256 + cmp) |
| `rewardflow/report/REPORT.md` | A | MISSING_INPUT | `c44f887af7919b6c` | data/rewardflow/data.jsonl exists but is not tracked (not a committed input) |
| `roundtime/REPORT.md` | A | PASS | `6d76248109aa1f89` | byte-identical (sha256 + cmp) |
| `senders/REPORT.md` | A | PASS | `40b3931f0ecb9032` | byte-identical (sha256 + cmp) |
| `skiplist/REPORT.md` | A | PASS | `8d01440a0657dbea` | byte-identical (sha256 + cmp) |
| `state/report/REPORT.md` | A | PASS | `53aaaa6be06a241c` | byte-identical (sha256 + cmp) |
| `statereplay/REPORT.md` | A | PASS | `ee7ef2fc2c9be275` | byte-identical (sha256 + cmp) |
| `txflow/report/REPORT.md` | A | DRIFT | `eee514f6127ff78a` | first differing line 1 (committed 40 lines, rebuilt 40) |
| `txhygiene/report/REPORT.md` | A | PASS | `7bc5e76a4ee59b19` | byte-identical (sha256 + cmp) |
| `txmix/report/REPORT.md` | A | PASS | `0f4a0164514127dd` | byte-identical (sha256 + cmp) |
| `valdomain/REPORT.md` | B | B_OK | `b3f956ef24aaf115` | hand-written narrative: no script in the repo writes valdomain/REPORT.md (verify_valdomain.py writes only report/results.json, table.md, validators.csv); those three files, which carry its figures, rebuild byte-identically offline with the CMD from the committed valdomain/data/run-01 and are pinned here |
| `validators/report/REPORT.md` | A | PASS | `c0b6f7af5e802939` | byte-identical (sha256 + cmp) |
| `valsig/report/REPORT.md` | A | PASS | `1433d10e0931c1cc` | byte-identical (sha256 + cmp) |
| `vhsaudit/report/REPORT.md` | A | PASS | `c215ced4b9cfc9dc` | byte-identical (sha256 + cmp) |
| `vlatency/report/REPORT.md` | A | MISSING_INPUT | `fe59509052fbcbef` | data/vlatency/vl.jsonl exists but is not tracked (not a committed input) |
