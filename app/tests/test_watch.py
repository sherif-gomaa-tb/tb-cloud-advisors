import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tb import config, watch  # noqa: E402


class TestWatch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = config.STATE_DIR
        config.STATE_DIR = Path(self.tmp.name)
        self.t0 = datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc)

    def tearDown(self):
        config.STATE_DIR = self.old
        self.tmp.cleanup()

    def _fetch(self, scale=1.0, missing=()):
        def fn():
            prices = {"BTCUSDT": 60000 * scale, "ETHUSDT": 1700 * scale, "SOLUSDT": 73 * scale}
            for key in missing:
                prices.pop(key)
            return prices, {k: "x" for k in missing}
        return fn

    def test_history_and_changes(self):
        first = watch.tick(self.t0 - timedelta(hours=25), fetch=self._fetch(1.0))
        self.assertEqual(first["status"], "ok")
        self.assertIsNone(first["coins"][0]["h24"])
        watch.tick(self.t0 - timedelta(hours=1, minutes=1), fetch=self._fetch(1.05))
        res = watch.tick(self.t0, fetch=self._fetch(1.10))
        self.assertEqual(res["points"], 3)
        btc = res["coins"][0]
        self.assertAlmostEqual(btc["h24"], 0.1, places=3)
        self.assertAlmostEqual(btc["h1"], round(1.10 / 1.05 - 1, 4), places=3)
        self.assertTrue(res["paper_only"])

    def test_no_duplicate_within_five_minutes_and_force(self):
        watch.tick(self.t0, fetch=self._fetch())
        again = watch.tick(self.t0 + timedelta(minutes=2), fetch=self._fetch())
        self.assertEqual(again["status"], "skipped")
        self.assertEqual(again["points"], 1)
        forced = watch.tick(self.t0 + timedelta(minutes=2), force=True, fetch=self._fetch())
        self.assertEqual(forced["points"], 2)

    def test_partial_and_total_failure_never_guess(self):
        part = watch.tick(self.t0, fetch=self._fetch(missing=("SOLUSDT",)))
        self.assertEqual(part["status"], "partial")
        self.assertIsNone(part["coins"][2]["price"])
        down = watch.tick(self.t0 + timedelta(minutes=20), fetch=lambda: ({}, {"BTCUSDT": "offline"}))
        self.assertEqual(down["status"], "failed")
        self.assertEqual(down["points"], 1)

    def test_old_points_are_pruned_and_corrupt_file_recovers(self):
        watch.tick(self.t0 - timedelta(days=9), fetch=self._fetch())
        res = watch.tick(self.t0, fetch=self._fetch())
        self.assertEqual(res["points"], 1)
        (Path(self.tmp.name) / watch.FILE_NAME).write_text("{not json", encoding="utf-8")
        res = watch.tick(self.t0 + timedelta(minutes=30), fetch=self._fetch())
        self.assertEqual(res["points"], 1)


if __name__ == "__main__":
    unittest.main()
