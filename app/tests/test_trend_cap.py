"""اختبارات سقف صفقات trend اليومي (10 ديسمبر 2026، موافقة صريحة من شريف عبر Main).

السقف: 5 صفقات جديدة في اليوم يقودها صوت trend، في كتاب العملات الرقمية فقط.
يمنع الدخول فقط، ولا يمس وقفاً ولا هدفاً ولا حجماً ولا أي كتاب أو صوت آخر.
"""

import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import copy  # noqa: E402

from tb import advisors, broker, data, engine, guard, panel  # noqa: E402

SNAPSHOT = data.sample_snapshot(data.sample_length() - 1)
DAY = SNAPSHOT["symbols"]["BTCUSDT"]["history"][-1]["date"]


def cairo_now(day=DAY, hour=20):
    if ZoneInfo is None:  # pragma: no cover
        return None
    return datetime(int(day[:4]), int(day[5:7]), int(day[8:10]), hour, 0,
                    tzinfo=ZoneInfo("Africa/Cairo"))


def position(symbol, day, opinions, market="crypto", side="short", notional=100.0):
    """مركز اختباري. الافتراضي قصير بحجم كبير حتى يبقى سقف الاتجاه الواحد بعيداً
    عن طريق سقف trend الذي نختبره (سقف الاتجاه الواحد يمنع أي دخول طويل في كتاب
    كله طويل)."""
    return {"id": 1, "market": market, "symbol": symbol, "side": side, "qty": notional / 100.0,
            "entry": 100.0, "stop": 105.0, "target": 90.0, "opened": day,
            "cost": notional, "notional": notional, "risk_amount": notional * 0.05,
            "score": 0.5, "reason": "اختبار", "opinions": opinions}


def decision(symbol="BTCUSDT", market="crypto", action="BUY", trend_stance=1.0,
             other_stance=0.2):
    votes = [advisors.Opinion("trend", symbol, trend_stance, 0.9, ""),
             advisors.Opinion("technical", symbol, other_stance, 0.7, ""),
             advisors.Opinion("meanrev", symbol, 0.1, 0.6, "")]
    return panel.Decision(market=market, symbol=symbol, action=action, net_score=0.5,
                          agreement=0.8, notional=500.0, stop_pct=2.0, reason="اختبار",
                          votes=votes, strategy=["panel"])


class TestLeadingVoice(unittest.TestCase):
    def test_picks_strongest_absolute_stance(self):
        votes = [advisors.Opinion("technical", "BTCUSDT", 0.4, 0.8, ""),
                 advisors.Opinion("trend", "BTCUSDT", -1.0, 0.9, ""),
                 advisors.Opinion("meanrev", "BTCUSDT", 0.7, 0.8, "")]
        self.assertEqual(guard.leading_voice(votes), "trend")

    def test_empty_votes(self):
        self.assertEqual(guard.leading_voice([]), "")


class TestTrendEntriesToday(unittest.TestCase):
    def test_counts_open_and_closed_same_day_crypto_only(self):
        state = broker.new_state(DAY)
        state["positions"] = [position("AUSDT", DAY, {"trend": 1.0, "technical": 0.2})]
        state["closed"] = [position("BUSDT", DAY, {"trend": -1.0}),
                           position("CUSDT", "2000-01-19", {"trend": 1.0}),
                           position("DUSDT", DAY, {"technical": 0.9, "trend": 0.2}),
                           position("EGX30", DAY, {"trend": 1.0}, market="egx")]
        self.assertEqual(guard.trend_entries_today(state, DAY), 2)

    def test_empty_state(self):
        self.assertEqual(guard.trend_entries_today(broker.new_state(DAY), DAY), 0)


