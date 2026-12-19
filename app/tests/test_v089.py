"""v0.8.9: حارس التمدد — لا دخول مع اتجاه ممدود (8 ديسمبر 2026).

السبب من سجل سند نفسه: 39 صفقة مقفولة، 32 منها شورت. عند الدخول كانت 33 من 35 صفقة
قابلة للقياس متوافقة مع اتجاه هابط بالفعل (عائد 20 يوماً بين -13% و-35% لعملات كبرى)،
والمستشار الوحيد الذي قال «ممدود، مرشح ارتداد» كان مستشار الارتداد (+0.5 في 32 من 37)
وكان محقاً 28 من 37 تحت قاعدة التصحيح الحالية، لكن صوته ما كانش يوصل. النتيجة: 24 من
32 شورت اتقفلوا على وقف الخسارة مع الارتداد.

هذا التغيير الوحيد: منع الدخول في اتجاه حركة ممدودة، بالعتبة نفسها على الجهتين.
لا يمس الوقف ولا الحجم ولا أي قاعدة خروج، ولا أي حد مخاطرة.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tb import advisors, broker, config, panel  # noqa: E402

SYMBOL = "BTCUSDT"


def closes(from_price, to_price, n=21):
    step = (to_price - from_price) / float(n - 1)
    return [round(from_price + step * i, 6) for i in range(n)]


def snapshot(values, symbol=SYMBOL):
    history = [{"close": value, "date": "2026-12-%02d" % (i % 28 + 1)} for i, value in enumerate(values)]
    return {"as_of": "t", "source": "sample", "errors": [],
            "symbols": {symbol: {"history": history, "price": values[-1], "prev_close": values[-2]}}}


def opinions(stance, symbol=SYMBOL):
    # 19 ديسمبر 2026: خبيران من عائلتين مختلفتين (بنية السعر والارتداد) حتى يصل
    # القرار لحارس التمدد في وضعي تجميع العائلات (مقفول ومفتوح). الحارس نفسه لا
    # علاقة له بالتجميع، وتغيير تركيبة الخبراء لا يغيّر ما يختبره هذا الملف.
    return {"technical": [advisors.Opinion("technical", symbol, stance, 0.9, "اختبار")],
            "meanrev": [advisors.Opinion("meanrev", symbol, stance, 0.9, "اختبار")]}


def decide(values, stance, today="2026-12-08"):
    state = broker.new_state("2026-12-01")
    return panel.decide(snapshot(values), state, opinions(stance), today)[0]


class TestExtensionGuard(unittest.TestCase):
    def setUp(self):
        self._saved = config.DECISION.get("max_extension_pct")

    def tearDown(self):
        config.DECISION["max_extension_pct"] = self._saved

    def test_short_into_a_stretched_drop_is_blocked(self):
        decision = decide(closes(100.0, 75.0), -0.8)
        self.assertEqual(decision.action, "HOLD")
        self.assertEqual(decision.blocked_by, ["extension"])
        self.assertIn("ممدودة", decision.reason)

    def test_long_into_a_stretched_rise_is_blocked(self):
        decision = decide(closes(100.0, 125.0), 0.8)
        self.assertEqual(decision.action, "HOLD")
        self.assertEqual(decision.blocked_by, ["extension"])

    def test_long_into_a_stretched_drop_is_a_fade_not_a_chase(self):
        # شراء بعد هبوط حاد ارتداد، مش مطاردة: الحارس لا يمنعه.
        decision = decide(closes(100.0, 75.0), 0.8)
        self.assertEqual(decision.action, "BUY")

    def test_short_into_a_stretched_rise_is_a_fade_not_a_chase(self):
        decision = decide(closes(100.0, 125.0), -0.8)
        self.assertEqual(decision.action, "SELL")

    def test_short_inside_the_band_is_allowed(self):
        decision = decide(closes(100.0, 90.0), -0.8)
        self.assertEqual(decision.action, "SELL")
        self.assertGreater(decision.notional, 0.0)
        self.assertGreater(decision.stop_pct, 0.0)

    def test_long_inside_the_band_is_allowed(self):
        decision = decide(closes(100.0, 110.0), 0.8)
        self.assertEqual(decision.action, "BUY")

    def test_short_history_leaves_the_guard_inactive(self):
        decision = decide(closes(100.0, 75.0, n=20), -0.8)
        self.assertEqual(decision.action, "SELL")

    def test_guard_does_not_touch_size_or_stop(self):
        values = closes(100.0, 75.0)
        blocked = decide(values, -0.8)
        config.DECISION["max_extension_pct"] = None
        unguarded = decide(values, -0.8)
        self.assertEqual(blocked.action, "HOLD")
        self.assertEqual(blocked.notional, 0.0)
        self.assertEqual(blocked.stop_pct, 0.0)
        self.assertEqual(unguarded.action, "SELL")
        # الحجم والوقف يفضلوا من نفس مسار إدارة المخاطر بالحرف: الحارس يمنع الدخول فقط.
        state = broker.new_state("2026-12-01")
        market = state["markets"]["crypto"]
        verdict = advisors.risk_verdict(snapshot(values), state, "crypto", SYMBOL,
                                       market["equity"], market["cash"])
        self.assertAlmostEqual(unguarded.notional, market["equity"] * verdict.max_notional_pct, places=9)
        self.assertAlmostEqual(unguarded.stop_pct, verdict.stop_pct, places=9)

    def test_threshold_is_symmetric(self):
        cap = config.DECISION["max_extension_pct"]
        down = panel.extension_pct(snapshot(closes(100.0, 100.0 * (1 - cap))), SYMBOL)
        up = panel.extension_pct(snapshot(closes(100.0, 100.0 * (1 + cap))), SYMBOL)
        self.assertAlmostEqual(abs(down), abs(up), places=9)


if __name__ == "__main__":
    unittest.main()
