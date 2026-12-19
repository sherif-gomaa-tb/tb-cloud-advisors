"""v0.8.2: توسيع سوق العملات الرقمية إلى 100 زوج، مع تقسيم مكالمات الخبراء دفعات.

القاعدة: القائمة تكبر، والقواعد لا تتغير. هذه الاختبارات تحرس الاثنين معاً:
  - 100 زوج في السوق، والأسهم العالمية والمصرية كما هي.
  - كل خبير يغطي كل الرموز داخل مهمته، والمكالمة تُقسَّم دفعات صغيرة.
  - كل حدود المخاطرة والانضباط وقرار المجلس تبقى بأرقامها القديمة.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tb import broker, config, model_advisors, watch  # noqa: E402
from tb.model_advisors import model_expert_batch  # noqa: E402
from tests.test_engine import snapshot_for  # noqa: E402
from tests.test_v080 import Fake, directional  # noqa: E402

CRYPTO = list(config.MARKETS["crypto"]["symbols"])


def snap_all():
    return snapshot_for({s: [100 + i * 0.5 for i in range(130)] for s in CRYPTO})


class TestUniverse(unittest.TestCase):
    def test_hundred_crypto_pairs(self):
        self.assertEqual(len(CRYPTO), 100)
        self.assertEqual(len(set(CRYPTO)), 100)
        self.assertTrue(all(s.endswith("USDT") for s in CRYPTO))
        self.assertEqual(len(watch.SYMBOLS), 100)

    def test_other_markets_untouched(self):
        self.assertEqual(len(config.MARKETS["global"]["symbols"]), 4)
        self.assertEqual(len(config.MARKETS["egx"]["symbols"]), 12)

    def test_core_coins_kept(self):
        for symbol in ("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT", "ADAUSDT",
                       "LINKUSDT", "AVAXUSDT", "LTCUSDT", "DOTUSDT", "ATOMUSDT", "NEARUSDT",
                       "UNIUSDT", "AAVEUSDT", "BCHUSDT", "ETCUSDT"):
            self.assertIn(symbol, CRYPTO)


class TestBatching(unittest.TestCase):
    def test_experts_cover_whole_universe(self):
        for advisor in ("technical", "trend", "meanrev", "volatility", "fundamental",
                        "risk_expert", "skeptic"):
            self.assertEqual(set(model_advisors.ADVISOR_SYMBOLS[advisor]), set(CRYPTO), advisor)
        self.assertEqual(model_advisors.ADVISOR_SYMBOLS["crypto_majors"], ["BTCUSDT", "ETHUSDT"])

    def test_batches_split_and_cover_every_symbol(self):
        size = config.MODEL["batch_symbols"]
        chunks = -(-len(CRYPTO) // size)
        c = Fake([directional(CRYPTO) for _ in range(chunks)])
        ops, caut, sts = model_expert_batch(c, "technical", snap_all(), {})
        self.assertEqual(c.calls, chunks)
        self.assertEqual({o.symbol for o in ops}, set(CRYPTO))
        self.assertTrue(all(o.active for o in ops))

    def test_calls_per_cycle_stay_under_cap(self):
        size = config.MODEL["batch_symbols"]
        calls = sum(-(-len(symbols) // size) for symbols in model_advisors.ADVISOR_SYMBOLS.values())
        self.assertLessEqual(calls, config.MODEL["max_calls_per_run"])


class TestRulesUnchanged(unittest.TestCase):
    def test_risk_and_decision_numbers(self):
        self.assertEqual(config.RISK["risk_per_trade_pct"], 0.005)
        self.assertEqual(config.RISK["max_position_pct"], 0.12)
        self.assertEqual(config.RISK["max_exposure_pct"], 0.85)  # 19 ديسمبر: رقم واحد مع الحارس
        self.assertEqual(config.MARKET_LIMITS["egx"]["max_exposure_pct"], 0.40)
        self.assertEqual(config.DISCIPLINE["max_new_positions_per_day"], 15)
        self.assertEqual(config.DECISION["min_net_score"], 0.20)
        self.assertEqual(config.DECISION["min_agreement"], 0.51)  # 7 Dec: a 50/50 split is not a signal
        self.assertEqual(config.DECISION["min_votes"], 2)
        self.assertEqual(config.MARKETS["crypto"]["capital"], 4000.0)


class TestExposureCapBinds(unittest.TestCase):
    def test_hundred_symbols_cannot_exceed_crypto_cap(self):
        """حتى لو أرادت الدورة فتح صفقة على كل رمز، سقف التعرض وحده يحدّ العدد."""
        from tb import advisors
        state = broker.new_state("2026-12-04")
        cap = config.MARKETS["crypto"]["capital"] * config.RISK["max_exposure_pct"]
        per_trade = config.MARKETS["crypto"]["capital"] * config.RISK["max_position_pct"]
        # 19 ديسمبر 2026: السقف بقى 85% بدل 100%، فالرقم الثابت «12 ضعف» بقى قديم.
        # المعنى المحفوظ: مجموع الحد الأقصى لكل الأسماء أكبر بكثير من السقف، فالسقف
        # (لا عدد الأسماء) هو القيد الفعلي.
        self.assertGreater(per_trade * len(CRYPTO), cap)
        self.assertGreater(len(CRYPTO), int(cap / per_trade))    # أي أن السقف هو القيد الفعلي
        self.assertTrue(hasattr(advisors, "risk_verdict"))


if __name__ == "__main__":
    unittest.main()
