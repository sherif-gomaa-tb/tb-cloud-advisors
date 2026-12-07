"""الخبراء الثلاثة للسوق المصري والعالمي (شريف، 7 ديسمبر 2026، رسالة 74558575).

التغطية المطلوبة: رمز مصري، رمز عالمي، خبير غايب، ومصدر فاضي.
"""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tb import engine, market_facts, model, model_advisors  # noqa: E402

EGX = "COMI.CA"
GLOBAL = "SPY"
ADVISORS = ["egx_global_technical", "egx_global_fundamental", "egx_global_risk"]


def snapshot():
    return {"symbols": {
        EGX: {"price": 126.89, "prev_close": 125.5, "price_src": "tradingview",
              "price_date": "2026-12-07",
              "history": [{"date": "2026-11-%02d" % (i % 28 + 1), "close": 100 + i * 0.4}
                          for i in range(40)]},
        GLOBAL: {"price": 721.11, "prev_close": 715.0, "price_src": "yahoo_daily",
                 "price_date": "2026-12-05",
                 "history": [{"date": "2026-11-%02d" % (i % 28 + 1), "close": 600 + i * 3}
                             for i in range(40)]},
    }}


def facts(**kwargs):
    fundamentals = {EGX: {"pe": 6.43, "eps": 20.12, "revenue": 230151557000.0, "roe": 29.23,
                          "debt_to_equity": 0.22, "sector": "Finance", "market_cap": 429047441895.0,
                          "volume": 1880867.0, "avg_volume_10d": 2210514.0}}
    macro = {"dxy": {"level": 104.674, "change_pct": -0.0026},
             "us10y": {"level": 5.008, "change_pct": -0.0016}}
    state = {"positions": [], "markets": {"egx": {"equity": 100000.0}, "global": {"equity": 5988.75}}}
    return market_facts.build(snapshot(), state,
                              kwargs.get("fundamentals", fundamentals),
                              kwargs.get("macro", macro))


class AdvisorFake:
    """نموذج مزيّف يجيب لكل خبير على حدى، ويستطيع الفشل لخبير معيّن."""

    def __init__(self, stance=0.6, fail_for=(), neutral_for=()):
        self.stance = stance
        self.fail_for = set(fail_for)
        self.neutral_for = set(neutral_for)
        self.prompts = {}
        self.calls = 0

    def complete_json(self, system, user):
        self.calls += 1
        advisor = re.search(r"الخبير: (\S+)", user).group(1)
        self.prompts[advisor] = user
        if advisor in self.fail_for:
            raise model.ModelError("المزود غير متاح مؤقتاً (HTTP 503)")
        symbols = re.search(r"الرموز المطلوبة بالضبط: (.+)", user).group(1).split(", ")
        stance = 0.0 if advisor in self.neutral_for else self.stance
        confidence = 0.0 if stance == 0.0 else 0.7
        return {"advisor": advisor, "opinions": [
            {"symbol": symbol, "stance": stance, "confidence": confidence,
             "evidence": ["مكرر ربح 6.43", "السعر فوق المتوسط 20"],
             "levels": "120-130", "invalidation": "إغلاق تحت 118",
             "change_mind": "كسر المتوسط", "abstain": False,
             "reason": "الأرقام المعطاة تدعم اتجاهاً صاعداً بهدوء" if stance else
                       "الأرقام غير متاحة لهذا الرمز الآن، فالحياد بصفر هو الجواب الصحيح"}
            for symbol in symbols]}


def run(fake, built=None):
    built = built if built is not None else facts()
    return model_advisors.model_opinions(fake, snapshot(), {"positions": [], "markets": {}},
                                         list(ADVISORS), built)


