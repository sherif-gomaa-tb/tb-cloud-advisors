import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tb import config, grid  # noqa: E402

CFG = dict(config.GRID)


class BandTest(unittest.TestCase):
    def test_ratio_rejects_wide_band(self):
        info = grid.band([100, 120, 250, 180, 140, 110, 130, 160, 190, 200] * 3, CFG)
        self.assertGreater(info["ratio"], 2.0)
        self.assertFalse(info["qualified"])

    def test_flat_band_qualifies(self):
        info = grid.band([100 + (i % 5) for i in range(30)], CFG)
        self.assertTrue(info["qualified"])
        self.assertAlmostEqual(info["low"], 100.0)
        self.assertAlmostEqual(info["high"], 104.0)

    def test_short_series_rejected(self):
        self.assertIsNone(grid.band([100, 101, 102], CFG))


class GridTest(unittest.TestCase):
    def test_one_round_trip_charges_both_sides(self):
        g = grid.Grid(100.0, 200.0, alloc=40.0, cfg=CFG)   # وحدة = 4 دولارات، خطوة = 10
        g.on_price(160.0)
        g.on_price(145.0)   # هبوط عبر 150 -> شراء المستوى 5 عند 150
        self.assertEqual(len(g.units), 1)
        g.on_price(165.0)   # صعود عبر 160 -> بيع
        s = g.summary()
        self.assertEqual(s["trips"], 1)
        self.assertGreater(s["gross"], 0)
        self.assertGreater(s["fees"], 0)
        self.assertAlmostEqual(s["net"], s["gross"] - s["fees"] - s["slippage"], places=6)
        self.assertLess(s["net"], s["gross"])

    def test_fee_matches_real_rate(self):
        g = grid.Grid(100.0, 200.0, alloc=40.0, cfg=CFG)
        g.on_price(160.0)
        g.on_price(145.0)
        g.on_price(165.0)
        s = g.summary()
        qty = 4.0 / 150.0
        expected = (150.0 + 160.0) * qty * config.FEES["fee_pct"]
        self.assertAlmostEqual(s["fees"], expected, places=4)

    def test_band_break_closes_and_logs_loss(self):
        g = grid.Grid(100.0, 200.0, alloc=40.0, cfg=CFG)
        g.on_price(160.0)
        g.on_price(145.0)
        event = g.on_price(96.0)     # أقل من 100*0.97 = 97
        self.assertEqual(event["kind"], "band_break")
        self.assertTrue(g.closed)
        self.assertEqual(g.summary()["breaks"], 1)
        self.assertLess(event["loss"], 0)
        self.assertEqual(g.summary()["open_units"], 0)

    def test_break_level_exact(self):
        g = grid.Grid(100.0, 200.0, alloc=40.0, cfg=CFG)
        g.on_price(160.0)
        g.on_price(145.0)
        self.assertIsNone(g.on_price(97.5))   # فوق حد الكسر
        self.assertEqual(g.summary()["breaks"], 0)

    def test_no_future_data_in_window(self):
        closes = [100 + (i % 10) for i in range(60)]
        r = grid.run_window(closes, CFG)
        self.assertTrue(r["qualified"])
        self.assertEqual(r["band"]["high"], max(closes[:30]))
        self.assertEqual(r["band"]["low"], min(closes[:30]))

    def test_window_rejects_when_not_qualified(self):
        closes = [100, 300] * 15 + [150] * 30
        r = grid.run_window(closes, CFG)
        self.assertFalse(r["qualified"])


if __name__ == "__main__":
    unittest.main()
