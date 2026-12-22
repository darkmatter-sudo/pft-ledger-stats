"""Scratch edge cases for postfiatl1v2 PR #834 (not pushed upstream).

Each test asserts the behaviour OBSERVED at head 42692bac; the docstring states
what an operator would expect. Run from ops/b24-live with this file's directory
on sys.path. Offline: every RPC, adapter and prover is stubbed.
"""
from datetime import datetime, timezone
import fcntl
import sys
from unittest.mock import patch

import test_bmnrc_reading as base

bm, nav = base.bm, base.nav


class Edges(base.ScheduledReading):
    """Reuses the PR's own fixture (setUp); only test_edge_* methods are selected."""

    def quote(self, timestamp, now_s=2000):
        self.policy["tokens"] = [{"symbol": "BMNRon"}]
        self.stub(bm.time, "time", return_value=now_s)
        client = self.stub(bm, "Client")
        data = {} if timestamp is ... else dict(timestamp=timestamp)
        client.return_value.request.return_value = data
        return self.stub(bm.te, "price_row", create=True)

    def test_edge_01_age_exactly_at_limit_is_fresh(self):
        """Expected: age == 120 000 ms is not stale (limit is inclusive)."""
        row = self.quote(1_880_000)
        self.assertTrue(bm.price_check(self.policy, scheduled=True))
        row.assert_called_once()

    def test_edge_02_age_one_ms_over_limit_defers(self):
        """Expected: age == 120 001 ms defers without collecting."""
        row = self.quote(1_879_999)
        self.assertFalse(self.attempt())
        row.assert_not_called()
        self.collect.assert_not_called()
        self.assertFalse(self.journal.exists())

    def test_edge_03_missing_timestamp_raises_before_collection(self):
        """Expected: a clear deferral or refusal. Observed: KeyError traceback, nothing collected."""
        self.quote(...)
        with self.assertRaises(KeyError):
            self.attempt()
        self.collect.assert_not_called()
        self.assertFalse(self.journal.exists())

    def test_edge_04_null_timestamp_raises_before_collection(self):
        """Expected: a clear deferral or refusal. Observed: TypeError traceback, nothing collected."""
        self.quote(None)
        with self.assertRaises(TypeError):
            self.attempt()
        self.collect.assert_not_called()
        self.assertFalse(self.journal.exists())

    def test_edge_05_future_quote_passes_scheduled_precheck(self):
        """Expected: a quote timestamped in the future is refused before collection.
        Observed: the scheduled pre-check only tests age > limit, so age -500 ms is
        handed on to te.price_row (adapter, not in this repo; stubbed here)."""
        row = self.quote(2_000_500)
        self.assertTrue(bm.price_check(self.policy, scheduled=True))
        row.assert_called_once()

    def test_edge_06_future_evidence_refused_at_binding(self):
        """Expected and observed: fresh_at_binding refuses evidence 1 ms in the future."""
        self.tick["timestamp_ms"] = 2_000_001
        with self.assertRaisesRegex(ValueError, "expired market"):
            bm.fresh_at_binding(self.bundle, self.policy)

    def main_at(self, when, run=None):
        work = self.root / "work"
        work.mkdir(exist_ok=True)
        (work / "enabled").write_text(nav.CHAIN + "\n")
        clock = type("Clock", (datetime,), {"now": classmethod(lambda cls, tz=None: when)})
        with (patch.object(sys, "argv", ["reader", "scheduled", "--allow-public-balance-reads"]),
              patch.object(nav, "Issuer", return_value=self.coin),
              patch.object(nav, "WORK", work),
              patch.object(bm, "datetime", clock),
              patch.object(bm, "inputs", return_value=(self.policy, {}, {})) as inputs,
              patch.object(bm, "run", side_effect=run or (lambda *a: True)) as runner):
            bm.main()
        return inputs, runner

    def test_edge_07_second_run_while_lock_held(self):
        """Expected: the second run exits without touching inputs. Observed: it raises
        BlockingIOError (non-zero exit, traceback) before reading inputs."""
        with (self.root / "reading.lock").open("a") as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError):
                self.main_at(datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc))

    def test_edge_08_success_skips_rest_of_utc_day(self):
        """Expected and observed: after a success at 23:50, the 23:55 tick skips."""
        self.main_at(datetime(2026, 12, 21, 23, 50, tzinfo=timezone.utc))
        self.assertEqual(nav.load(self.root / "last-success.json"), "2026-12-21")
        inputs, runner = self.main_at(datetime(2026, 12, 21, 23, 55, tzinfo=timezone.utc))
        runner.assert_not_called()
        inputs.assert_not_called()

    def test_edge_09_run_crossing_midnight_keeps_start_day(self):
        """Expected and observed: a 23:55 run that finishes after 00:00 records the start
        day, and the next weekday's 01:05 tick runs again for the new day."""
        self.main_at(datetime(2026, 12, 21, 23, 55, tzinfo=timezone.utc))
        self.assertEqual(nav.load(self.root / "last-success.json"), "2026-12-21")
        _, runner = self.main_at(datetime(2026, 12, 22, 1, 5, tzinfo=timezone.utc))
        runner.assert_called_once()
        self.assertEqual(runner.call_args.args[-1], "2026-12-22")
        self.assertEqual(nav.load(self.root / "last-success.json"), "2026-12-22")

    def test_edge_10_deferral_does_not_mark_day_done(self):
        """Expected and observed: a deferred tick (run returns False) leaves the day open."""
        self.main_at(datetime(2026, 12, 21, 1, 5, tzinfo=timezone.utc), run=lambda *a: False)
        self.assertFalse((self.root / "last-success.json").exists())
