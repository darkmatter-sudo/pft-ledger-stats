# vhsaudit: VHS agreement_1h recomputed from our own node

Record `record.ndjson.gz` (sha256 `67050f94da69c39bd3d8acd82dd4088267788d1a13f4c241a1a9ba695e076b6c`). Stream recording from 2026-11-30T08:49:42Z to 2026-11-30T23:02:42Z; 73 scheduled VHS polls every 600 s from 2026-11-30T10:59:41Z, 73 answered with HTTP 200. Verdict: **PASS** (zero unlogged ledger gaps and complete row accounting).

## Coverage

| item | value |
|---|---|
| ledgers streamed | 16914 (8493950..8510863) |
| missing indices inside logged gaps | 0 |
| **missing indices NOT inside a logged gap** | **0** |
| gap lines | 0 |
| blind intervals (disconnect / restart / stream_skip) | 0 |
| collector sessions | 1 |
| record lines | 964402 |
| VHS-style bucket candidates (hashes with >1 signing key, one per index) | 16915 |
| indices where that pick is not the validated hash | 0 |

## Classification of every (poll, validator) row

Rows = polls x validators listed = **4745** (expected 4745). `match`: our recomputation at the chosen calculation time gives exactly the VHS `missed` and `total`. `within-tolerance`: the VHS `missed` lies inside the range our recomputation gives over the tolerance family (every feasible calculation time widened by 2 s, bucket size within +-1). `mismatch`: outside it. `not-observed`: the poll failed or the bucket window was not fully recorded by our node. See README for the derivation.

| class | rows | share |
|---|---|---|
| match | 4745 | 100.00% |
| within-tolerance | 0 | 0.00% |
| mismatch | 0 | 0.00% |
| not-observed | 0 | 0.00% |
| **sum** | **4745** | 100% |

Sensitivity to the first-seen allowance (same rows, allowance in seconds):

| allowance | match | within-tolerance | mismatch | not-observed |
|---|---|---|---|---|
| 0 s | 4420 | 0 | 325 | 0 |
| 2 s | 4745 | 0 | 0 | 0 |
| 5 s | 4745 | 0 | 0 | 0 |

## VHS calculation times

VHS recalculates every 3600 s; a changed answer between two polls brackets one calculation. All observed changes share one phase: **yes**.

<details><summary>per-poll calculation-time range</summary>

