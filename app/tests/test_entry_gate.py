"""بوابة جودة اللجنة بعتبة (موافقة صاحب الحساب عبر Main، 7 ديسمبر 2026، 23:30).

القاعدة: خبير أو اثنان صامتان لا يمنعان الدخول؛ المنع الكلي من ثلاثة خبراء صامتين
أو أكثر (أقل من 7 من 10 صالحين = فشل لجنة 30%). وقاعدة الآراء لكل رمز زي ما هي.
الخروج والوقف لا يمرّان من هذه البوابة.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tb import config, engine  # noqa: E402


class Vote:
    def __init__(self, advisor="crypto_majors", active=True):
        self.advisor = advisor
        self.active = active


class Decision:
    """votes = آراء الخبراء العشرة، rule = آراء القواعد (لا تُحتسب في قاعدة الآراء)."""

    def __init__(self, symbol, action, votes=3, reason="", inactive=0, rule=0):
        self.symbol = symbol
        self.action = action
        self.votes = ([Vote("crypto_majors", True) for _ in range(votes)]
                      + [Vote("rules_trend", True) for _ in range(rule)]
                      + [Vote("altcoins", False) for _ in range(inactive)])
        self.notional = 100.0
        self.reason = reason
        self.net_score = 0.6
        self.market = "crypto"


def quality(silent=(), failed_pct=0.0):
    return {"slots": 100, "failed": int(failed_pct), "failed_pct": failed_pct,
            "advisors_silent": list(silent), "advisors": 10,
            "min_opinions": 3, "median_opinions": 4,
            "reduced_panel": len(list(silent)) >= 3 or failed_pct >= 20.0}


class TestEntryGateThreshold(unittest.TestCase):
    """قاعدة «3 آراء من خبراء الموديل» هي القاعدة السارية لما تجميع العائلات مقفول.

    19 ديسمبر 2026: مع الفلاج مفتوح الشرط بقى «عائلتين مختلفتين»، والقاعدة دي
    بتتغطى في test_v094_families.GateFamilyTests. هنا نثبّت الفلاج مقفولاً حتى
    يبقى الاختبار بيثبت القاعدة اللي بيسري عليها، لا قاعدة تانية.
    """

    def setUp(self):
        self._flag = config.FAMILY_AGGREGATION
        config.FAMILY_AGGREGATION = False
        self.addCleanup(lambda: setattr(config, "FAMILY_AGGREGATION", self._flag))
    def test_one_silent_expert_does_not_block(self):
        gate = engine._entry_gate(quality(silent=["egx_global_fundamental"]),
                                  [Decision("ETHUSDT", "BUY", votes=3)], "intraday")
        self.assertEqual(gate["codes"], [])
        self.assertEqual(gate["blocked_count"], 0)
        self.assertEqual(gate["silent_count"], 1)
        self.assertFalse(gate["panel_blocked"])

    def test_two_silent_experts_do_not_block(self):
        gate = engine._entry_gate(quality(silent=["macro", "technical"]),
                                  [Decision("BTCUSDT", "BUY", votes=4)], "intraday")
        self.assertEqual(gate["blocked_count"], 0)
        self.assertFalse(gate["panel_blocked"])

    def test_three_silent_experts_block_every_entry(self):
        gate = engine._entry_gate(quality(silent=["macro", "technical", "volatility"]),
                                  [Decision("BTCUSDT", "BUY"), Decision("ETHUSDT", "SELL")], "intraday")
        self.assertEqual(gate["codes"], ["advisor_silent"])
        self.assertEqual(gate["blocked_count"], 2)
        self.assertTrue(gate["panel_blocked"])
        self.assertEqual(gate["silent_count"], 3)
        self.assertEqual(gate["max_silent_advisors"], 3)
        self.assertTrue(all(item["code"] == "advisor_silent" for item in gate["blocked"]))

    def test_silent_count_is_logged_even_when_the_gate_passes(self):
        gate = engine._entry_gate(quality(silent=["egx_global_fundamental"]),
                                  [Decision("ETHUSDT", "BUY", votes=3)], "intraday")
        self.assertEqual(gate["silent_advisors"], ["egx_global_fundamental"])
        self.assertEqual(gate["panel_size"], 10)

    def test_failed_slots_are_logged_but_do_not_block_on_their_own(self):
        gate = engine._entry_gate(quality(silent=["macro"], failed_pct=21.0),
                                  [Decision("BTCUSDT", "BUY", votes=3)], "intraday")
        self.assertEqual(gate["codes"], [])
        self.assertEqual(gate["blocked_count"], 0)
        self.assertEqual(gate["quality_flags"], ["failed_slots_gt_20"])
        self.assertAlmostEqual(gate["failed_pct"], 21.0)

    def test_exactly_20_percent_is_not_flagged(self):
        gate = engine._entry_gate(quality(failed_pct=20.0), [Decision("BTCUSDT", "BUY")], "intraday")
        self.assertEqual(gate["quality_flags"], [])
        self.assertEqual(gate["codes"], [])

    def test_two_opinions_block_only_that_symbol(self):
        gate = engine._entry_gate(quality(), [Decision("BTCUSDT", "BUY", votes=2),
                                              Decision("ETHUSDT", "BUY", votes=3)], "intraday")
        self.assertEqual([item["symbol"] for item in gate["blocked"]], ["BTCUSDT"])
        self.assertEqual(gate["blocked"][0]["code"], "opinions_lt_3")

    def test_inactive_opinions_do_not_count(self):
        gate = engine._entry_gate(quality(), [Decision("BTCUSDT", "BUY", votes=2, inactive=5)], "intraday")
        self.assertEqual(gate["blocked"][0]["code"], "opinions_lt_3")
        self.assertEqual(gate["blocked"][0]["votes"], 2)

    def test_rule_opinions_do_not_count_towards_the_three(self):
        gate = engine._entry_gate(quality(), [Decision("BTCUSDT", "BUY", votes=1, rule=2)], "intraday")
        self.assertEqual(gate["blocked"][0]["code"], "opinions_lt_3")
        self.assertEqual(gate["blocked"][0]["votes"], 1)
        self.assertEqual(gate["blocked"][0]["votes_all"], 3)

    def test_three_model_opinions_pass_even_with_rule_opinions_around(self):
        gate = engine._entry_gate(quality(), [Decision("BTCUSDT", "BUY", votes=3, rule=4)], "intraday")
        self.assertEqual(gate["blocked_count"], 0)

    def test_holds_are_never_touched(self):
        gate = engine._entry_gate(quality(silent=["a", "b", "c"]),
                                  [Decision("BTCUSDT", "HOLD", votes=1)], "intraday")
        self.assertEqual(gate["blocked_count"], 0)

    def test_without_a_model_layer_the_vote_rule_still_applies(self):
        gate = engine._entry_gate(None, [Decision("BTCUSDT", "BUY", votes=2)], "intraday")
        self.assertEqual(gate["codes"], [])
        self.assertFalse(gate["quality_available"])
        self.assertFalse(gate["panel_blocked"])
        self.assertEqual(gate["blocked"][0]["code"], "opinions_lt_3")
        self.assertTrue(gate["note"])

    def test_reason_names_the_count_and_the_absent_experts(self):
        gate = engine._entry_gate(quality(silent=["macro", "technical", "volatility"]),
                                  [Decision("BTCUSDT", "BUY")], "intraday")
        text = engine._gate_reason(gate["blocked"][0], gate)
        self.assertIn("advisor_silent", text)
        self.assertIn("3 من 10", text)
        self.assertIn("macro", text)


class TestPanelStreak(unittest.TestCase):
    def _state(self, silent_counts):
        """دورات قديمة (الأحدث آخر القائمة) بعدد خبراء صامتين لكل واحدة."""
        records = []
        for index, count in enumerate(silent_counts):
            records.append({"at": "2026-12-07T%02d:00:00+00:00" % (10 + index),
                            "entry_gate": {"silent_advisors": ["x"] * count}})
        return {"days": [], "midday_days": [], "intraday_days": records}

    def test_streak_counts_the_current_cycle_and_previous_degraded_ones(self):
        state = self._state([3, 4])
        self.assertEqual(engine._panel_silent_streak(state, 3, 3), 3)

    def test_streak_stops_at_the_first_healthy_cycle(self):
        state = self._state([1, 3])
        self.assertEqual(engine._panel_silent_streak(state, 3, 3), 2)

    def test_no_streak_when_the_current_cycle_is_above_threshold_only(self):
        state = self._state([1, 1])
        self.assertEqual(engine._panel_silent_streak(state, 1, 3), 0)

    def test_streak_reaches_the_report_alert_at_three(self):
        gate = engine._entry_gate(quality(silent=["a", "b", "c"]),
                                  [Decision("BTCUSDT", "BUY")], "intraday", streak=3)
        self.assertEqual(gate["degraded_streak"], 3)
        self.assertEqual(gate["degraded_streak_threshold"], 3)


if __name__ == "__main__":
    unittest.main()
