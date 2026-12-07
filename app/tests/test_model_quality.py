"""v0.9.0: جودة آراء الدورة تُسجَّل، فدورة بلجنة ناقصة لا تبدو مثل دورة كاملة."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tb import advisors, engine  # noqa: E402


class TestModelQuality(unittest.TestCase):
    def _rows(self):
        return [
            {"advisor": "macro", "symbol": "BTCUSDT", "ok": False, "attempts": 2,
             "error": "المزود رفض الطلب (HTTP 503)"},
            {"advisor": "technical", "symbol": "BTCUSDT", "ok": True, "attempts": 1, "error": ""},
            {"advisor": "technical", "symbol": "ETHUSDT", "ok": False, "attempts": 1,
             "error": "بيانات غير كافية"},
        ]

    def test_reduced_panel_is_flagged_with_the_counts(self):
        ops = {"technical": [advisors.Opinion("technical", "BTCUSDT", 0.5, 0.6, "سبب")]}
        quality = engine._model_quality(self._rows(), ops, ["macro", "technical"])
        self.assertEqual(quality["slots"], 3)
        self.assertEqual(quality["ok"], 1)
        self.assertEqual(quality["failed"], 2)
        self.assertEqual(quality["failed_provider"], 1)
        self.assertEqual(quality["failed_no_data"], 1)
        self.assertEqual(quality["advisors_silent"], ["macro"])
        self.assertEqual(quality["min_opinions"], 1)
        self.assertTrue(quality["reduced_panel"])

    def test_a_full_panel_is_not_flagged(self):
        rows = [{"advisor": a, "symbol": s, "ok": True, "attempts": 1, "error": ""}
                for a in ("macro", "technical") for s in ("BTCUSDT", "ETHUSDT")]
        ops = {a: [advisors.Opinion(a, "BTCUSDT", 0.5, 0.6, "سبب"),
                   advisors.Opinion(a, "ETHUSDT", 0.4, 0.6, "سبب")]
               for a in ("macro", "technical")}
        quality = engine._model_quality(rows, ops, ["macro", "technical"])
        self.assertEqual(quality["failed"], 0)
        self.assertEqual(quality["min_opinions"], 2)
        self.assertFalse(quality["reduced_panel"])


if __name__ == "__main__":
    unittest.main()
