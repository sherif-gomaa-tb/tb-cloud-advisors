"""الكتاب العالمي في دورات ساعات السوق الأمريكي (19 ديسمبر 2026).

المشكلة المقيسة: 83% من قرارات الكتاب العالمي (353 من 424 في 12 يوماً) كانت
«مؤجل خارج ساعات السوق»، لأن الكتاب كان بيشارك في الدورة الكاملة وحدها (مرة في
اليوم) بينما جلسته مفتوحة 16:30–23:00 بتوقيت القاهرة.

الفلاج `config.GLOBAL_US_SESSION` افتراضي **مقفول**: السلوك الحالي زي ما هو.
عند الفتح يشارك الكتاب في دورات النهار، ونافذة الجلسة هي التي تقرر.
"""
import copy
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tb import broker, config, data, engine  # noqa: E402

GLOBAL = tuple(config.MARKETS["global"]["symbols"])


def snapshot():
    return data.sample_snapshot(data.sample_length() - 1)


def day_of(snap):
    return next(iter(snap["symbols"].values()))["history"][-1]["date"]


# 19:00 بتوقيت القاهرة (17:00 UTC) — جلسة نيويورك مفتوحة
US_SESSION_NOW = datetime(2026, 12, 18, 17, 0, tzinfo=timezone.utc)
# 12:00 بتوقيت القاهرة (10:00 UTC) — الجلسة مقفولة
CLOSED_NOW = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)


class FlagTests(unittest.TestCase):
    def setUp(self):
        self.old = getattr(config, "GLOBAL_US_SESSION", False)
        self.addCleanup(lambda: setattr(config, "GLOBAL_US_SESSION", self.old))

    def test_default_is_off(self):
        import importlib
        import os
        previous = os.environ.pop("TB_GLOBAL_US_SESSION", None)
        try:
            importlib.reload(config)
            self.assertFalse(config.GLOBAL_US_SESSION)
        finally:
            if previous is not None:
                os.environ["TB_GLOBAL_US_SESSION"] = previous
            importlib.reload(config)

    def test_off_keeps_the_global_book_out_of_intraday(self):
        config.GLOBAL_US_SESSION = False
        snap = snapshot()
        result = engine.run_day(copy.deepcopy(snap), today=day_of(snap),
                                state=broker.new_state("2026-12-01"), save=False,
                                cycle="intraday", slot="19:00", now=US_SESSION_NOW)
        self.assertNotIn("global", result["day"]["cycle_markets"] if "day" in result
                         else result["state"]["intraday_days"][-1]["cycle_markets"])

    def test_on_lets_the_global_book_into_intraday_inside_the_session(self):
        config.GLOBAL_US_SESSION = True
        snap = snapshot()
        state = broker.new_state("2026-12-01")
        result = engine.run_day(copy.deepcopy(snap), today=day_of(snap), state=state,
                                save=False, cycle="intraday", slot="19:00", now=US_SESSION_NOW)
        record = state["intraday_days"][-1]
        self.assertIn("global", record["cycle_markets"])
        self.assertIn("الجلسة مفتوحة", record["windows"].get("global", ""))

    def test_on_still_defers_outside_the_session(self):
        config.GLOBAL_US_SESSION = True
        snap = snapshot()
        state = broker.new_state("2026-12-01")
        engine.run_day(copy.deepcopy(snap), today=day_of(snap), state=state,
                       save=False, cycle="intraday", slot="10:30", now=CLOSED_NOW)
        record = state["intraday_days"][-1]
        self.assertIn("global", record["cycle_markets"])
        self.assertNotIn("الجلسة مفتوحة", record["windows"].get("global", ""))
        # والقرارات نفسها لسه مؤجلة، زي ما كانت
        global_rows = [d for d in record["decision_log"] if d["symbol"] in GLOBAL]
        self.assertTrue(global_rows)
        # خارج الجلسة: مفيش قرار شراء/بيع على الكتاب العالمي (اللي كان هيتنفذ بيتأجل)
        self.assertFalse([d for d in global_rows if d["action"] in ("BUY", "SELL")])

    def test_other_books_are_untouched(self):
        config.GLOBAL_US_SESSION = True
        snap = snapshot()
        off = broker.new_state("2026-12-01")
        engine.run_day(copy.deepcopy(snap), today=day_of(snap), state=off, save=False,
                       cycle="intraday", slot="19:00", now=US_SESSION_NOW)
        config.GLOBAL_US_SESSION = False
        on = broker.new_state("2026-12-01")
        engine.run_day(copy.deepcopy(snap), today=day_of(snap), state=on, save=False,
                       cycle="intraday", slot="19:00", now=US_SESSION_NOW)
        def non_global(record):
            return [(d["symbol"], d["action"], d["notional"]) for d in record["decision_log"]
                    if d["symbol"] not in GLOBAL]
        self.assertEqual(non_global(off["intraday_days"][-1]), non_global(on["intraday_days"][-1]))


if __name__ == "__main__":
    unittest.main()