class TestEgyptianSymbol(unittest.TestCase):
    def test_an_egyptian_symbol_gets_three_advisors(self):
        fake = AdvisorFake()
        opinions, statuses = run(fake)
        self.assertEqual(set(opinions), set(ADVISORS))
        for advisor in ADVISORS:
            symbols = [o.symbol for o in opinions[advisor]]
            self.assertIn(EGX, symbols, advisor)
            self.assertIn(GLOBAL, symbols, advisor)
            self.assertTrue(all(o.stance == 0.6 for o in opinions[advisor]), advisor)
        self.assertTrue(all(row["ok"] for row in statuses))

    def test_the_prompt_carries_the_scanner_numbers_not_inventions(self):
        fake = AdvisorFake()
        run(fake)
        prompt = fake.prompts["egx_global_fundamental"]
        comi = prompt.split("الرمز: COMI.CA")[1].split("-----")[0]
        self.assertIn("مكرر الربح 6.43", comi)
        self.assertIn("القطاع Finance", comi)
        self.assertIn("الإيرادات 230.2 مليار", comi)
        self.assertIn("عائد السند الأمريكي 10 سنوات 5.008", prompt)
        # لا رقم مخترع: السهم الذي غابت أرقامه يقول «غير متاح» صريحاً
        hrho = prompt.split("الرمز: HRHO.CA")[1].split("-----")[0]
        self.assertIn("مكرر الربح غير متاح", hrho)


class TestGlobalSymbol(unittest.TestCase):
    def test_a_global_symbol_gets_macro_numbers(self):
        fake = AdvisorFake()
        opinions, _ = run(fake)
        prompt = fake.prompts["egx_global_fundamental"]
        self.assertIn("الماكرو: الدولار 104.674", prompt)
        self.assertTrue(any(o.symbol == GLOBAL and o.stance == 0.6
                            for o in opinions["egx_global_fundamental"]))


class TestAbsentAdvisor(unittest.TestCase):
    def test_a_failed_advisor_has_no_vote_and_shows_in_quality(self):
        fake = AdvisorFake(fail_for={"egx_global_risk"})
        opinions, statuses = run(fake)
        # الخبير الغايب لا يعطي صوتاً: كل آرائه صفر، وسببها الخطأ لا السوق
        self.assertTrue(all(o.stance == 0.0 for o in opinions["egx_global_risk"]))
        self.assertIn("HTTP 503", opinions["egx_global_risk"][0].reason)
        self.assertTrue(all(not row["ok"] for row in statuses if row["advisor"] == "egx_global_risk"))
        quality = engine._model_quality(statuses, opinions, list(ADVISORS))
        self.assertIn("egx_global_risk", quality["advisors_silent"])
        self.assertTrue(quality["reduced_panel"])
        # ولا رمز مصري أو عالمي يصل لثلاث آراء فاعلة وهو ناقص خبيراً
        for symbol in (EGX, GLOBAL):
            active = sum(1 for items in opinions.values() for o in items
                         if o.symbol == symbol and o.active)
            self.assertEqual(active, 2, symbol)

    def test_a_neutral_advisor_is_not_silent_but_is_flagged(self):
        fake = AdvisorFake(neutral_for={"egx_global_fundamental"})
        opinions, statuses = run(fake)
        quality = engine._model_quality(statuses, opinions, list(ADVISORS))
        self.assertNotIn("egx_global_fundamental", quality["advisors_silent"])
        self.assertIn("egx_global_fundamental", quality["advisors_all_neutral"])


class TestEmptySource(unittest.TestCase):
    def test_empty_source_says_unavailable_and_invents_nothing(self):
        built = facts(fundamentals={}, macro={})
        fake = AdvisorFake(neutral_for=set(ADVISORS))
        opinions, statuses = run(fake, built)
        prompt = fake.prompts["egx_global_fundamental"]
        self.assertIn("غير متاح", prompt)
        self.assertIn("لا تخترع رقماً", prompt)
        for advisor in ADVISORS:
            self.assertTrue(all(o.stance == 0.0 for o in opinions[advisor]), advisor)
        coverage = built["coverage"]
        self.assertEqual(coverage["egx_with_fundamentals"], 0)
        self.assertFalse(coverage["macro_available"])


if __name__ == "__main__":
    unittest.main()