| poll | requested | bucket calculated in | width |
|---|---|---|---|
| 0 | 2026-11-30T10:59:41Z | 2026-11-30T10:09:42Z .. 2026-11-30T10:09:43Z | 1.1 s |
| 1 | 2026-11-30T11:09:41Z | 2026-11-30T11:09:42Z .. 2026-11-30T11:09:43Z | 1.1 s |
| 2 | 2026-11-30T11:19:42Z | 2026-11-30T11:09:42Z .. 2026-11-30T11:09:43Z | 1.1 s |
| 3 | 2026-11-30T11:29:41Z | 2026-11-30T11:09:42Z .. 2026-11-30T11:09:43Z | 1.1 s |
| 4 | 2026-11-30T11:39:41Z | 2026-11-30T11:09:42Z .. 2026-11-30T11:09:43Z | 1.1 s |
| 5 | 2026-11-30T11:49:41Z | 2026-11-30T11:09:42Z .. 2026-11-30T11:09:43Z | 1.1 s |
| 6 | 2026-11-30T11:59:41Z | 2026-11-30T11:09:42Z .. 2026-11-30T11:09:43Z | 1.1 s |
| 7 | 2026-11-30T12:09:41Z | 2026-11-30T11:09:42Z .. 2026-11-30T11:09:43Z | 1.1 s |
| 8 | 2026-11-30T12:19:41Z | 2026-11-30T12:09:42Z .. 2026-11-30T12:09:43Z | 1.1 s |
| 9 | 2026-11-30T12:29:42Z | 2026-11-30T12:09:42Z .. 2026-11-30T12:09:43Z | 1.1 s |
| 10 | 2026-11-30T12:39:41Z | 2026-11-30T12:09:42Z .. 2026-11-30T12:09:43Z | 1.1 s |
| 11 | 2026-11-30T12:49:42Z | 2026-11-30T12:09:42Z .. 2026-11-30T12:09:43Z | 1.1 s |
| 12 | 2026-11-30T12:59:42Z | 2026-11-30T12:09:42Z .. 2026-11-30T12:09:43Z | 1.1 s |
| 13 | 2026-11-30T13:09:42Z | 2026-11-30T13:09:42Z .. 2026-11-30T13:09:43Z | 1.1 s |
| 14 | 2026-11-30T13:19:41Z | 2026-11-30T13:09:42Z .. 2026-11-30T13:09:43Z | 1.1 s |
| 15 | 2026-11-30T13:29:41Z | 2026-11-30T13:09:42Z .. 2026-11-30T13:09:43Z | 1.1 s |
| 16 | 2026-11-30T13:39:42Z | 2026-11-30T13:09:42Z .. 2026-11-30T13:09:43Z | 1.1 s |
| 17 | 2026-11-30T13:49:41Z | 2026-11-30T13:09:42Z .. 2026-11-30T13:09:43Z | 1.1 s |
| 18 | 2026-11-30T13:59:41Z | 2026-11-30T13:09:42Z .. 2026-11-30T13:09:43Z | 1.1 s |
| 19 | 2026-11-30T14:09:42Z | 2026-11-30T14:09:42Z .. 2026-11-30T14:09:43Z | 1.1 s |
| 20 | 2026-11-30T14:19:41Z | 2026-11-30T14:09:42Z .. 2026-11-30T14:09:43Z | 1.1 s |
| 21 | 2026-11-30T14:29:41Z | 2026-11-30T14:09:42Z .. 2026-11-30T14:09:43Z | 1.1 s |
| 22 | 2026-11-30T14:39:41Z | 2026-11-30T14:09:42Z .. 2026-11-30T14:09:43Z | 1.1 s |
| 23 | 2026-11-30T14:49:41Z | 2026-11-30T14:09:42Z .. 2026-11-30T14:09:43Z | 1.1 s |
| 24 | 2026-11-30T14:59:42Z | 2026-11-30T14:09:42Z .. 2026-11-30T14:09:43Z | 1.1 s |
| 25 | 2026-11-30T15:09:42Z | 2026-11-30T14:09:42Z .. 2026-11-30T14:09:43Z | 1.1 s |
| 26 | 2026-11-30T15:19:42Z | 2026-11-30T15:09:42Z .. 2026-11-30T15:09:43Z | 1.1 s |
| 27 | 2026-11-30T15:29:42Z | 2026-11-30T15:09:42Z .. 2026-11-30T15:09:43Z | 1.1 s |
| 28 | 2026-11-30T15:39:41Z | 2026-11-30T15:09:42Z .. 2026-11-30T15:09:43Z | 1.1 s |
| 29 | 2026-11-30T15:49:41Z | 2026-11-30T15:09:42Z .. 2026-11-30T15:09:43Z | 1.1 s |
| 30 | 2026-11-30T15:59:41Z | 2026-11-30T15:09:42Z .. 2026-11-30T15:09:43Z | 1.1 s |
| 31 | 2026-11-30T16:09:41Z | 2026-11-30T16:09:42Z .. 2026-11-30T16:09:43Z | 1.1 s |
| 32 | 2026-11-30T16:19:41Z | 2026-11-30T16:09:42Z .. 2026-11-30T16:09:43Z | 1.1 s |
| 33 | 2026-11-30T16:29:42Z | 2026-11-30T16:09:42Z .. 2026-11-30T16:09:43Z | 1.1 s |
| 34 | 2026-11-30T16:39:42Z | 2026-11-30T16:09:42Z .. 2026-11-30T16:09:43Z | 1.1 s |
| 35 | 2026-11-30T16:49:42Z | 2026-11-30T16:09:42Z .. 2026-11-30T16:09:43Z | 1.1 s |
| 36 | 2026-11-30T16:59:41Z | 2026-11-30T16:09:42Z .. 2026-11-30T16:09:43Z | 1.1 s |
| 37 | 2026-11-30T17:09:41Z | 2026-11-30T17:09:42Z .. 2026-11-30T17:09:43Z | 1.1 s |
| 38 | 2026-11-30T17:19:42Z | 2026-11-30T17:09:42Z .. 2026-11-30T17:09:43Z | 1.1 s |
| 39 | 2026-11-30T17:29:41Z | 2026-11-30T17:09:42Z .. 2026-11-30T17:09:43Z | 1.1 s |
| 40 | 2026-11-30T17:39:41Z | 2026-11-30T17:09:42Z .. 2026-11-30T17:09:43Z | 1.1 s |
| 41 | 2026-11-30T17:49:42Z | 2026-11-30T17:09:42Z .. 2026-11-30T17:09:43Z | 1.1 s |
| 42 | 2026-11-30T17:59:42Z | 2026-11-30T17:09:42Z .. 2026-11-30T17:09:43Z | 1.1 s |
| 43 | 2026-11-30T18:09:41Z | 2026-11-30T17:09:42Z .. 2026-11-30T17:09:43Z | 1.1 s |
| 44 | 2026-11-30T18:19:41Z | 2026-11-30T18:09:42Z .. 2026-11-30T18:09:43Z | 1.1 s |
| 45 | 2026-11-30T18:29:41Z | 2026-11-30T18:09:42Z .. 2026-11-30T18:09:43Z | 1.1 s |
| 46 | 2026-11-30T18:39:41Z | 2026-11-30T18:09:42Z .. 2026-11-30T18:09:43Z | 1.1 s |
| 47 | 2026-11-30T18:49:41Z | 2026-11-30T18:09:42Z .. 2026-11-30T18:09:43Z | 1.1 s |
| 48 | 2026-11-30T18:59:41Z | 2026-11-30T18:09:42Z .. 2026-11-30T18:09:43Z | 1.1 s |
| 49 | 2026-11-30T19:09:41Z | 2026-11-30T18:09:42Z .. 2026-11-30T18:09:43Z | 1.1 s |
| 50 | 2026-11-30T19:19:41Z | 2026-11-30T19:09:42Z .. 2026-11-30T19:09:43Z | 1.1 s |
| 51 | 2026-11-30T19:29:41Z | 2026-11-30T19:09:42Z .. 2026-11-30T19:09:43Z | 1.1 s |
| 52 | 2026-11-30T19:39:41Z | 2026-11-30T19:09:42Z .. 2026-11-30T19:09:43Z | 1.1 s |
| 53 | 2026-11-30T19:49:41Z | 2026-11-30T19:09:42Z .. 2026-11-30T19:09:43Z | 1.1 s |
| 54 | 2026-11-30T19:59:42Z | 2026-11-30T19:09:42Z .. 2026-11-30T19:09:43Z | 1.1 s |
| 55 | 2026-11-30T20:09:41Z | 2026-11-30T19:09:42Z .. 2026-11-30T19:09:43Z | 1.1 s |
| 56 | 2026-11-30T20:19:41Z | 2026-11-30T20:09:42Z .. 2026-11-30T20:09:43Z | 1.1 s |
| 57 | 2026-11-30T20:29:41Z | 2026-11-30T20:09:42Z .. 2026-11-30T20:09:43Z | 1.1 s |
| 58 | 2026-11-30T20:39:41Z | 2026-11-30T20:09:42Z .. 2026-11-30T20:09:43Z | 1.1 s |
| 59 | 2026-11-30T20:49:42Z | 2026-11-30T20:09:42Z .. 2026-11-30T20:09:43Z | 1.1 s |
| 60 | 2026-11-30T20:59:41Z | 2026-11-30T20:09:42Z .. 2026-11-30T20:09:43Z | 1.1 s |
| 61 | 2026-11-30T21:09:41Z | 2026-11-30T20:09:42Z .. 2026-11-30T20:09:43Z | 1.1 s |
| 62 | 2026-11-30T21:19:41Z | 2026-11-30T21:09:42Z .. 2026-11-30T21:09:43Z | 1.1 s |
| 63 | 2026-11-30T21:29:42Z | 2026-11-30T21:09:42Z .. 2026-11-30T21:09:43Z | 1.1 s |
| 64 | 2026-11-30T21:39:42Z | 2026-11-30T21:09:42Z .. 2026-11-30T21:09:43Z | 1.1 s |
| 65 | 2026-11-30T21:49:41Z | 2026-11-30T21:09:42Z .. 2026-11-30T21:09:43Z | 1.1 s |
| 66 | 2026-11-30T21:59:41Z | 2026-11-30T21:09:42Z .. 2026-11-30T21:09:43Z | 1.1 s |
| 67 | 2026-11-30T22:09:41Z | 2026-11-30T21:09:42Z .. 2026-11-30T21:09:43Z | 1.1 s |
| 68 | 2026-11-30T22:19:41Z | 2026-11-30T22:09:42Z .. 2026-11-30T22:09:43Z | 1.1 s |
| 69 | 2026-11-30T22:29:41Z | 2026-11-30T22:09:42Z .. 2026-11-30T22:09:43Z | 1.1 s |
| 70 | 2026-11-30T22:39:41Z | 2026-11-30T22:09:42Z .. 2026-11-30T22:09:43Z | 1.1 s |
| 71 | 2026-11-30T22:49:41Z | 2026-11-30T22:09:42Z .. 2026-11-30T22:09:43Z | 1.1 s |
| 72 | 2026-11-30T22:59:41Z | 2026-11-30T22:09:42Z .. 2026-11-30T22:09:43Z | 1.1 s |

