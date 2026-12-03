import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tb import broker, config, state as state_mod, watch  # noqa: E402

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)


def _pos(id_, market, symbol, side, entry, qty, stop, target, opened="2026-12-01"):
    fee_pct = config.FEES["fee_pct"]
    notional = entry * qty
    return {"id": id_, "market": market, "symbol": symbol, "side": side,
            "entry": entry, "qty": qty, "stop": stop, "target": target,
            "opened": opened, "cost": notional * (1 + fee_pct), "notional": notional,
            "risk_amount": abs(entry - stop) * qty or 1e-9,
            "score": 0.7, "reason": "test", "opinions": {"technical": 1.0}}


class TestManageOpenCrypto(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = config.STATE_DIR
        config.STATE_DIR = Path(self.tmp.name)

    def tearDown(self):
        config.STATE_DIR = self.old
        self.tmp.cleanup()

    def _seed(self, *positions):
        st = broker.new_state("2026-12-02")
        st["positions"].extend(positions)
        state_mod.save(st, "live")
        return st

    def test_long_stop_hit_closes(self):
        self._seed(_pos(1, "crypto", "BTCUSDT", "long", 60000.0, 0.1, 59000.0, 62000.0))
        closed = watch.manage_open_crypto({"BTCUSDT": 58500.0}, today="2026-12-02", now=NOW)
        self.assertEqual(len(closed), 1)
        self.assertEqual(closed[0]["exit_reason"], "وقف الخسارة")
        self.assertLess(closed[0]["pnl"], 0)
        st = state_mod.load("live")
        self.assertEqual(st["positions"], [])
        self.assertEqual(len(st["intraday_closed"]), 1)
        self.assertEqual(st["intraday_closed"][0]["symbol"], "BTCUSDT")

    def test_long_target_hit_closes(self):
        self._seed(_pos(1, "crypto", "BTCUSDT", "long", 60000.0, 0.1, 59000.0, 62000.0))
        closed = watch.manage_open_crypto({"BTCUSDT": 62100.0}, today="2026-12-02", now=NOW)
        self.assertEqual(len(closed), 1)
        self.assertEqual(closed[0]["exit_reason"], "الهدف")
        self.assertGreater(closed[0]["pnl"], 0)

    def test_short_stop_and_target(self):
        self._seed(_pos(1, "crypto", "ETHUSDT", "short", 1700.0, 2.0, 1750.0, 1600.0))
        closed = watch.manage_open_crypto({"ETHUSDT": 1760.0}, today="2026-12-02", now=NOW)
        self.assertEqual(closed[0]["exit_reason"], "وقف الخسارة")
        self._seed(_pos(2, "crypto", "ETHUSDT", "short", 1700.0, 2.0, 1750.0, 1600.0))
        closed = watch.manage_open_crypto({"ETHUSDT": 1590.0}, today="2026-12-02", now=NOW)
        self.assertEqual(closed[0]["exit_reason"], "الهدف")

    def test_no_hit_untouched(self):
        self._seed(_pos(1, "crypto", "BTCUSDT", "long", 60000.0, 0.1, 59000.0, 62000.0))
        closed = watch.manage_open_crypto({"BTCUSDT": 60500.0}, today="2026-12-02", now=NOW)
        self.assertEqual(closed, [])
        st = state_mod.load("live")
        self.assertEqual(len(st["positions"]), 1)
        self.assertNotIn("intraday_closed", st)

    def test_non_crypto_untouched(self):
        self._seed(_pos(1, "egx", "COMI", "long", 50.0, 100, 45.0, 60.0))
        closed = watch.manage_open_crypto({"COMI": 10.0, "BTCUSDT": 1.0}, today="2026-12-02", now=NOW)
        self.assertEqual(closed, [])
        self.assertEqual(len(state_mod.load("live")["positions"]), 1)

    def test_missing_price_skips_symbol(self):
        self._seed(_pos(1, "crypto", "BTCUSDT", "long", 60000.0, 0.1, 59000.0, 62000.0))
        closed = watch.manage_open_crypto({"ETHUSDT": 1500.0}, today="2026-12-02", now=NOW)
        self.assertEqual(closed, [])
        self.assertEqual(len(state_mod.load("live")["positions"]), 1)

    def test_lock_busy_propagates(self):
        self._seed(_pos(1, "crypto", "BTCUSDT", "long", 60000.0, 0.1, 59000.0, 62000.0))
        hold = threading.Event()

        def occupy():
            with state_mod.lock("live", wait=0.1):
                hold.set()
                time.sleep(1.5)

        thread = threading.Thread(target=occupy)
        thread.start()
        hold.wait(2.0)
        try:
            with self.assertRaises(TimeoutError):
                watch.manage_open_crypto({"BTCUSDT": 1.0}, today="2026-12-02", now=NOW, wait=0.2)
        finally:
            thread.join(3.0)

    def test_empty_state_returns_nothing(self):
        self.assertEqual(watch.manage_open_crypto({"BTCUSDT": 1.0}, today="2026-12-02", now=NOW), [])


if __name__ == "__main__":
    unittest.main()


class TestForceRerunKeepsIntradayCloses(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = config.STATE_DIR
        config.STATE_DIR = Path(self.tmp.name)

    def tearDown(self):
        config.STATE_DIR = self.old
        self.tmp.cleanup()

    def test_force_rerun_reapplies_intraday_close_once(self):
        from tb import engine
        day = "2026-12-02"
        snapshot = {"as_of": "test", "source": "test", "symbols": {}, "errors": []}
        st = broker.new_state(day)
        st["positions"].append(_pos(1, "crypto", "BTCUSDT", "long", 60000.0, 0.1, 59000.0, 62000.0))
        state_mod.save(st, "live")

        # الدورة اليومية (تلتقط نسخة ما قبل اليوم والمركز مفتوح)
        engine.run_day(snapshot, today=day, state=state_mod.load("live"), save=True)

        # إغلاق لحظي بعد الدورة
        closed = watch.manage_open_crypto({"BTCUSDT": 58500.0}, today=day, now=NOW)
        self.assertEqual(len(closed), 1)
        after = state_mod.load("live")
        cash_after_close = after["markets"]["crypto"]["cash"]
        votes_after_close = after["advisor_stats"]["technical"]["votes"]

        # إعادة تشغيل قسرية لنفس اليوم: يجب ألا يعود المركز ولا تتكرر الإحصاءات
        engine.run_day(snapshot, today=day, state=state_mod.load("live"), force=True, save=True)
        rerun = state_mod.load("live")
        self.assertEqual([p for p in rerun["positions"] if p["id"] == 1], [])
        self.assertEqual(len([t for t in rerun["closed"] if t["id"] == 1]), 1)
        self.assertEqual(len([e for e in rerun["intraday_closed"] if e.get("id") == 1]), 1)
        self.assertEqual(rerun["advisor_stats"]["technical"]["votes"], votes_after_close)
        self.assertAlmostEqual(rerun["markets"]["crypto"]["cash"], cash_after_close, places=6)

        # إعادة قسرية ثانية: نفس النتيجة (لا ازدواج)
        engine.run_day(snapshot, today=day, state=state_mod.load("live"), force=True, save=True)
        rerun2 = state_mod.load("live")
        self.assertEqual(len([t for t in rerun2["closed"] if t["id"] == 1]), 1)
        self.assertEqual(rerun2["advisor_stats"]["technical"]["votes"], votes_after_close)
        self.assertAlmostEqual(rerun2["markets"]["crypto"]["cash"], cash_after_close, places=6)


if __name__ == "__main__":
    unittest.main()
