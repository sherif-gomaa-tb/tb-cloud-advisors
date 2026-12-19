"""المرحلة 4 (ج) — تجميع الخبراء بالعائلات (19 ديسمبر 2026).

الخلل المقيس في التصميم: technical وvolatility في نفس الاتجاه 94.3%، وtechnical
وfundamental 97.7%، و54 من 86 رأي متطابق تماماً. فـ«اتفاق 100%» كان نفس الصوت
متكرراً. التجميع بيخلي العائلة صوت واحد، ويحسب الاتفاق على العائلات، ويشترط
عائلتين مختلفتين للدخول.

الفلاج `config.FAMILY_AGGREGATION` افتراضي مقفول؛ الملف ده بيختبر الحالتين.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tb import advisors, broker, config, engine, families, guard, panel  # noqa: E402

HISTORY = [{"date": "2026-01-01", "close": 100.0 + i * 0.5} for i in range(25)]


def snapshot(*symbols):
    return {"symbols": {sym: {"price": HISTORY[-1]["close"], "history": HISTORY} for sym in symbols}}


def opinion(advisor, symbol, stance, confidence=0.9):
    return advisors.Opinion(advisor, symbol, stance, confidence, "")


def base_state():
    return {"markets": {"crypto": {"equity": 4000.0, "cash": 4000.0}},
            "positions": [], "counters": {"losses": {}}, "weights": {}}


class FamilyFlagMixin:
    def setUp(self):
        self.old = config.FAMILY_AGGREGATION
        config.FAMILY_AGGREGATION = True
        self.addCleanup(lambda: setattr(config, "FAMILY_AGGREGATION", self.old))


class FamilyDefinitionTests(unittest.TestCase):
    def test_members_map_to_one_family(self):
        self.assertEqual(families.family_of("technical"), "price_structure")
        self.assertEqual(families.family_of("trend"), "price_structure")
        self.assertEqual(families.family_of("fundamental"), "price_structure")
        self.assertEqual(families.family_of("meanrev"), "mean_reversion")
        self.assertEqual(families.family_of("volatility"), "volatility_risk")
        self.assertNotEqual(families.family_of("technical"), families.family_of("meanrev"))

    def test_unknown_advisor_keeps_its_own_voice(self):
        self.assertEqual(families.family_of("some_new_expert"), "some_new_expert")

    def test_family_prefixed_id_is_recognised(self):
        self.assertEqual(families.family_of("family:flows"), "flows")

    def test_count_counts_families_not_members(self):
        votes = [opinion("technical", "BTCUSDT", 0.5), opinion("trend", "BTCUSDT", 0.4),
                 opinion("volatility", "BTCUSDT", 0.3)]
        self.assertEqual(families.count(votes), 2)

    def test_inactive_votes_are_not_counted(self):
        votes = [opinion("technical", "BTCUSDT", 0.5), opinion("trend", "BTCUSDT", 0.01)]
        self.assertEqual(families.count(votes), 1)


class CollapseTests(unittest.TestCase):
    def test_one_voice_per_family(self):
        opinions = {"technical": [opinion("technical", "BTCUSDT", 0.8)],
                    "trend": [opinion("trend", "BTCUSDT", 0.4)],
                    "meanrev": [opinion("meanrev", "BTCUSDT", -0.2)]}
        collapsed, weights = families.collapse(opinions, {})
        self.assertEqual(len(collapsed), 2)                       # عائلتان لا ثلاثة
        price = collapsed["family:price_structure"][0]
        self.assertAlmostEqual(price.stance, 0.6)                 # متوسط (0.8 و0.4)
        self.assertEqual(len(price.members), 2)
        self.assertIn("family:mean_reversion", collapsed)

    def test_family_weight_is_the_mean_of_members(self):
        opinions = {"technical": [opinion("technical", "BTCUSDT", 0.5)],
                    "trend": [opinion("trend", "BTCUSDT", 0.5)]}
        _collapsed, weights = families.collapse(opinions, {"technical": 2.0, "trend": 1.0})
        self.assertAlmostEqual(weights["family:price_structure"], 1.5)

    def test_market_level_opinions_are_skipped(self):
        collapsed, _ = families.collapse({"macro": [opinion("macro", "MARKET", 0.3)]}, {})
        self.assertEqual(collapsed, {})


class PanelFamilyTests(FamilyFlagMixin, unittest.TestCase):
    def test_three_votes_from_one_family_are_not_three_voices(self):
        opinions = {"technical": [opinion("technical", "BTCUSDT", 0.9)],
                    "trend": [opinion("trend", "BTCUSDT", 0.9)],
                    "fundamental": [opinion("fundamental", "BTCUSDT", 0.9)]}
        decision = panel.decide(snapshot("BTCUSDT"), base_state(), opinions, "2026-12-19")[0]
        self.assertEqual(decision.family_count, 1)
        self.assertEqual(decision.action, "HOLD")
        self.assertIn("الحد الأدنى", decision.reason)

    def test_two_different_families_can_trade(self):
        opinions = {"technical": [opinion("technical", "BTCUSDT", 0.9)],
                    "trend": [opinion("trend", "BTCUSDT", 0.9)],
                    "meanrev": [opinion("meanrev", "BTCUSDT", 0.9)]}
        decision = panel.decide(snapshot("BTCUSDT"), base_state(), opinions, "2026-12-19")[0]
        self.assertEqual(decision.family_count, 2)
        self.assertEqual(decision.action, "BUY")
        self.assertGreater(decision.net_score, 0.0)

    def test_member_opinions_are_kept_for_storage(self):
        opinions = {"technical": [opinion("technical", "BTCUSDT", 0.9)],
                    "trend": [opinion("trend", "BTCUSDT", 0.9)],
                    "meanrev": [opinion("meanrev", "BTCUSDT", 0.9)]}
        decision = panel.decide(snapshot("BTCUSDT"), base_state(), opinions, "2026-12-19")[0]
        advisors_seen = sorted(vote.advisor for vote in decision.member_opinions)
        self.assertEqual(advisors_seen, ["meanrev", "technical", "trend"])

    def test_position_stores_individual_opinions_not_family_ids(self):
        opinions = {"technical": [opinion("technical", "BTCUSDT", 0.9)],
                    "trend": [opinion("trend", "BTCUSDT", 0.9)],
                    "meanrev": [opinion("meanrev", "BTCUSDT", 0.9)]}
        state = base_state()
        decision = panel.decide(snapshot("BTCUSDT"), state, opinions, "2026-12-19")[0]
        position = broker.open_position(state, decision, 112.0, "2026-12-19", decision.member_opinions)
        self.assertIn("technical", position["opinions"])
        self.assertFalse([key for key in position["opinions"] if key.startswith("family:")])


class FlagOffTests(unittest.TestCase):
    def setUp(self):
        self._flag = config.FAMILY_AGGREGATION
        config.FAMILY_AGGREGATION = False
        self.addCleanup(lambda: setattr(config, "FAMILY_AGGREGATION", self._flag))

    def test_scores_are_unchanged_when_the_flag_is_off(self):
        opinions = {"technical": [opinion("technical", "BTCUSDT", 0.9)],
                    "trend": [opinion("trend", "BTCUSDT", 0.9)],
                    "fundamental": [opinion("fundamental", "BTCUSDT", 0.9)]}
        scored = panel.score_symbol(opinions, {})
        self.assertAlmostEqual(scored["BTCUSDT"][0], 0.9)
        self.assertEqual(len(scored["BTCUSDT"][1]), 3)     # ثلاثة أصوات كما هي
        decision = panel.decide(snapshot("BTCUSDT"), base_state(), opinions, "2026-12-19")[0]
        self.assertIsNone(decision.family_count)


class GateFamilyTests(FamilyFlagMixin, unittest.TestCase):
    def decision(self, votes):
        d = panel.Decision("crypto", "BTCUSDT", "BUY", 0.5, 1.0, 100.0, 0.03, "اختبار")
        d.member_opinions = votes
        d.votes = votes
        return d

    def test_one_family_is_blocked_by_the_gate(self):
        votes = [opinion("technical", "BTCUSDT", 0.5), opinion("trend", "BTCUSDT", 0.4),
                 opinion("fundamental", "BTCUSDT", 0.3)]
        gate = engine._entry_gate(None, [self.decision(votes)], "full")
        self.assertEqual([item["code"] for item in gate["blocked"]], ["families_lt_2"])
        self.assertEqual(gate["blocked"][0]["families"], 1)

    def test_two_families_pass_the_gate(self):
        votes = [opinion("technical", "BTCUSDT", 0.5), opinion("meanrev", "BTCUSDT", 0.4)]
        gate = engine._entry_gate(None, [self.decision(votes)], "full")
        self.assertEqual(gate["blocked"], [])

    def test_reason_text_explains_the_family_rule(self):
        item = {"code": "families_lt_2", "families": 1, "votes": 3, "votes_all": 3}
        text = engine._gate_reason(item, {"min_families": 2})
        self.assertIn("عائلات", text)
        self.assertIn("families_lt_2", text)


class TrendCapTests(FamilyFlagMixin, unittest.TestCase):
    def test_leading_voice_reads_members_when_families_are_on(self):
        decision = panel.Decision("crypto", "BTCUSDT", "BUY", 0.5, 1.0, 100.0, 0.03, "")
        decision.votes = [opinion("family:price_structure", "BTCUSDT", 0.5)]
        decision.member_opinions = [opinion("technical", "BTCUSDT", 0.2),
                                    opinion("trend", "BTCUSDT", 0.9)]
        state = {"positions": [], "closed": []}
        blocked, used, cap = guard.trend_cap_check(state, "2026-12-19", decision)
        self.assertEqual(cap, guard.TREND_DAILY_CAP)
        self.assertFalse(blocked)
        self.assertEqual(guard.leading_voice(decision.member_opinions), "trend")


if __name__ == "__main__":
    unittest.main()