</details>

## Per validator

Counts over all polls; `max |dmissed|` = largest |our missed - VHS missed| on observed rows. Differences describe what our node saw versus what VHS reported; they are not a judgement of any validator or of the VHS operators.

| validator (master key) | domain (VHS) | match | within-tolerance | mismatch | not-observed | max |dmissed| |
|---|---|---|---|---|---|---|
| `nHB28WprRt...` | pf-chika2.ligaya.online | 73 | 0 | 0 | 0 | 0 |
| `nHB6Zc7mhr...` | pft.permanentupperclass.com | 73 | 0 | 0 | 0 | 0 |
| `nHB81Ssiws...` | framatrading.com | 73 | 0 | 0 | 0 | 0 |
| `nHBAToXoTH...` | app.w.ai | 73 | 0 | 0 | 0 | 0 |
| `nHBM2nzq3p...` | jollydinger.com | 73 | 0 | 0 | 0 | 0 |
| `nHBPPh2sRY...` | driftwoodcoffee.xyz | 73 | 0 | 0 | 0 | 0 |
| `nHBRLUW3tR...` | pleasegivemetheairdrop.xyz | 73 | 0 | 0 | 0 | 0 |
| `nHBTv4UpxU...` | pf-minis2.kiryuuki.space | 73 | 0 | 0 | 0 | 0 |
| `nHBVTAUpHE...` | pftmeech.xyz | 73 | 0 | 0 | 0 | 0 |
| `nHBWFVzxVY...` | qwerky2233.github.io | 73 | 0 | 0 | 0 | 0 |
| `nHBYKjxjbz...` | pft.hit0ri.xyz | 73 | 0 | 0 | 0 | 0 |
| `nHBb2uHHY8...` | iopo545454-del.github.io | 73 | 0 | 0 | 0 | 0 |
| `nHBcLEB4S6...` | sendoeth.com | 73 | 0 | 0 | 0 | 0 |
| `nHBcLk5r1D...` | paperlantern.cloud | 73 | 0 | 0 | 0 | 0 |
| `nHBcnQZ9a9...` | pft.g.money | 73 | 0 | 0 | 0 | 0 |
| `nHBgZupJsp...` | moonli.me | 73 | 0 | 0 | 0 | 0 |
| `nHBmj7zUY2...` | dex3333.github.io | 73 | 0 | 0 | 0 | 0 |
| `nHBoG3rHaf...` | goodalexander.com | 73 | 0 | 0 | 0 | 0 |
| `nHBtS3cC2U...` | pft.zomdeifel.net | 73 | 0 | 0 | 0 | 0 |
| `nHBxxNuWsJ...` | postfiat.maro.dpdns.org | 73 | 0 | 0 | 0 | 0 |
| `nHByMXejvH...` | pft.bigwoodnode.com | 73 | 0 | 0 | 0 | 0 |
| `nHD3ChJfpj...` | pf-chika3.ligaya.online | 73 | 0 | 0 | 0 | 0 |
| `nHD3sPmhNt...` | snakespartan.pftoligarchy.com | 73 | 0 | 0 | 0 | 0 |
| `nHDBj6Mq1D...` | pf-minis3.kiryuuki.space | 73 | 0 | 0 | 0 | 0 |
| `nHDDmWaS6i...` |  | 73 | 0 | 0 | 0 | 0 |
| `nHDEUdawsD...` |  | 73 | 0 | 0 | 0 | 0 |
| `nHDHCvsJi8...` | pft.xbtseal.com | 73 | 0 | 0 | 0 | 0 |
| `nHDUqGoM7K...` | validatooor.github.io | 73 | 0 | 0 | 0 | 0 |
| `nHDfSHLutR...` | postfiat.live | 73 | 0 | 0 | 0 | 0 |
| `nHDw5erSdz...` | postfiatd.devflows.dedyn.io | 73 | 0 | 0 | 0 | 0 |
| `nHU187ZGFc...` | pf-minis1.kiryuuki.space | 73 | 0 | 0 | 0 | 0 |
| `nHU3TeyW4F...` | pf-ten3.ligaya.online | 73 | 0 | 0 | 0 | 0 |
| `nHU5tRRbni...` | pf-ten1.ligaya.online | 73 | 0 | 0 | 0 | 0 |
| `nHU74qX4tC...` | validator.pftperry.com | 73 | 0 | 0 | 0 | 0 |
| `nHU8mFbfVT...` | pf-two.kiryuuki.space | 73 | 0 | 0 | 0 | 0 |
| `nHUCEXpC5L...` | lc66validator.postfiatcn.org | 73 | 0 | 0 | 0 | 0 |
| `nHUSghNbHJ...` | don.ravle.com | 73 | 0 | 0 | 0 | 0 |
| `nHUT8QPaTE...` | pft.thedarkmatter.xyz | 73 | 0 | 0 | 0 | 0 |
| `nHUUTCL2PR...` | pf-ten2.ligaya.online | 73 | 0 | 0 | 0 | 0 |
| `nHUUXMXfPE...` | pft.akirax.xyz | 73 | 0 | 0 | 0 | 0 |
| `nHUUz9WsyG...` |  | 73 | 0 | 0 | 0 | 0 |
| `nHUVtfC7ci...` | postfiat.nlh.xyz | 73 | 0 | 0 | 0 | 0 |
| `nHUVxTi8Xf...` | waok.pw | 73 | 0 | 0 | 0 | 0 |
| `nHUW82415d...` | jj2203-therealone.github.io | 73 | 0 | 0 | 0 | 0 |
| `nHUWciHX8W...` | auri0x.io | 73 | 0 | 0 | 0 | 0 |
| `nHUWhB3aXk...` | pf-chika1.ligaya.online | 73 | 0 | 0 | 0 | 0 |
| `nHUXePDsa4...` | pft.gammaphoenix.com | 73 | 0 | 0 | 0 | 0 |
| `nHUXzRZk3C...` |  | 73 | 0 | 0 | 0 | 0 |
| `nHUYXnP4KJ...` | pf-one.kiryuuki.space | 73 | 0 | 0 | 0 | 0 |
| `nHUatddiVB...` | local-maxi.github.io | 73 | 0 | 0 | 0 | 0 |
| `nHUc7VSYA6...` | postfiat.org | 73 | 0 | 0 | 0 | 0 |
| `nHUdwzTWTQ...` | pft.whiteguy.eu | 73 | 0 | 0 | 0 | 0 |
| `nHUganJh2f...` |  | 73 | 0 | 0 | 0 | 0 |
| `nHUhL4QzUL...` | preaware.org | 73 | 0 | 0 | 0 | 0 |
| `nHUif4sukX...` | pfthaploid.com | 73 | 0 | 0 | 0 | 0 |
| `nHUkhbZe9n...` | postfiat.org | 73 | 0 | 0 | 0 | 0 |
| `nHUmoQrfBr...` | bees2.kiryuuki.space | 73 | 0 | 0 | 0 | 0 |
| `nHUnVcsW98...` | asename.space | 73 | 0 | 0 | 0 | 0 |
| `nHUqwEgubP...` |  | 73 | 0 | 0 | 0 | 0 |
| `nHUso5gdgQ...` | postfiat.org | 73 | 0 | 0 | 0 | 0 |
| `nHUudksKNf...` |  | 73 | 0 | 0 | 0 | 0 |
| `nHUus5vM44...` |  | 73 | 0 | 0 | 0 | 0 |
| `nHUvKQbxx1...` | hamedminasli.duckdns.org | 73 | 0 | 0 | 0 | 0 |
| `nHUwdHGzvT...` | parshant.com | 73 | 0 | 0 | 0 | 0 |
| `nHUzc5Xzsm...` | pft.wizbubba.xyz | 73 | 0 | 0 | 0 | 0 |

