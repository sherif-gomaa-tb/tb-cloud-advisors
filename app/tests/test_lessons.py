import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import unittest
from tb import lessons


def loss(symbol, day):
    return {"symbol": symbol, "side": "long", "pnl": -10.0, "r": -1.0, "exit_reason": "stop",
            "opinions": {"a": 0.5, "b": -0.2}}


class LessonTests(unittest.TestCase):
    def test_repeated_losses_block_same_symbol_only(self):
        state = {"closed": [loss("X", i) for i in range(3)]}
        lessons.record_closed(state, state["closed"], "2026-01-10")
        self.assertIsNotNone(lessons.is_blocked(state, "X", "long", "2026-01-11"))
        self.assertIsNone(lessons.is_blocked(state, "Y", "long", "2026-01-11"))
        self.assertIsNone(lessons.is_blocked(state, "X", "short", "2026-01-11"))
        self.assertIsNone(lessons.is_blocked(state, "X", "long", "2026-02-01"))
        self.assertEqual(state["mistakes"][0]["advisors_aligned_with_loss"], ["a"])

    def test_two_losses_no_lesson(self):
        state = {"closed": [loss("X", i) for i in range(2)]}
        lessons.record_closed(state, state["closed"], "2026-01-10")
        self.assertEqual(state.get("lessons"), [])

    def test_summary_empty(self):
        self.assertIsNone(lessons.summary({})["win_rate"])


if __name__ == "__main__":
    unittest.main()
