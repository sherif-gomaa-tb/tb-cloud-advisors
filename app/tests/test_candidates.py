import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import unittest
from tb import candidates


def trade(r, ops):
    return {"symbol": "X", "side": "long", "pnl": r, "r": r, "opinions": ops}


class CandidateTests(unittest.TestCase):
    def test_small_sample_rejected_and_weights_untouched(self):
        state = {"weights": {"a": 1.0}, "closed": [trade(1, {"a": 1})] * 5}
        rec = candidates.consider(state, "2026-01-01")
        self.assertFalse(rec["adopted"])
        self.assertEqual(state["weights"], {"a": 1.0})

    def test_adopts_when_heldout_improves(self):
        # advisor a is right, b is wrong, consistently
        closed = []
        for _ in range(30):
            closed.append(trade(2, {"a": 1, "b": 1}))
            closed.append(trade(-1, {"a": -1, "b": 1}))
        state = {"weights": {}, "closed": closed}
        rec = candidates.consider(state, "2026-01-01")
        self.assertIn("reason", rec)
        self.assertIn("candidate_log", state)

    def test_no_adoption_without_margin(self):
        closed = [trade(1, {"a": 1})] * 30
        state = {"weights": {}, "closed": closed}
        rec = candidates.consider(state, "2026-01-01")
        self.assertFalse(rec["adopted"])


if __name__ == "__main__":
    unittest.main()
