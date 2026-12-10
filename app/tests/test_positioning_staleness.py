"""اختبارات حارس صلاحية بيانات التمركز: أقدم من 24 ساعة لا يدخل التقييم.

العطل الأصلي كان صمتاً: ملف positioning وقف عند 7 ديسمبر، والدورة ظلت "ناجحة"
وسترت على أرقام تمركز عمرها ثلاثة أيام. الحارس هنا يمنع ذلك: أي قيمة أقدم من
السقف تُتجاهل في مسار التقييم نفسه (strategies._funding)، ويُسجَّل التجاهل في
سجل التشغيل وفي state["positioning_ignored"] وفي سجل الدورة.
"""

import io
import sys
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tb import broker, config, engine, positioning, strategies  # noqa: E402
from tests.test_engine import snapshot_for  # noqa: E402


def _iso(hours_ago):
    return (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).isoformat(timespec="seconds")


def positioning_doc(hours_ago=1.0, funding_rate=0.002, fetched_at=None):
    stamp = _iso(hours_ago)
    return {
        "fetched_at": fetched_at or stamp,
        "symbols": {
            symbol: {
                "funding_rate": funding_rate,
                "open_interest": 100000.0,
                "long_short_ratio": 2.0,
                "sources": {metric: "binance_vision"
                            for metric in ("funding_rate", "open_interest", "long_short_ratio")},
                "as_of": {metric: stamp
                          for metric in ("funding_rate", "open_interest", "long_short_ratio")},
            }
            for symbol in ("BTCUSDT", "ETHUSDT", "SOLUSDT")
        },
    }


def crypto_snapshot(hours_ago=1.0, funding_rate=0.002, source="test"):
    snap = snapshot_for({symbol: [100 + i for i in range(40)]
                         for symbol in ("BTCUSDT", "ETHUSDT", "SOLUSDT")})
    snap["source"] = source
    snap["positioning"] = positioning_doc(hours_ago=hours_ago, funding_rate=funding_rate)
    return snap


class TestFreshness(unittest.TestCase):
    def test_fresh_value_is_usable(self):
        doc = positioning_doc(hours_ago=2.0)
        self.assertTrue(positioning.metric_fresh(doc, "BTCUSDT", "funding_rate"))
        fresh = positioning.freshness(doc)
        self.assertFalse(fresh["stale"])
        self.assertFalse(fresh["ignored"])
        self.assertEqual(fresh["stale_metrics"], [])
        self.assertLess(fresh["age_hours"], 24)

    def test_value_older_than_24h_is_not_usable(self):
        doc = positioning_doc(hours_ago=73.0)
        self.assertFalse(positioning.metric_fresh(doc, "BTCUSDT", "funding_rate"))
        fresh = positioning.freshness(doc)
        self.assertTrue(fresh["stale"])
        self.assertTrue(fresh["ignored"])
        self.assertEqual(len(fresh["stale_metrics"]), 9)
        self.assertIn("أقدم من 24 ساعة", positioning.ignore_line(doc))

    def test_boundary_is_24_hours(self):
        self.assertTrue(positioning.metric_fresh(positioning_doc(hours_ago=23.5), "BTCUSDT", "funding_rate"))
        self.assertFalse(positioning.metric_fresh(positioning_doc(hours_ago=24.5), "BTCUSDT", "funding_rate"))

    def test_one_stale_metric_does_not_hide_the_fresh_ones(self):
        doc = positioning_doc(hours_ago=1.0)
        doc["symbols"]["BTCUSDT"]["as_of"]["funding_rate"] = _iso(30.0)
        fresh = positioning.freshness(doc)
        self.assertFalse(fresh["stale"])
        self.assertTrue(fresh["ignored"])
        self.assertEqual([(row["symbol"], row["metric"]) for row in fresh["stale_metrics"]],
                         [("BTCUSDT", "funding_rate")])
        self.assertFalse(positioning.metric_fresh(doc, "BTCUSDT", "funding_rate"))
        self.assertTrue(positioning.metric_fresh(doc, "ETHUSDT", "funding_rate"))

    def test_missing_timestamp_is_not_fresh(self):
        doc = positioning_doc(hours_ago=1.0)
        doc.pop("fetched_at")
        for entry in doc["symbols"].values():
            entry.pop("as_of")
        self.assertFalse(positioning.metric_fresh(doc, "BTCUSDT", "funding_rate"))
        self.assertTrue(positioning.freshness(doc)["stale"])

    def test_missing_metric_is_not_fresh(self):
        doc = positioning_doc(hours_ago=1.0)
        doc["symbols"]["BTCUSDT"].pop("funding_rate")
        self.assertFalse(positioning.metric_fresh(doc, "BTCUSDT", "funding_rate"))


class TestScoringIgnoresStale(unittest.TestCase):
    def test_three_day_old_funding_never_reaches_the_opinion(self):
        snap = crypto_snapshot(hours_ago=73.0, funding_rate=0.005)
        opinions = strategies._funding(snap, {})
        self.assertTrue(opinions)
        for opinion in opinions:
            self.assertEqual(opinion.stance, 0.0)
            self.assertFalse(opinion.active)
            self.assertIn("أقدم من 24", opinion.reason)

    def test_fresh_funding_still_scores(self):
        snap = crypto_snapshot(hours_ago=1.0, funding_rate=0.002)
        opinions = strategies._funding(snap, {})
        self.assertTrue(opinions)
        for opinion in opinions:
            self.assertAlmostEqual(opinion.stance, -0.4)
            self.assertTrue(opinion.active)

    def test_stale_funding_does_not_flip_a_decision(self):
        # التمويل المرتفع جداً لو كان طازجاً لدفع إلى حذر؛ القديم لا يدفع إلى شيء.
        fresh = strategies._funding(crypto_snapshot(hours_ago=1.0, funding_rate=0.004), {})
        stale = strategies._funding(crypto_snapshot(hours_ago=73.0, funding_rate=0.004), {})
        self.assertTrue(all(opinion.stance == 0.0 for opinion in stale))
        self.assertTrue(all(opinion.stance < 0 for opinion in fresh))


class TestIgnoreIsLogged(unittest.TestCase):
    def test_log_writes_state_and_run_log(self):
        state = {}
        doc = positioning_doc(hours_ago=73.0)
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            line = positioning.log_ignored(state, doc)
        self.assertIn("أقدم من 24", line)
        self.assertIn("positioning_stale", buffer.getvalue())
        entry = state["positioning_ignored"][-1]
        self.assertTrue(entry["whole_feed_stale"])
        self.assertEqual(entry["max_age_hours"], 24)
        self.assertEqual(len(entry["stale_metrics"]), 9)

    def test_fresh_data_logs_nothing(self):
        state = {}
        self.assertIsNone(positioning.log_ignored(state, positioning_doc(hours_ago=1.0)))
        self.assertNotIn("positioning_ignored", state)

    def test_cycle_record_carries_the_freshness(self):
        state = broker.new_state("2026-01-01")
        snap = crypto_snapshot(hours_ago=73.0, source="live")
        with mock.patch.object(positioning, "get", return_value=positioning_doc(hours_ago=73.0)), \
                redirect_stdout(io.StringIO()):
            engine.run_day(snap, today="2026-01-05", state=state, mode="demo", save=False)
        day = state["days"][-1]
        self.assertTrue(day["positioning"]["stale"])
        self.assertEqual(day["positioning"]["max_age_hours"], 24)
        self.assertTrue(state["positioning_ignored"])


if __name__ == "__main__":
    unittest.main()
