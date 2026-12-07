"""v0.8.6: العلامات تُكتب في كل فحص مراقبة، لا في الدورات فقط."""
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tb import config, data, state as state_mod, watch  # noqa: E402


def _state():
    return {
        "version": "0.8.6",
        "markets": {
            "egx": {"cash": 83984.0, "equity": 99976.0},
            "global": {"cash": 5399.4, "equity": 5988.75},
            "crypto": {"cash": 3466.11, "equity": 3834.11},
        },
        "positions": [
            {"id": 1, "market": "crypto", "side": "long", "symbol": "BTCUSDT", "qty": 0.05,
             "entry": 46000.0, "stop": 40000.0, "target": 60000.0, "notional": 2300.0, "cost": 2300.0, "risk_amount": 300.0, "opened": "2026-12-06", "opinions": {"crypto": 1}, "score": 0.5, "reason": "t", "strategy": ["panel"]},
            {"id": 2, "market": "egx", "side": "long", "symbol": "HRHO.CA", "qty": 449.2,
             "entry": 26.71, "stop": 25.87, "target": 28.39, "notional": 12000.0, "cost": 12000.0, "risk_amount": 400.0, "opened": "2026-12-06", "opinions": {"egx": 1}, "score": 0.5, "reason": "t", "strategy": ["panel"]},
        ],
        "closed": [],
        "block_log": [],
        "counters": {},
        "next_id": 3,
    }


class TestWatchMarks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_dir = config.STATE_DIR
        self.old_fetch = data.fetch_history
        self.old_last = data.yahoo_last
        self.old_tv = data.tradingview_last
        config.STATE_DIR = Path(self.tmp.name)
        self.now = datetime(2026, 12, 7, 8, 0, tzinfo=timezone.utc)
        data.tradingview_last = lambda symbol, timeout=20: None

    def tearDown(self):
        config.STATE_DIR = self.old_dir
        data.fetch_history = self.old_fetch
        data.yahoo_last = self.old_last
        data.tradingview_last = self.old_tv
        self.tmp.cleanup()

    def _load(self):
        return state_mod.load("live")

    def test_marks_written_on_a_quiet_tick(self):
        state_mod.save(_state(), "live")
        data.yahoo_last = lambda symbol, timeout=20: None
        data.fetch_history = lambda symbol, days=60: [{"date": "2026-12-07", "close": 27.5}]
        closed = watch.manage_open_crypto({"BTCUSDT": 48000.0}, now=self.now)
        self.assertEqual(closed, [])
        live = self._load()
        self.assertAlmostEqual(live["markets"]["crypto"]["equity"], 3466.11 + 0.05 * 48000.0, places=2)
        self.assertAlmostEqual(live["markets"]["egx"]["equity"], 83984.0 + 449.2 * 27.5, places=2)
        self.assertIn("marks", live)
        self.assertEqual(len(live["positions"]), 2)

    def test_missing_mark_never_guesses(self):
        state_mod.save(_state(), "live")

        def no_live(symbol, timeout=20):
            raise data.DataError("offline")

        def boom(symbol, days=60):
            raise data.DataError("offline")

        data.yahoo_last = no_live
        data.fetch_history = boom
        watch.manage_open_crypto({"BTCUSDT": 48000.0}, now=self.now)
        live = self._load()
        # crypto marked from the tick prices, EGX untouched because its mark is unknown
        self.assertAlmostEqual(live["markets"]["crypto"]["equity"], 3466.11 + 0.05 * 48000.0, places=2)
        self.assertEqual(live["markets"]["egx"]["equity"], 99976.0)

    def test_intraday_price_beats_the_daily_close(self):
        state_mod.save(_state(), "live")
        data.yahoo_last = lambda symbol, timeout=20: 27.9
        data.fetch_history = lambda symbol, days=60: [{"date": "2026-12-07", "close": 27.5}]
        watch.manage_open_crypto({"BTCUSDT": 48000.0}, now=self.now)
        live = self._load()
        self.assertAlmostEqual(live["markets"]["egx"]["equity"], 83984.0 + 449.2 * 27.9, places=2)
        self.assertAlmostEqual(live["marks"]["prices"]["HRHO.CA"], 27.9, places=6)

    def test_marks_do_not_change_stop_behaviour(self):
        state_mod.save(_state(), "live")
        data.yahoo_last = lambda symbol, timeout=20: None
        data.fetch_history = lambda symbol, days=60: [{"date": "2026-12-07", "close": 27.5}]
        closed = watch.manage_open_crypto({"BTCUSDT": 39000.0}, now=self.now)
        self.assertEqual([c["symbol"] for c in closed], ["BTCUSDT"])
        live = self._load()
        self.assertEqual([p["symbol"] for p in live["positions"]], ["HRHO.CA"])


    def test_egx_live_quote_beats_the_stale_yahoo_close(self):
        state_mod.save(_state(), "live")
        data.tradingview_last = lambda symbol, timeout=20: 26.4
        data.yahoo_last = lambda symbol, timeout=20: 26.7
        data.fetch_history = lambda symbol, days=60: [{"date": "2026-12-03", "close": 26.7}]
        watch.manage_open_crypto({"BTCUSDT": 48000.0}, now=self.now)
        live = self._load()
        self.assertAlmostEqual(live["markets"]["egx"]["equity"], 83984.0 + 449.2 * 26.4, places=2)
        self.assertAlmostEqual(live["marks"]["prices"]["HRHO.CA"], 26.4, places=6)

    def test_egx_falls_back_to_yahoo_when_the_egx_scanner_fails(self):
        state_mod.save(_state(), "live")

        def down(symbol, timeout=20):
            raise data.DataError("offline")

        data.tradingview_last = down
        data.yahoo_last = lambda symbol, timeout=20: 27.9
        data.fetch_history = lambda symbol, days=60: [{"date": "2026-12-03", "close": 27.5}]
        watch.manage_open_crypto({"BTCUSDT": 48000.0}, now=self.now)
        live = self._load()
        self.assertAlmostEqual(live["marks"]["prices"]["HRHO.CA"], 27.9, places=6)

if __name__ == "__main__":
    unittest.main()


class TestCycleMarks(unittest.TestCase):
    """v0.8.7: الدورة تختم وقت العلامات عند كل إعادة تسعير، فلا يتحرك رقم ويقف وقته."""

    def test_mark_markets_stamps_marks_when_equity_moves(self):
        from tb import broker
        st = _state()
        snap = {"symbols": {"BTCUSDT": {"price": 47000.0}, "HRHO.CA": {"price": 26.60}}}
        before = st["markets"]["crypto"]["equity"]
        broker.mark_markets(st, snap)
        self.assertNotEqual(st["markets"]["crypto"]["equity"], before)
        self.assertIn("marks", st)
        self.assertTrue(st["marks"]["as_of"])
        self.assertEqual(st["marks"]["prices"]["BTCUSDT"], 47000.0)
        stamp = st["marks"]["as_of"]
        broker.mark_markets(st, snap)
        self.assertEqual(st["marks"]["as_of"], stamp)
