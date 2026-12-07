"""تاريخ العلامة ومعامل المقياس (أوامر Main، 7 ديسمبر 2026، 19:13).

1) مصدر بلا تاريخ جلسة لا يمحو تاريخاً معروفاً.
2) سعر ينحرف بمعامل مقياس (×10 ونحوها) يُرفض بكود scale، ويُحفظ آخر سعر سليم.
3) مصدر الخانة (جدولة GitHub أو المراقب) يُسجَّل معها.
"""
import os
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tb import broker, engine, watch  # noqa: E402


class TestMarksDate(unittest.TestCase):
    def _state(self, price=71.05, day="2026-12-07"):
        return {"marks": {"as_of": "2026-12-07T16:00:00+00:00",
                          "prices": {"ORAS.CA": price}, "dates": {"ORAS.CA": day}}}

    def test_missing_source_date_keeps_the_known_one(self):
        state = self._state()
        broker._stamp_marks(state, {"symbols": {"ORAS.CA": {"price": 750.0, "price_date": None}}})
        self.assertEqual(state["marks"]["prices"]["ORAS.CA"], 750.0)
        self.assertEqual(state["marks"]["dates"]["ORAS.CA"], "2026-12-07")

    def test_a_real_date_replaces_the_old_one(self):
        state = self._state()
        broker._stamp_marks(state, {"symbols": {"ORAS.CA": {"price": 750.0, "price_date": "2026-12-08"}}})
        self.assertEqual(state["marks"]["dates"]["ORAS.CA"], "2026-12-08")

    def test_watch_keeps_the_date_when_the_tick_has_none(self):
        state = self._state(price=750.0)
        state["positions"] = [{"symbol": "BTCUSDT", "market": "crypto", "qty": 1.0, "entry": 100.0,
                               "side": "long", "notional": 100.0}]
        state["markets"] = {"crypto": {"cash": 0.0, "equity": 100.0}}
        state["marks"]["dates"]["BTCUSDT"] = "2026-12-06"
        watch._write_marks(state, {"BTCUSDT": 101.0}, datetime.now(timezone.utc))
        self.assertEqual(state["marks"]["dates"]["BTCUSDT"], "2026-12-06")


class TestScaleFactor(unittest.TestCase):
    def _state(self, price):
        return {"marks": {"prices": {"ORAS.CA": price}, "dates": {"ORAS.CA": "2026-12-07"}}}

    def test_ten_times_jump_is_a_scale_error(self):
        problem = broker.mark_problem(self._state(71.05), "egx", "ORAS.CA", 750.0)
        self.assertIn("مقياس", problem)

    def test_one_tenth_is_a_scale_error_too(self):
        problem = broker.mark_problem(self._state(750.0), "egx", "ORAS.CA", 71.05)
        self.assertIn("مقياس", problem)

    def test_scale_check_applies_to_crypto_which_has_no_move_limit(self):
        problem = broker.mark_problem(self._state(100.0), "crypto", "ORAS.CA", 1000.0)
        self.assertIn("مقياس", problem)

    def test_ordinary_move_is_not_a_scale_error(self):
        self.assertIsNone(broker.mark_problem(self._state(100.0), "egx", "ORAS.CA", 105.0))
        self.assertIn("قفزة", broker.mark_problem(self._state(100.0), "egx", "ORAS.CA", 130.0))

    def test_reject_log_carries_the_code(self):
        state = self._state(71.05)
        problem = broker.mark_problem(state, "egx", "ORAS.CA", 750.0)
        entry = broker.log_mark_reject(state, "egx", "ORAS.CA", 750.0, problem, source="tradingview")
        self.assertEqual(entry["code"], "scale")
        self.assertEqual(entry["prev"], 71.05)
        entry2 = broker.log_mark_reject(state, "egx", "ORAS.CA", 130.0,
                                        broker.mark_problem(state, "egx", "ORAS.CA", 130.0))
        self.assertEqual(entry2["code"], "jump")


class TestSlotSource(unittest.TestCase):
    def test_schedule_is_github_cron(self):
        os.environ["EVENT"] = "schedule"
        self.assertEqual(engine._slot_source(), "github_cron")

    def test_dispatch_is_the_monitor(self):
        os.environ["EVENT"] = "workflow_dispatch"
        self.assertEqual(engine._slot_source(), "monitor")

    def test_local_run(self):
        os.environ.pop("EVENT", None)
        self.assertEqual(engine._slot_source(), "local")


if __name__ == "__main__":
    unittest.main()


class TestWatchEgxDate(unittest.TestCase):
    """علامة .CA صار لها تاريخ من الماسح (7 ديسمبر 2026)."""

    def test_tradingview_date_is_kept_with_the_mark(self):
        from unittest import mock
        with mock.patch.object(watch.data, "tradingview_quote",
                               return_value={"price": 750.0, "date": "2026-12-07"}):
            price, src, day = watch._mark_price("ORAS.CA", {})
        self.assertEqual((price, src, day), (750.0, "tradingview", "2026-12-07"))

    def test_quote_without_a_date_leaves_the_day_empty(self):
        from unittest import mock
        with mock.patch.object(watch.data, "tradingview_quote",
                               return_value={"price": 750.0, "date": None}):
            price, src, day = watch._mark_price("ORAS.CA", {})
        self.assertEqual((price, src), (750.0, "tradingview"))
        self.assertIsNone(day)


class TestScannerDate(unittest.TestCase):
    """خطأ حقيقي في 7 ديسمبر 19:44: قراءة تاريخ الماسح استخدمت datetime.datetime
    داخل وحدة تستورد الصنف مباشرة، فسقطت كل فحوص السوق من 19:14 إلى 19:46."""

    def test_the_scanner_date_is_parsed_from_update_time(self):
        from unittest import mock
        stamp = 1796652000  # 2026-12-07 14:00 UTC
        payload = {"data": [{"s": "EGX:COMI", "d": [126.89, 1.1075, "out_of_session", "delayed", stamp]}]}
        with mock.patch.object(watch.data, "_http_post_json", return_value=payload):
            quote = watch.data.tradingview_quote("COMI.CA")
        self.assertEqual(quote["price"], 126.89)
        self.assertEqual(quote["date"], "2026-12-07")

    def test_a_missing_update_time_leaves_the_date_empty(self):
        from unittest import mock
        payload = {"data": [{"s": "EGX:COMI", "d": [126.89, 1.1075, "out_of_session", "delayed"]}]}
        with mock.patch.object(watch.data, "_http_post_json", return_value=payload):
            quote = watch.data.tradingview_quote("COMI.CA")
        self.assertIsNone(quote["date"])
