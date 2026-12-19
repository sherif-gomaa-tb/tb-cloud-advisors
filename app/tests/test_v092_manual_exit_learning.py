"""المرحلة 2 — الإغلاق اليدوي يدخل التعلّم، بقياس منفصل (19 ديسمبر 2026).

الخلل الذي يحرسه هذا الملف: `close_now.py` (زرار البيع في اللوحة) كان بيقفل المركز
ويحفظ الحالة وخلاص — من غير `learning.apply_closed_trades` ولا `candidates.consider`
ولا `lessons.record_closed`. النتيجة: 33 صفقة قفلها إنسان (97% فوز، +135.70) لم تدخل
إحصاء دقة المستشارين ولا سجل الأخطاء ولا بوابة الأوزان وقت الإغلاق.

الحل: مسار إغلاق واحد (`learning.after_close`) بيناديه المحرك والمراقبة اللحظية
والزرار، ومسارا قياس منفصلان في `state["learning_lanes"]` يفصلان تعلّم الإغلاق
النظامي عن تعلّم الإغلاق البشري، بلا إعادة كتابة للسجل القديم.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tb import broker, candidates, config, learning, lessons, panel, report, state as tb_state  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import close_now  # noqa: E402


def trade(pnl, reason, symbol="X", rid=1, opinions=None):
    return {"id": rid, "symbol": symbol, "side": "long", "pnl": pnl, "r": pnl / 10.0,
            "exit_reason": reason, "opinions": opinions or {"technical": 0.5, "trend": -0.2},
            "closed": "2026-12-19"}


class LaneOfTests(unittest.TestCase):
    def test_manual_flag_wins(self):
        self.assertEqual(learning.lane_of({"manual_exit": True, "exit_reason": "وقف الخسارة"}),
                         learning.LANE_MANUAL)

    def test_old_manual_close_is_recognised_by_its_reason_without_a_flag(self):
        # الصفقات الـ33 القديمة مالهاش الوسم؛ بتتعرف بسبب الإغلاق اللي كتبه close_now.py
        self.assertEqual(learning.lane_of({"exit_reason": "إغلاق يدوي"}), learning.LANE_MANUAL)

    def test_system_closes_are_the_system_lane(self):
        for reason in ("وقف الخسارة", "الهدف", "انتهاء مدة الاحتفاظ"):
            self.assertEqual(learning.lane_of({"exit_reason": reason}), learning.LANE_SYSTEM)


class LaneMeasurementTests(unittest.TestCase):
    def test_manual_lane_moves_alone(self):
        state = {"weights": {"technical": 1.2}, "advisor_stats": {}}
        learning.update_lanes(state, [trade(9, "إغلاق يدوي", opinions={"technical": 0.9})], "2026-12-19")
        lanes = state["learning_lanes"]
        self.assertEqual(lanes[learning.LANE_MANUAL]["trades"], 1)
        self.assertGreater(lanes[learning.LANE_MANUAL]["weights"]["technical"], 1.0)
        self.assertNotIn(learning.LANE_SYSTEM, lanes)          # المسار النظامي ما اتحركش
        self.assertEqual(state["weights"], {"technical": 1.2})  # الأوزان التشغيلية ما اتلمستش

    def test_system_lane_moves_alone(self):
        state = {"weights": {}, "advisor_stats": {}}
        learning.update_lanes(state, [trade(-8, "وقف الخسارة")], "2026-12-19")
        self.assertEqual(state["learning_lanes"][learning.LANE_SYSTEM]["trades"], 1)
        self.assertNotIn(learning.LANE_MANUAL, state["learning_lanes"])

    def test_ledger_records_the_delta_per_trade(self):
        state = {"weights": {}, "advisor_stats": {}}
        learning.update_lanes(state, [trade(9, "إغلاق يدوي")], "2026-12-19")
        row = state["learning_ledger"][-1]
        self.assertEqual(row["lane"], learning.LANE_MANUAL)
        self.assertIn("technical", row["weight_deltas"])

    def test_ensure_lanes_backfills_from_history_without_touching_records(self):
        closed = [trade(9, "إغلاق يدوي", rid=i) for i in range(1, 4)]
        closed += [trade(-8, "وقف الخسارة", rid=i) for i in range(4, 6)]
        snapshot = json.loads(json.dumps(closed))
        state = {"closed": closed}
        learning.ensure_lanes(state, "2026-12-19")
        self.assertEqual(state["closed"], snapshot)  # مفيش وسم بأثر رجعي ولا كتابة على السجل
        self.assertEqual(state["learning_lanes"][learning.LANE_MANUAL]["trades"], 3)
        self.assertEqual(state["learning_lanes"][learning.LANE_SYSTEM]["trades"], 2)

    def test_ensure_lanes_is_idempotent(self):
        state = {"closed": [trade(9, "إغلاق يدوي")]}
        learning.ensure_lanes(state, "2026-12-19")
        first = json.loads(json.dumps(state["learning_lanes"]))
        learning.ensure_lanes(state, "2026-12-19")
        self.assertEqual(state["learning_lanes"], first)


class AfterCloseTests(unittest.TestCase):
    def test_manual_close_now_feeds_stats_candidates_and_lessons(self):
        state = {"weights": {}, "advisor_stats": {}, "counters": {"losses": {}},
                 "closed": [], "candidate_log": []}
        before = dict(state["advisor_stats"])
        counts = learning.after_close(state, [trade(-9, "إغلاق يدوي")], "2026-12-19")
        self.assertEqual(counts[learning.LANE_MANUAL], 1)
        self.assertTrue(state["advisor_stats"])                     # إحصاء الدقة اتحرك
        self.assertNotEqual(state["advisor_stats"], before)
        self.assertTrue(state["candidate_log"])                      # بوابة الأوزان اتشغلت
        self.assertEqual(len(state["mistakes"]), 1)                  # الخطأ اتسجل
        self.assertEqual(state["learning_lanes"][learning.LANE_MANUAL]["trades"], 1)

    def test_system_close_still_goes_through_the_same_path(self):
        state = {"weights": {}, "advisor_stats": {}, "counters": {"losses": {}},
                 "closed": [], "candidate_log": []}
        counts = learning.after_close(state, [trade(-9, "وقف الخسارة")], "2026-12-19")
        self.assertEqual(counts[learning.LANE_SYSTEM], 1)
        self.assertEqual(len(state["mistakes"]), 1)

    def test_empty_close_is_a_noop(self):
        state = {"weights": {}, "closed": []}
        self.assertEqual(learning.after_close(state, [], "2026-12-19"),
                         {learning.LANE_SYSTEM: 0, learning.LANE_MANUAL: 0})
        self.assertNotIn("mistakes", state)


class CloseNowEndToEndTests(unittest.TestCase):
    """زرار البيع: الصفقة تتقفل، تتوسم، وتدخل التعلّم كله — في نفس الاستدعاء."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.old_dir = config.STATE_DIR
        config.STATE_DIR = Path(self.tmp.name)
        self.addCleanup(lambda: setattr(config, "STATE_DIR", self.old_dir))
        self.old_close = (close_now.STATE_DIR, close_now.REQ_DIR, close_now.DONE)
        close_now.STATE_DIR = self.tmp.name
        close_now.REQ_DIR = str(Path(self.tmp.name) / "requests")
        close_now.DONE = str(Path(self.tmp.name) / "close-done.json")
        self.addCleanup(lambda: setattr(close_now, "STATE_DIR", self.old_close[0]))
        self.addCleanup(lambda: setattr(close_now, "REQ_DIR", self.old_close[1]))
        self.addCleanup(lambda: setattr(close_now, "DONE", self.old_close[2]))

    def _state(self):
        state = broker.new_state("2026-12-01")
        state["positions"] = [{
            "id": 7, "market": "crypto", "symbol": "BTCUSDT", "side": "long", "qty": 0.01,
            "entry": 100.0, "stop": 95.0, "target": 110.0, "notional": 1.0, "cost": 1.0,
            "risk_amount": 0.05, "opened": "2026-12-10", "score": 0.4,
            "opinions": {"technical": 0.5, "trend": 0.3},
        }]
        state["markets"]["crypto"]["cash"] = 1000.0
        state["marks"] = {"prices": {"BTCUSDT": 108.0}, "as_of": "2026-12-19T09:00:00Z"}
        tb_state.save(state, "live")

    def test_manual_close_records_flag_and_learning(self):
        self._state()
        record, drop = close_now.close_one("BTCUSDT", "req-1")
        self.assertTrue(record["ok"])
        self.assertTrue(drop)
        self.assertEqual(record["lane"], learning.LANE_MANUAL)
        state = tb_state.load("live")
        closed = state["closed"][-1]
        self.assertTrue(closed.get("manual_exit"))
        self.assertEqual(closed["exit_reason"], "إغلاق يدوي")
        self.assertEqual(state["learning_lanes"][learning.LANE_MANUAL]["trades"], 1)
        self.assertTrue(state["advisor_stats"]["technical"]["votes"] >= 1)
        self.assertTrue(state["candidate_log"])
        self.assertEqual(state.get("mistakes"), [])  # صفقة رابحة: مفيش خطأ يتسجل


