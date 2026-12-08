"""v0.9.1: إصلاح الاتصال والاستدعاء والتحقق، بلا أي تغيير في قواعد القرار.

حارس لثلاثة أعطال ظهرت في دورة 14:30Z يوم 8 ديسمبر 2026 (51 خانة فاشلة من 332،
وخبير واحد صامت تماماً):
  - رد فيه فاصلة زائدة أو كلام بعد الكائن كان يُسقط الدفعة كلها.
  - رمز يغيب من الرد كان يُسجَّل فاشلاً بلا سؤال ثانٍ، فيصمت الخبير في الدورة.
  - قيمة stance غير رقمية كانت تُسقط الرمز بلا إعادة.

القاعدة المحفوظة هنا: لا عتبة ولا حجم ولا وقف ولا وزن يتغير بهذا الإصلاح.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tb import advisors, config, engine, model, model_advisors  # noqa: E402
from tests.test_engine import snapshot_for  # noqa: E402
from tests.test_v080 import Fake, directional  # noqa: E402

SYMS = ["BTCUSDT", "ETHUSDT", "SOLUSDT"]


def snap():
    return snapshot_for({s: [100 + i * 0.5 for i in range(130)] for s in SYMS})


class TestJsonExtraction(unittest.TestCase):
    def test_trailing_comma_is_tolerated(self):
        payload = model.extract_json('{"opinions": [{"symbol": "BTCUSDT", "stance": 0.5,},],}')
        self.assertEqual(payload["opinions"][0]["symbol"], "BTCUSDT")

    def test_text_after_the_object_is_ignored(self):
        payload = model.extract_json('{"opinions": []} وهذه خلاصة {زائدة}')
        self.assertEqual(payload, {"opinions": []})

    def test_second_object_is_not_merged(self):
        payload = model.extract_json('{"a": 1}{"b": 2}')
        self.assertEqual(payload, {"a": 1})

    def test_code_fence_is_stripped(self):
        self.assertEqual(model.extract_json('```json\n{"a": 1}\n```'), {"a": 1})

    def test_braces_inside_strings_do_not_cut_the_object(self):
        payload = model.extract_json('{"reason": "وقف عند 98 } ثم كسر", "stance": 0.4}')
        self.assertEqual(payload["stance"], 0.4)
        self.assertIn("98 }", payload["reason"])

    def test_plain_text_is_still_rejected(self):
        with self.assertRaises(model.ModelError):
            model.extract_json("لا يوجد كائن هنا")


class TestMissingSymbolIsAskedAgain(unittest.TestCase):
    def test_missing_symbol_gets_one_follow_up_call(self):
        first = directional(["BTCUSDT", "ETHUSDT"])
        second = directional(["SOLUSDT"])
        fake = Fake([first, second])
        ops, _, statuses = model_advisors._batch_chunk(fake, "trend", snap(), {}, list(SYMS))
        self.assertEqual(fake.calls, 2)
        self.assertTrue(all(row["ok"] for row in statuses))
        self.assertEqual({o.symbol for o in ops}, set(SYMS))

    def test_a_complete_answer_costs_one_call(self):
        fake = Fake([directional(SYMS)])
        _, _, statuses = model_advisors._batch_chunk(fake, "trend", snap(), {}, list(SYMS))
        self.assertEqual(fake.calls, 1)
        self.assertTrue(all(row["ok"] for row in statuses))

    def test_still_missing_after_follow_up_keeps_the_original_reason(self):
        fake = Fake([directional(["BTCUSDT", "ETHUSDT"]), directional(["BTCUSDT"])])
        _, _, statuses = model_advisors._batch_chunk(fake, "trend", snap(), {}, list(SYMS))
        self.assertEqual(fake.calls, 2)
        rows = {row["symbol"]: row for row in statuses}
        self.assertFalse(rows["SOLUSDT"]["ok"])
        self.assertEqual(rows["SOLUSDT"]["error"], "غاب الرمز من الرد")

    def test_rejected_stance_is_asked_again(self):
        bad = directional(SYMS)
        bad["opinions"][1]["stance"] = "قوي جداً"
        good = directional(["ETHUSDT"])
        fake = Fake([bad, good])
        _, _, statuses = model_advisors._batch_chunk(fake, "trend", snap(), {}, list(SYMS))
        rows = {row["symbol"]: row for row in statuses}
        self.assertTrue(rows["ETHUSDT"]["ok"])
        self.assertTrue(all(row["ok"] for row in statuses))

    def test_rate_limit_stops_instead_of_asking_again(self):
        fake = Fake([model.RateLimitError("المزود طلب التمهّل (HTTP 429)")])
        _, _, statuses = model_advisors._batch_chunk(fake, "trend", snap(), {}, list(SYMS))
        self.assertEqual(fake.calls, 1)
        self.assertFalse(any(row["ok"] for row in statuses))


class TestQualityDetail(unittest.TestCase):
    def test_failures_are_counted_per_advisor_and_per_error(self):
        rows = [
            {"advisor": "egx_global_technical", "symbol": "COMI.CA", "ok": False, "attempts": 2,
             "error": "JSON غير صالح من النموذج"},
            {"advisor": "egx_global_technical", "symbol": "ETEL.CA", "ok": False, "attempts": 2,
             "error": "JSON غير صالح من النموذج"},
            {"advisor": "technical", "symbol": "BTCUSDT", "ok": False, "attempts": 1,
             "error": "غاب الرمز من الرد"},
            {"advisor": "technical", "symbol": "ETHUSDT", "ok": True, "attempts": 1, "error": ""},
        ]
        ops = {"technical": [advisors.Opinion("technical", "ETHUSDT", 0.4, 0.6, "سبب")]}
        quality = engine._model_quality(rows, ops, ["egx_global_technical", "technical"])
        self.assertEqual(quality["failed_by_advisor"], {"egx_global_technical": 2, "technical": 1})
        self.assertEqual(quality["failed_by_error"][0], ("JSON غير صالح من النموذج", 2))
        self.assertEqual(quality["silent_reason"], {"egx_global_technical": "JSON غير صالح من النموذج"})
        self.assertEqual(quality["advisors_silent"], ["egx_global_technical"])


class TestDecisionRulesUntouched(unittest.TestCase):
    def test_thresholds_sizes_stops_and_weights_are_the_same(self):
        self.assertEqual(config.RISK["risk_per_trade_pct"], 0.005)
        self.assertEqual(config.RISK["max_position_pct"], 0.12)
        self.assertEqual(config.MODEL["batch_symbols"], 25)
        self.assertEqual(engine.GATE_MIN_OPINIONS, 3)
        self.assertEqual(engine.GATE_MAX_FAILED_PCT, 20.0)
        self.assertEqual(engine.GATE_MAX_SILENT_ADVISORS, 3)
        self.assertEqual(engine.PANEL_SIZE, 10)


if __name__ == "__main__":
    unittest.main()
