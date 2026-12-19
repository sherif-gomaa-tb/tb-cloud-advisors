"""إصلاحات مراجعة سند (19 ديسمبر 2026) — عرض واتساق، بلا أي تغيير في قاعدة تداول.

أربعة أخطاء محاسبية/عرضية كان يحرسها هذا الملف:
1. نسبة فوز مدموجة (49%) تخفي أن النظام نفسه عند 25.4% والإغلاق البشري عند 97%.
2. ثلاثة تعاريف متعارضة للأرضية (8% من رأس المال، 85% من أساس 6 ديسمبر، 40/100/85).
3. رسالة «التعرض الإجمالي وصل الحد الأقصى» والت exposure الحقيقي 11.9%، لأن المساحة
   كانت محجوزة لقرارات أُقرّت في نفس الدورة ولم تُنفّذ.
4. مجموع يجمع الجنيه بالدولار (last_equity.total / equity_total).
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tb import advisors, broker, config, guard, lessons, panel, report  # noqa: E402


def trade(pnl, reason, symbol="X"):
    return {"symbol": symbol, "side": "long", "pnl": pnl, "r": pnl / 100.0,
            "exit_reason": reason, "opinions": {}}


class WinSplitTests(unittest.TestCase):
    def state(self):
        return {"closed": [trade(5, "الهدف") for _ in range(3)]
                         + [trade(-5, "وقف الخسارة") for _ in range(7)]
                         + [trade(9, "إغلاق يدوي") for _ in range(2)]}

    def test_system_and_human_are_separate(self):
        s = lessons.summary(self.state())
        self.assertEqual(s["closed_system"], 10)
        self.assertEqual(s["wins_system"], 3)
        self.assertAlmostEqual(s["win_rate_system"], 0.3)
        self.assertEqual(s["closed_human"], 2)
        self.assertEqual(s["wins_human"], 2)
        self.assertAlmostEqual(s["win_rate_human"], 1.0)
        self.assertAlmostEqual(s["win_rate"], round(5 / 12, 3))

    def test_report_prints_all_three_and_never_the_merged_alone(self):
        text = "\n".join(report._win_lines(lessons.summary(self.state())))
        self.assertIn("النظام وحده", text)
        self.assertIn("الإغلاق البشري وحده", text)
        self.assertIn("الاثنان معاً", text)
        self.assertIn("30.0% (3/10", text)
        self.assertIn("100.0% (2/2", text)

    def test_no_closed_trades_is_dash_not_zero(self):
        s = lessons.summary({"closed": []})
        self.assertIsNone(s["win_rate"])
        self.assertIsNone(s["win_rate_system"])
        self.assertIsNone(s["win_rate_human"])


class FloorAndCapTests(unittest.TestCase):
    def test_effective_cap_lives_in_the_guard_and_config_keeps_its_ceiling(self):
        # 19 ديسمبر 2026 (موافقة شريف عبر Main): السقف بقى رقماً واحداً 85% في
        # المصدرين. كان config 1.00 والحارس 0.85، فكان في رقمان لنفس القرار.
        self.assertEqual(guard.EXPOSURE_CAP, 0.85)
        self.assertEqual(config.RISK["max_exposure_pct"], 0.85)
        # الحارس بيقرأ من نفس المصدر، فما ينفعش يختلفوا تاني
        self.assertEqual(guard.EXPOSURE_CAP, config.RISK["max_exposure_pct"])
        # المصري أضيق بقصد صريح، لا سقف منافس
        self.assertLessEqual(config.MARKET_LIMITS["egx"]["max_exposure_pct"], guard.EXPOSURE_CAP)

    def test_report_takes_the_cap_from_the_guard(self):
        text = "\n".join(report._floor_lines({}))
        self.assertIn("سقف التعرض: 85%", text)

    def test_equity_floor_is_the_only_floor_and_latch_sits_below_it(self):
        pct = config.EQUITY_FLOOR_PCT_BELOW_CAPITAL
        self.assertEqual(config.DISCIPLINE["halt_drawdown_pct"], pct)
        expected = {"egx": 92000.0, "global": 5520.0, "crypto": 3680.0}
        for market, spec in config.MARKETS.items():
            floor = spec["capital"] * (1 - pct)
            self.assertAlmostEqual(floor, expected[market], places=2)
            self.assertLess(guard.LATCH_LEVEL[market], floor)
            self.assertGreater(floor - guard.LATCH_LEVEL[market], 0.0)

    def test_report_shows_one_cap_and_two_named_layers(self):
        text = "\n".join(report._floor_lines({}))
        self.assertIn("أرضية الحقوق", text)
        self.assertIn("قفل الحارس", text)
        self.assertEqual(text.count("سقف التعرض:"), 1)

    def test_latch_still_latches_at_its_own_level(self):
        state = {"markets": {"crypto": {"equity": 3415.99}}}
        guard.latch(state, "2026-12-19")
        self.assertIn("crypto", guard.halted(state))


class ExposureMessageTests(unittest.TestCase):
    def snapshot(self):
        history = [{"date": "2026-01-01", "close": 100.0 + i} for i in range(25)]
        return {"symbols": {"BTCUSDT": {"price": 124.0, "history": history}}}

    def test_reserved_room_reports_reserved_not_reached_max(self):
        state = {"positions": [{"market": "crypto", "symbol": "ETHUSDT", "notional": 3700.0}]}
        verdict = advisors.risk_verdict(self.snapshot(), state, "crypto", "BTCUSDT",
                                        4000.0, 4000.0, extra_exposure=300.0)
        self.assertFalse(verdict.approved)
        notes = " ".join(verdict.notes)
        self.assertIn("محجوزة", notes)
        self.assertIn("لم تُنفّذ بعد", notes)
        self.assertNotIn("التعرض الإجمالي وصل الحد الأقصى", notes)

    def test_full_exposure_without_reserve_names_the_cap(self):
        state = {"positions": [{"market": "crypto", "symbol": "ETHUSDT", "notional": 4000.0}]}
        verdict = advisors.risk_verdict(self.snapshot(), state, "crypto", "BTCUSDT",
                                        4000.0, 4000.0)
        self.assertFalse(verdict.approved)
        notes = " ".join(verdict.notes)
        self.assertIn("سقف", notes)
        self.assertNotIn("التعرض الإجمالي وصل الحد الأقصى", notes)


class AllocationPriorityTests(unittest.TestCase):
    """المساحة تُستهلك بالترتيب: الأعلى درجة أولاً، لا الأبجدي أولاً.

    19 ديسمبر 2026: الملف ده بيختبر ترتيب التوزيع، مش تجميع العائلات، فبيثبّت
    فلاج العائلات مقفولاً حتى تبقى الدرجات محسوبة بنفس الطريقة في كل الأوضاع.
    """

    def setUp(self):
        self._flag = config.FAMILY_AGGREGATION
        config.FAMILY_AGGREGATION = False
        self.addCleanup(lambda: setattr(config, "FAMILY_AGGREGATION", self._flag))

    def test_higher_score_gets_the_room_before_the_earlier_alphabet(self):
        history = [{"date": "2026-01-01", "close": 100.0 + i * 0.5} for i in range(25)]
        snapshot = {"symbols": {sym: {"price": history[-1]["close"], "history": history}
                                for sym in ("BTCUSDT", "SOLUSDT")}}
        opinions = {
            "crypto_majors": [advisors.Opinion("crypto_majors", "BTCUSDT", 0.30, 0.9, ""),
                              advisors.Opinion("crypto_majors", "SOLUSDT", 0.95, 0.9, "")],
            "technical": [advisors.Opinion("technical", "BTCUSDT", 0.30, 0.9, ""),
                          advisors.Opinion("technical", "SOLUSDT", 0.95, 0.9, "")],
            "trend": [advisors.Opinion("trend", "BTCUSDT", 0.30, 0.9, ""),
                      advisors.Opinion("trend", "SOLUSDT", 0.95, 0.9, "")],
        }
        # 19 ديسمبر 2026: مركز قائم بـ3200 من 4000 = 80% تعرض. مع السقف 85% تبقى
        # مساحة 200 لصفقة واحدة بس، فالاختبار يفضل بيقيس الترتيب (الأعلى درجة
        # بياخد المساحة) لا مستوى السقف. كان 3700 (92.5%) على سقف 100%.
        state = {"markets": {"crypto": {"equity": 4000.0, "cash": 4000.0}},
                 "positions": [{"market": "crypto", "symbol": "ETHUSDT", "notional": 3200.0}],
                 "counters": {"losses": {}}}
        decisions = {d.symbol: d for d in panel.decide(snapshot, state, opinions, "2026-12-19")}
        self.assertEqual(decisions["SOLUSDT"].action, "BUY")
        self.assertGreater(decisions["SOLUSDT"].notional, 0.0)
        self.assertEqual(decisions["BTCUSDT"].action, "HOLD")
        self.assertIn("مساحة", decisions["BTCUSDT"].reason)


class MixedTotalTests(unittest.TestCase):
    def test_mark_markets_does_not_write_a_total(self):
        state = broker.new_state("2026-01-01")
        broker.mark_markets(state, {"symbols": {}})
        self.assertNotIn("total", state["last_equity"])
        self.assertIn("mixed_total_do_not_display", state["last_equity"])


if __name__ == "__main__":
    unittest.main()
