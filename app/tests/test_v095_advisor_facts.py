"""المرحلة 4 (أ) — مدخلات وقاعدة حسم لكل خبير (19 ديسمبر 2026).

الخلل المقيس: كل خبراء الموديل كانوا بياخدوا نفس النص (`_market_snapshot_text`
واحد للجميع)، ونفس قاعدة الحسم حرفياً في CHECKLIST («غلّب الاتجاه على 20 يوماً
أولاً، ثم موقع السعر من المتوسطين»). النتيجة: technical وfundamental نفس الاتجاه
97.7%، و54 من 86 رأي متطابق تماماً — اتفاق بالمنطق لا بالصدفة.

الفلاج `config.ADVISOR_SPECIFIC_FACTS` افتراضي مقفول، ومنفصل عن فلاج العائلات.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tb import advisors, config, data, market_facts, model_advisors  # noqa: E402

HISTORY = [{"date": "2026-12-%02d" % (i % 28 + 1), "close": 100.0 + i * 0.7,
            "volume": 1000.0 + i * 25} for i in range(60)]


def snapshot(symbol="BTCUSDT", volume=True):
    history = [dict(point) for point in HISTORY]
    if not volume:
        for point in history:
            point.pop("volume", None)
    return {"symbols": {symbol: {"price": history[-1]["close"], "history": history,
                                 "source": "test"}}, "errors": [], "source": "live"}


def state_with_position():
    return {"positions": [{"symbol": "BTCUSDT", "market": "crypto", "notional": 200.0,
                           "side": "long"}],
            "markets": {"crypto": {"equity": 4000.0, "cash": 2000.0}},
            "mistakes": [{"symbol": "BTCUSDT", "side": "long", "r": -1.1,
                          "exit_reason": "وقف الخسارة"}]}


class TieBreakTests(unittest.TestCase):
    def test_the_unified_rule_is_gone(self):
        self.assertNotIn("غلّب الإشارة الأثقل", model_advisors.CHECKLIST)
        self.assertIn("قاعدة الحسم الخاصة بمهمتك", model_advisors.CHECKLIST)

    def test_each_advisor_has_its_own_rule(self):
        rules = {advisor_id: model_advisors.tie_break(advisor_id) for advisor_id in
                 ("trend", "meanrev", "volatility", "technical", "macro", "altcoins")}
        self.assertEqual(len(set(rules.values())), len(rules))

    def test_rules_match_their_missions(self):
        self.assertIn("60", model_advisors.tie_break("trend"))
        self.assertIn("z-score", model_advisors.tie_break("meanrev"))
        self.assertIn("اتساع السوق", model_advisors.tie_break("macro"))
        self.assertIn("دليلين", model_advisors.tie_break("altcoins"))

    def test_unknown_advisor_gets_a_neutral_rule(self):
        self.assertIn("الأقرب لمهمتك", model_advisors.tie_break("new_expert"))

    def test_system_prompts_differ_per_advisor(self):
        self.assertNotEqual(model_advisors._system_prompt("trend"),
                            model_advisors._system_prompt("meanrev"))
        self.assertIn("60", model_advisors._system_prompt("trend"))
        self.assertNotEqual(model_advisors._batch_system_prompt("technical"),
                            model_advisors._batch_system_prompt("volatility"))


class AdvisorBlockTests(unittest.TestCase):
    def test_every_advisor_reads_a_different_block(self):
        snap = snapshot()
        blocks = {}
        for advisor_id in ("crypto_majors", "altcoins", "technical", "fundamental", "macro",
                           "trend", "meanrev", "volatility", "risk_expert", "skeptic"):
            blocks[advisor_id] = model_advisors._advisor_context(snap, state_with_position(),
                                                                 "BTCUSDT", advisor_id)
        self.assertEqual(len(set(blocks.values())), len(blocks))

    def test_trend_sees_60_day_return_and_slope(self):
        text = model_advisors._advisor_context(snapshot(), {}, "BTCUSDT", "trend")
        self.assertIn("عائد 60 يوماً", text)
        self.assertIn("ميل المتوسط", text)

    def test_meanrev_sees_zscore_not_volume(self):
        text = model_advisors._advisor_context(snapshot(), {}, "BTCUSDT", "meanrev")
        self.assertIn("z-score", text)
        self.assertNotIn("الحجم:", text)

    def test_volume_reaches_the_flow_advisors(self):
        text = model_advisors._advisor_context(snapshot(), {}, "BTCUSDT", "fundamental")
        self.assertIn("الحجم:", text)
        self.assertIn("متوسط 10 أيام", text)

    def test_volume_absence_is_declared_not_invented(self):
        text = model_advisors._advisor_context(snapshot(volume=False), {}, "BTCUSDT", "fundamental")
        self.assertIn("غير متاح", text)

    def test_skeptic_sees_the_mistakes_log(self):
        text = model_advisors._advisor_context(snapshot(), state_with_position(), "BTCUSDT", "skeptic")
        self.assertIn("سجل الأخطاء", text)
        risk_text = model_advisors._advisor_context(snapshot(), state_with_position(), "BTCUSDT", "risk_expert")
        self.assertNotIn("سجل الأخطاء", risk_text)

    def test_funding_only_when_fresh(self):
        snap = snapshot()
        snap["positioning"] = {"fetched_at": "2026-12-19T09:00:00+00:00",
                               "symbols": {"BTCUSDT": {"funding_rate": 0.0001,
                                                       "as_of": {"funding_rate": "2099-01-01T00:00:00+00:00"}}}}
        fresh = model_advisors._advisor_context(snap, {}, "BTCUSDT", "crypto_majors")
        self.assertIn("التمويل والتمركز", fresh)
        snap["positioning"]["symbols"]["BTCUSDT"]["as_of"] = {"funding_rate": "2020-01-01T00:00:00+00:00"}
        stale = model_advisors._advisor_context(snap, {}, "BTCUSDT", "crypto_majors")
        self.assertNotIn("التمويل والتمركز", stale)


class ChunkBlocksFlagTests(unittest.TestCase):
    def setUp(self):
        self._flag = config.ADVISOR_SPECIFIC_FACTS
        self.addCleanup(lambda: setattr(config, "ADVISOR_SPECIFIC_FACTS", self._flag))

    def test_flag_off_keeps_the_shared_block(self):
        config.ADVISOR_SPECIFIC_FACTS = False
        snap = snapshot()
        a, _ = model_advisors._chunk_blocks("trend", ["BTCUSDT"], snap, None, {})
        b, _ = model_advisors._chunk_blocks("meanrev", ["BTCUSDT"], snap, None, {})
        self.assertEqual(a, b)

    def test_flag_on_gives_each_advisor_its_own_block(self):
        config.ADVISOR_SPECIFIC_FACTS = True
        snap = snapshot()
        a, _ = model_advisors._chunk_blocks("trend", ["BTCUSDT"], snap, None, {})
        b, _ = model_advisors._chunk_blocks("meanrev", ["BTCUSDT"], snap, None, {})
        self.assertNotEqual(a, b)


class MarketFactsSpecificTests(unittest.TestCase):
    def facts(self):
        row = {"symbol": "COMI.CA", "market": "egx", "price": 80.0, "change_pct": 0.01,
               "price_src": "tradingview", "price_date": "2026-12-19", "history_days": 60,
               "sma20": 78.0, "sma50": 75.0, "rsi14": 55.0, "atr_pct": 0.02,
               "chg_5d": 0.02, "chg_20d": 0.05, "position_weight": 0.1, "position_count": 1,
               "pe": 6.2, "eps": 12.0, "revenue": 1e9, "roe": 22.0, "debt_to_equity": 0.4,
               "sector": "بنوك", "market_cap": 1e10, "volume": 1e6, "avg_volume_10d": 8e5,
               "fundamentals_available": True}
        return {"symbols": {"COMI.CA": row}, "macro": {}, "coverage": {}}

    def test_technical_and_fundamental_no_longer_share_a_block(self):
        facts = self.facts()
        technical = market_facts.render(facts, "COMI.CA", "egx_global_technical", specific=True)
        fundamental = market_facts.render(facts, "COMI.CA", "egx_global_fundamental", specific=True)
        risk = market_facts.render(facts, "COMI.CA", "egx_global_risk", specific=True)
        self.assertNotEqual(technical, fundamental)
        self.assertIn("متوسط 20", technical)
        self.assertNotIn("مكرر الربح", technical)
        self.assertIn("مكرر الربح", fundamental)
        self.assertIn("ATR", risk)

    def test_flag_off_keeps_the_shared_market_block(self):
        facts = self.facts()
        a = market_facts.render(facts, "COMI.CA", "egx_global_technical")
        b = market_facts.render(facts, "COMI.CA", "egx_global_fundamental")
        self.assertEqual(a, b)


class CoinbaseVolumeTests(unittest.TestCase):
    def test_volume_is_kept_from_the_same_response(self):
        rows = [[1797638400, 1, 2, 0.5, 1.5, 12345.0],
                [1797552000, 1, 2, 0.5, 1.4, 999.0]]
        original = data._http_json
        data._http_json = lambda url: rows + [[1797000000 + i, 1, 2, 0.5, 1.0, 1.0] for i in range(30)]
        try:
            series = data.coinbase_daily("BTCUSDT", days=5)
        finally:
            data._http_json = original
        self.assertTrue(all("volume" in point for point in series))
        self.assertEqual(series[-1]["volume"], 12345.0)


if __name__ == "__main__":
    unittest.main()