## UNL flag vs the published validator list

73 of 73 polls: the set of validators VHS marks `unl` equals the master keys in the VL mirror fetched at or before the poll.

| poll | VL fetch | VL seq | VHS unl | VL | both | VHS only | VL only | VL key absent from VHS |
|---|---|---|---|---|---|---|---|---|
| 0 | 0 | 31 | 25 | 25 | 25 | 0 | 0 | 0 |
| 72 | 72 | 31 | 25 | 25 | 25 | 0 | 0 | 0 |

## Signing keys

| poll | manifest answers from poll | = VHS signing_key | differs | node has no manifest | = stream key | differs from stream | not in stream |
|---|---|---|---|---|---|---|---|
| 0 | 0 | 65 | 0 | 0 | 56 | 0 | 9 |
| 72 | 72 | 65 | 0 | 0 | 56 | 0 | 9 |

`not in stream`: no validation from that master key reached our node during the record (validators VHS lists as not validating).

## Current ledger

Each row's VHS `current_index` + `ledger_hash` (the validator's last validation VHS saw) checked against our record of that validator's validations and our validated ledger at that index.

| result | rows |
|---|---|
| consistent | 4088 |
| hash_differs | 0 |
| hash_not_validated | 0 |
| no_current_index | 0 |
| not_seen | 0 |
| not_seen_before_record | 657 |

