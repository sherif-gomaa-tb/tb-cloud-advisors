import unittest
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tb import advisors, broker, scoring  # noqa: E402
from tests.test_engine import snapshot_for  # noqa: E402


class TestScoring(unittest.TestCase):
    def test_every_voter_scored_next_day_and_nonvoters_marked(self):
        state = broker.new_state("2026-01-01")
        prices = {s: [100 + i for i in range(130)] for s in ["EGX30", "^SPX", "^NDX", "BTCUSDT", "ETHUSDT", "SOLUSDT"]}
        snap = snapshot_for(prices)
        ops = advisors.collect_opinions(snap, state)
        scoring.update(state, snap, "2026-05-01")
        scoring.record(state, ops, snap, "2026-05-01")
        self.assertTrue(state["score_pending"])
        up = snapshot_for({s: v + [v[-1] * 1.02] for s, v in prices.items()})
        scoring.update(state, up, "2026-05-02")
        self.assertEqual(state["score_pending"], [])
        rows = {r["advisor"]: r for r in scoring.table(state)}
        self.assertGreater(rows["crypto_majors"]["n"], 0)
        self.assertEqual(rows["crypto_majors"]["hits"], rows["crypto_majors"]["n"])
        self.assertFalse(rows["risk"]["voter"])

    def test_same_day_not_scored(self):
        state = {"score_pending": [{"date": "2026-05-01", "advisor": "crypto_majors", "symbol": "BTCUSDT", "stance": 1, "price": 100}]}
        snap = snapshot_for({"BTCUSDT": [100, 110]})
        scoring.update(state, snap, "2026-05-01")
        self.assertNotIn("crypto_majors", state.get("daily_scores", {}))


if __name__ == "__main__":
    unittest.main()
