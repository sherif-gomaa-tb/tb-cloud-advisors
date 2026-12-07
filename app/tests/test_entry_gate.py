"""بوابة جودة اللجنة (موافقة المالك، 7 ديسمبر 2026، 18:38).

الشروط الثلاثة على الدخول فقط: خبير غايب، نسبة خانات فاشلة فوق 20%، أو رمز
بأقل من ثلاث آراء فاعلة. الخروج والوقف لا يمرّان من هذه البوابة.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tb import engine  # noqa: E402


class Vote:
    def __init__(self, advisor="crypto_majors", active=True):
        self.advisor = advisor
        self.active = active


class Decision:
    """votes = آراء الخبراء العشرة، rule = آراء القواعد (لا تُحتسب في الشرط الثالث)."""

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
            "min_opinions": 3, "median_opinions": 4, "reduced_panel": bool(silent) or failed_pct >= 20.0}


class TestEntryGate(unittest.TestCase):
    def test_silent_advisor_blocks_every_entry(self):
        gate = engine._entry_gate(quality(silent=["macro"]),
                                  [Decision("BTCUSDT", "BUY"), Decision("ETHUSDT", "SELL")], "intraday")
        self.assertEqual(gate["codes"], ["advisor_silent"])
        self.assertEqual(gate["blocked_count"], 2)
        self.assertTrue(all(item["code"] == "advisor_silent" for item in gate["blocked"]))

    def test_failed_slots_over_20_percent_blocks(self):
        gate = engine._entry_gate(quality(failed_pct=21.0), [Decision("BTCUSDT", "BUY")], "intraday")
        self.assertEqual(gate["codes"], ["failed_slots_gt_20"])
        self.assertEqual(gate["blocked_count"], 1)

    def test_exactly_20_percent_does_not_block(self):
        gate = engine._entry_gate(quality(failed_pct=20.0), [Decision("BTCUSDT", "BUY")], "intraday")
        self.assertEqual(gate["codes"], [])
        self.assertEqual(gate["blocked_count"], 0)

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
        gate = engine._entry_gate(quality(silent=["macro"]),
                                  [Decision("BTCUSDT", "HOLD", votes=1)], "intraday")
        self.assertEqual(gate["blocked_count"], 0)

    def test_without_a_model_layer_the_vote_rule_still_applies(self):
        gate = engine._entry_gate(None, [Decision("BTCUSDT", "BUY", votes=2)], "intraday")
        self.assertEqual(gate["codes"], [])
        self.assertFalse(gate["quality_available"])
        self.assertEqual(gate["blocked"][0]["code"], "opinions_lt_3")
        self.assertTrue(gate["note"])

    def test_reason_names_the_code(self):
        gate = engine._entry_gate(quality(silent=["macro", "skeptic"]), [Decision("BTCUSDT", "BUY")], "intraday")
        text = engine._gate_reason(gate["blocked"][0], gate)
        self.assertIn("advisor_silent", text)
        self.assertIn("macro", text)


if __name__ == "__main__":
    unittest.main()