class TestTrendCapCheck(unittest.TestCase):
    def _state(self, count, day=DAY):
        state = broker.new_state(day)
        state["positions"] = [position("X%dUSDT" % i, day, {"trend": 1.0})
                              for i in range(count)]
        return state

    def test_blocks_sixth_trend_entry(self):
        blocked, used, cap = guard.trend_cap_check(self._state(5), DAY, decision())
        self.assertTrue(blocked)
        self.assertEqual(used, 5)
        self.assertEqual(cap, guard.TREND_DAILY_CAP)

    def test_allows_fifth_trend_entry(self):
        blocked, used, _ = guard.trend_cap_check(self._state(4), DAY, decision())
        self.assertFalse(blocked)
        self.assertEqual(used, 4)

    def test_other_books_are_not_capped(self):
        blocked, _, _ = guard.trend_cap_check(
            self._state(9), DAY, decision(market="egx", symbol="COMI"))
        self.assertFalse(blocked)

    def test_zero_switch_turns_the_cap_off(self):
        with mock.patch.object(guard, "TREND_DAILY_CAP", 0):
            blocked, used, cap = guard.trend_cap_check(self._state(9), DAY, decision())
        self.assertFalse(blocked)
        self.assertEqual(cap, 0)

    def test_other_leading_voice_is_not_capped(self):
        blocked, _, _ = guard.trend_cap_check(
            self._state(9), DAY, decision(trend_stance=0.2, other_stance=0.9))
        self.assertFalse(blocked)


class TestEntryPauseSwitch(unittest.TestCase):
    """مفتاح إيقاف الدخول: رُفع عن الكريبتو 10 ديسمبر 12:04 م بموافقة شريف،
    لكن الميكانيزم نفسه يفضل مغطى باختبار حتى لا يُكسر بصمت."""

    def test_pause_blocks_and_lift_allows(self):
        state = broker.new_state(DAY)
        with mock.patch.object(guard, "ENTRY_PAUSED", {"crypto": "اختبار"}):
            self.assertEqual(guard.block_reason(state, "crypto", "BTCUSDT"), "entries_paused")
        with mock.patch.object(guard, "ENTRY_PAUSED", {}):
            self.assertIsNone(guard.block_reason(state, "crypto", "BTCUSDT"))


class TestEngineWiring(unittest.TestCase):
    def _run(self, state, decisions):
        snapshot = copy.deepcopy(SNAPSHOT)
        # الإيقاف المؤقت لكتاب الكريبتو (9 ديسمبر) مستقل عن السقف؛ نرفعه هنا
        # حتى يُختبر السقف نفسه وحده.
        with mock.patch.object(panel, "decide", return_value=decisions), \
                mock.patch.object(guard, "ENTRY_PAUSED", {}):
            return engine.run_day(snapshot, today=DAY, state=state, save=False,
                                  now=cairo_now())

    def test_sixth_trend_entry_is_blocked_and_logged(self):
        state = broker.new_state(DAY)
        state["positions"] = [position("X%dUSDT" % i, DAY, {"trend": 1.0})
                              for i in range(5)]
        result = self._run(state, [decision()])
        self.assertEqual([p["symbol"] for p in result["executed"]], [])
        self.assertNotIn("BTCUSDT", {p["symbol"] for p in state["positions"]})
        reasons = [row["reason"] for row in state.get("block_log") or []]
        self.assertIn("trend_daily_cap", reasons)
        record = state["days"][-1]
        blocked = [row for row in record["guard_blocked"]
                   if row.get("reason") == "trend_daily_cap"]
        self.assertEqual(len(blocked), 1)
        self.assertEqual(blocked[0]["symbol"], "BTCUSDT")
        self.assertEqual(blocked[0]["cap"], guard.TREND_DAILY_CAP)

    def test_fifth_trend_entry_still_opens(self):
        state = broker.new_state(DAY)
        state["positions"] = [position("X%dUSDT" % i, DAY, {"trend": 1.0})
                              for i in range(4)]
        result = self._run(state, [decision()])
        self.assertIn("BTCUSDT", [p["symbol"] for p in result["executed"]])
        reasons = [row["reason"] for row in state.get("block_log") or []]
        self.assertNotIn("trend_daily_cap", reasons)

    def test_other_voice_opens_even_at_the_cap(self):
        state = broker.new_state(DAY)
        state["positions"] = [position("X%dUSDT" % i, DAY, {"trend": 1.0})
                              for i in range(5)]
        result = self._run(state, [decision(trend_stance=0.2, other_stance=0.9)])
        self.assertIn("BTCUSDT", [p["symbol"] for p in result["executed"]])
        reasons = [row["reason"] for row in state.get("block_log") or []]
        self.assertNotIn("trend_daily_cap", reasons)


if __name__ == "__main__":
    unittest.main()