For consistent rows, poll time minus our receipt of that validation: p50 32.0 s, p99 60.5 s, max 61.2 s (median 32.0 s).

## Five hand derivations

Rows chosen by SHA-256 of the record (deterministic). Each lists the calculation-time range, the chosen time c, the bucket (first-seen in (c - 3610 s, c - 10 s]) as ledger indices, and the missed indices, so the row can be recounted from `record.ndjson.gz` alone; `rederive.log` recounts them with an independent brute-force script.

- poll 4, `nHBmj7zUY2yMc9f5wgNcCuWj79BUieNmc1GG8PqiEP1tgNZZWLVM` (signing key `n9KyAznY6x5e2Mpm2GdUWtEDeXbZTUzfAbiDPzWPRdx1Ah5p2u9w`): range 2026-11-30T11:09:42Z .. 2026-11-30T11:09:43Z, c = 1796036982.512 (2026-11-30T11:09:42Z); bucket ledgers 8495534...8496721, total 1188, missed 0 []; tolerance range 0..0; VHS total 1188 missed 0 -> **match**
- poll 4, `nHUso5gdgQnewAsk5QT1aFr897g6YLaL697iyuknmSqd7pbqz5Td` (signing key `n9LcH5MLndLPrns6pupa3zCQKbNRzLvnjN8WG5mGCyGvKDKLTESQ`): range 2026-11-30T11:09:42Z .. 2026-11-30T11:09:43Z, c = 1796036982.512 (2026-11-30T11:09:42Z); bucket ledgers 8495534...8496721, total 1188, missed 0 []; tolerance range 0..0; VHS total 1188 missed 0 -> **match**
- poll 5, `nHB28WprRtLAhV9H6mvhsUH181K3HGgYjoKaEKq3BdtJCUxYLGUU` (signing key `n94KXP7F2zwXzKX6YZ4N8T3KyCNrRRiXxbbKsjUviRfuWbdkUMd8`): range 2026-11-30T11:09:42Z .. 2026-11-30T11:09:43Z, c = 1796036982.512 (2026-11-30T11:09:42Z); bucket ledgers 8495534...8496721, total 1188, missed 0 []; tolerance range 0..0; VHS total 1188 missed 0 -> **match**
- poll 41, `nHUYXnP4KJ8nSdKkbQFfzUZrQyxbzwCUrxmW1uLmoD8XYzCYY5Qr` (signing key `n9KUBFWUFZAEuiXRq2b9D1i1LKsNrmongGASh2FHCFmouGyShtd1`): range 2026-11-30T17:09:42Z .. 2026-11-30T17:09:43Z, c = 1796058582.146 (2026-11-30T17:09:42Z); bucket ledgers 8502670...8503859, total 1190, missed 0 []; tolerance range 0..0; VHS total 1190 missed 0 -> **match**
- poll 59, `nHBPPh2sRYnJVRLud9mTp4292VNiFWYRkGTaE4AsqVUFLxZxMtxN` (signing key `n9Kyu2ZY1u1k4Jd5Vc7qVHrziGYswtUZPHJeyFuEFkyhsmEBNHmt`): range 2026-11-30T20:09:42Z .. 2026-11-30T20:09:43Z, c = 1796069382.598 (2026-11-30T20:09:42Z); bucket ledgers 8506240...8507429, total 1190, missed 1190 [8506240, 8506241, 8506242, 8506243, 8506244, 8506245, 8506246, 8506247, 8506248, 8506249, 8506250, 8506251, 8506252, 8506253, 8506254, 8506255, 8506256, 8506257, 8506258, 8506259 ...]; tolerance range 1190..1191; VHS total 1190 missed 1190 -> **match**

## Limits

- One observer: our node's view of validations (peers, propagation) is not VHS's; validations that never reached our node count as missed in our recomputation.
- VHS internals are modelled from the public source (postfiatorg/validator-history-service); the deployed version is not published by the endpoint, so a deployed change would show as mismatches.
- Calculation times are not published; they are bracketed by the 10-minute polls and the bucket size, so a row can be `within-tolerance` without being an exact `match`.
- Ledger hashes in the validation record are stored as their first 16 hex characters (64 bits).
- Validators that rotate signing keys inside a bucket are scored by VHS under the key it maps; we use the VHS `signing_key` of the row.
- The UNL check compares against the VL mirror (postfiat.org/testnet_vl.json), fetched three times.

