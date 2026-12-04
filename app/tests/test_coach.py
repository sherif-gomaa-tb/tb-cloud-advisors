import unittest
from tb import coach, model


class FakeClient:
    def __init__(self, payload=None, exc=None):
        self.payload, self.exc, self.available = payload, exc, True
        self.calls = 0

    def complete_json(self, s, u):
        self.calls += 1
        if self.exc:
            raise self.exc
        return self.payload


def state(n=40, hits=30):
    return {"daily_scores": {a: {"n": n, "hits": hits} for a in coach.VOTERS}}


def good(change=0.05):
    return {"advisors": {a: {"verdict": "green", "note": "ok", "mult_change": change} for a in coach.VOTERS}, "summary": "s"}


class CoachTests(unittest.TestCase):
    def test_success_changes_within_range(self):
        s = state(); c = FakeClient(good())
        r = coach.run(s, "2026-12-05", c)
        self.assertTrue(r["ran"]); self.assertEqual(c.calls, 1)
        self.assertEqual(s["coach"]["mult"]["technical"], 1.05)
        self.assertNotIn("egx", s["coach"]["mult"])

    def test_retired_advisor_in_reply_changes_nothing(self):
        s = state(); pl = good(); pl["advisors"]["egx"] = {"verdict": "green", "note": "x", "mult_change": 0.05}
        r = coach.run(s, "d", FakeClient(pl))
        self.assertFalse(r["ran"]); self.assertNotIn("mult", s["coach"])

    def test_api_failure_changes_nothing(self):
        s = state(); r = coach.run(s, "d", FakeClient(exc=model.ModelError("x")))
        self.assertFalse(r["ran"]); self.assertNotIn("mult", s["coach"])

    def test_invalid_json_changes_nothing(self):
        s = state(); r = coach.run(s, "d", FakeClient(payload="junk"))
        self.assertFalse(r["ran"]); self.assertNotIn("mult", s["coach"])

    def test_out_of_range_request_changes_nothing(self):
        s = state(); r = coach.run(s, "d", FakeClient(good(0.5)))
        self.assertFalse(r["ran"]); self.assertNotIn("mult", s["coach"])

    def test_under_30_opinions_no_action(self):
        s = state(10, 9); coach.run(s, "d", FakeClient(good()))
        self.assertEqual(s["coach"]["mult"]["technical"], 1.0)

    def test_red_steps_down_floor_and_probation(self):
        s = state(100, 30)
        for i in range(30):
            coach.run(s, "d%d" % i, FakeClient(good(-0.05)))
        self.assertEqual(s["coach"]["mult"]["technical"], 0.5)
        self.assertIn("technical", s["coach"]["probation"])

    def test_no_key_does_not_run(self):
        r = coach.run(state(), "d", None, env={})
        self.assertFalse(r["ran"])

    def test_separate_coach_key(self):
        c = coach._client(None, {"TB_COACH_API_KEY": "k", "TB_COACH_MODEL": "m"})
        self.assertTrue(c.available)


if __name__ == "__main__":
    unittest.main()