class ManualLaneDecisionEffectTests(unittest.TestCase):
    def test_panel_attaches_lane_score_and_flip_flag(self):
        history = [{"date": "2026-01-01", "close": 100.0 + i * 0.5} for i in range(25)]
        snapshot = {"symbols": {sym: {"price": history[-1]["close"], "history": history}
                                for sym in ("BTCUSDT", "SOLUSDT")}}
        opinions = {
            "crypto_majors": [panel.advisors.Opinion("crypto_majors", "BTCUSDT", 0.30, 0.9, ""),
                              panel.advisors.Opinion("crypto_majors", "SOLUSDT", 0.30, 0.9, "")],
            "technical": [panel.advisors.Opinion("technical", "BTCUSDT", 0.60, 0.9, ""),
                          panel.advisors.Opinion("technical", "SOLUSDT", 0.60, 0.9, "")],
        }
        state = {"markets": {"crypto": {"equity": 4000.0, "cash": 4000.0}},
                 "positions": [], "counters": {"losses": {}},
                 "weights": {"technical": 2.0},
                 "learning_lanes": {learning.LANE_MANUAL: {"weights": {"technical": 0.4}, "trades": 5}}}
        decisions = {d.symbol: d for d in panel.decide(snapshot, state, opinions, "2026-12-19")}
        for decision in decisions.values():
            self.assertIsNotNone(decision.manual_lane_score)
        # technical وزن تشغيلي 2.0 مقابل 0.4 في المسار البشري: نفس الاتجاه لكن درجة مختلفة
        self.assertNotEqual(decisions["BTCUSDT"].manual_lane_score, decisions["BTCUSDT"].net_score)

    def test_without_manual_lane_nothing_is_attached(self):
        history = [{"date": "2026-01-01", "close": 100.0 + i * 0.5} for i in range(25)]
        snapshot = {"symbols": {"BTCUSDT": {"price": history[-1]["close"], "history": history}}}
        opinions = {"technical": [panel.advisors.Opinion("technical", "BTCUSDT", 0.5, 0.9, "")]}
        state = {"markets": {"crypto": {"equity": 4000.0, "cash": 4000.0}},
                 "positions": [], "counters": {"losses": {}}}
        decision = panel.decide(snapshot, state, opinions, "2026-12-19")[0]
        self.assertIsNone(decision.manual_lane_score)


class ReportLinesTests(unittest.TestCase):
    def test_report_shows_both_lanes_and_the_effect(self):
        state = {"weights": {"technical": 1.1}, "closed": [],
                 "learning_lanes": {learning.LANE_MANUAL: {"weights": {"technical": 0.9}, "trades": 33,
                                                           "pnl": 135.7, "last": "2026-12-19"},
                                    learning.LANE_SYSTEM: {"weights": {}, "trades": 67,
                                                           "pnl": -936.15, "last": "2026-12-19"}},
                 "learning_ledger": [{"date": "2026-12-19", "symbol": "BTCUSDT",
                                      "lane": learning.LANE_MANUAL, "pnl": 12.0}]}
        result = {"manual_lane_effect": {"scored": 40, "changed": ["BTCUSDT", "SOLUSDT"]}}
        text = "\n".join(report._manual_lane_lines(state, result))
        self.assertIn("الإغلاق البشري", text)
        self.assertIn("33", text)
        self.assertIn("2", text)
        self.assertIn("BTCUSDT", text)


if __name__ == "__main__":
    unittest.main()
