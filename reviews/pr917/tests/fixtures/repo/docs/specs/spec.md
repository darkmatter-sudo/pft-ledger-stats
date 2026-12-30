# Fixture spec

Scope: rules belong to [Cobalt](cobalt-v2.md) (`COB-1`–`COB-2`) and [FastPay](fastpay-v2.md) (`FPAY-1`).

* **Trust views.** Every validator keeps a trust view of essential subsets (matching `COB-1`).
* **Undefined.** This cites `COB-99`, which no definition carries.
* **Code.** Reconcile `real_fn` in `crates/node/src/lib.rs` and `ghost_fn` in
  `crates/node/src/gone.rs`; reload on `only_script_fn`.
* **Links.** See [rules](cobalt-v2.md#cobalt-rules), [nothing](cobalt-v2.md#no-such-heading),
  [missing](missing.md) and [the second rules](cobalt-v2.md#cobalt-rules_1).

Precedent: `other/project` `ext_only_fn` and
[`A::moved_fn`][moved], [`B::here_fn`][here], [`C::late_fn`][late], [gone](https://example.org/gone).

| Operation | Evidence |
| --- | --- |
| `table_op` | row text |

[moved]: https://github.com/o/r/blob/v1/src/a.cc#L2-L3
[here]: https://github.com/o/r/blob/v1/src/b.cc#L1-L2
[late]: https://github.com/o/r/blob/v1/src/c.cc#L9-L12
