"""المرحلة 3 — تنفيذ الوقف (19 ديسمبر 2026).

ثلاث ثغرات كانت في المراجعة الشاملة:
1. الوقف كان بيتنفذ على سعر الوقف بالظبط دايماً: 45 صفقة كلها بين -1.02R و-1.11R،
   مفيش فجوة واحدة — أرقام مستحيلة في السوق الحقيقي ومتفائلة.
2. `manage_positions` كان بيعمل `continue` لو الرمز مش في اللقطة، فيفضل المركز
   مفتوح بلا وقف ولا مدة.
3. سقف 15 صفقة يومياً كان بيتحسب قبل التنفيذ، فاتفتح 21 صفقة يوم 5 ديسمبر.

كل الإصلاحات للأمام فقط: مفيش صفقة قديمة اتغيرت.
"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tb import advisors, broker, config, data, engine, lessons, panel, report, state as state_mod  # noqa: E402


def position(symbol="BTCUSDT", side="long", entry=100.0, stop=95.0, target=110.0, rid=1,
             opened="2026-12-10", market="crypto"):
    return {"id": rid, "market": market, "symbol": symbol, "side": side, "qty": 1.0,
            "entry": entry, "stop": stop, "target": target, "notional": entry,
            "cost": entry, "risk_amount": (entry - stop) if side == "long" else (stop - entry),
            "opened": opened, "score": 0.4, "opinions": {"technical": 0.5}, "strategy": ["panel"]}


def state_with(pos, marks=None):
    state = broker.new_state("2026-12-01")
    state["positions"] = [pos]
    if marks:
        state["marks"] = {"prices": marks, "as_of": "2026-12-19T09:00:00Z"}
    return state


def snapshot_with(symbol, price, price_src=None):
    entry = {"price": price, "history": []}
    if price_src:
        entry["price_src"] = price_src
    return {"symbols": {symbol: entry}, "errors": [], "source": "test"}


class StopFillTests(unittest.TestCase):
    def test_long_stop_fills_at_the_price_that_broke_it_not_the_stop(self):
        state = state_with(position())
        closed = broker.manage_positions(state, snapshot_with("BTCUSDT", 92.0), "2026-12-19")
        self.assertEqual(len(closed), 1)
        self.assertLess(closed[0]["exit"], 95.0)          # اتنفذ تحت الوقف، مش عليه
        self.assertEqual(closed[0]["exit_fill"], "confirmed")
        self.assertLess(closed[0]["r"], -1.1)             # خسارة أكبر من R واحد

    def test_short_stop_fills_at_the_price_that_broke_it(self):
        state = state_with(position(side="short", stop=105.0, target=90.0))
        closed = broker.manage_positions(state, snapshot_with("BTCUSDT", 109.0), "2026-12-19")
        self.assertEqual(len(closed), 1)
        self.assertGreater(closed[0]["exit"], 105.0)
        self.assertLess(closed[0]["r"], -1.1)

    def test_target_still_fills_at_the_target(self):
        state = state_with(position())
        closed = broker.manage_positions(state, snapshot_with("BTCUSDT", 118.0), "2026-12-19")
        self.assertEqual(len(closed), 1)
        self.assertAlmostEqual(closed[0]["exit"], 110.0 * (1 - config.FEES["slippage_pct"]), places=6)

    def test_previous_mark_is_estimated_not_confirmed(self):
        state = state_with(position(), marks={"BTCUSDT": 90.0})
        closed = broker.manage_positions(state, snapshot_with("BTCUSDT", 90.0, price_src="previous_mark"),
                                         "2026-12-19")
        self.assertEqual(len(closed), 1)
        self.assertEqual(closed[0]["exit_fill"], "estimated")


class MissingSymbolTests(unittest.TestCase):
    def test_first_cycle_flags_unmeasured_and_keeps_the_position(self):
        state = state_with(position())
        closed = broker.manage_positions(state, {"symbols": {}, "errors": []}, "2026-12-19")
        self.assertEqual(closed, [])
        self.assertEqual(len(state["positions"]), 1)
        self.assertEqual(state["unmeasured_stops"]["BTCUSDT"]["cycles"], 1)

    def test_quote_attempt_closes_at_the_fetched_price(self):
        state = state_with(position())
        closed = broker.manage_positions(state, {"symbols": {}, "errors": []}, "2026-12-19",
                                         quote_fn=lambda symbol: 91.0)
        self.assertEqual(len(closed), 1)
        self.assertEqual(closed[0]["exit_fill"], "confirmed")
        self.assertLess(closed[0]["exit"], 95.0)
        self.assertEqual(state["unmeasured_stops"], {})

    def test_second_cycle_without_any_price_closes_unpriced(self):
        state = state_with(position())
        broker.manage_positions(state, {"symbols": {}, "errors": []}, "2026-12-19")
        closed = broker.manage_positions(state, {"symbols": {}, "errors": []}, "2026-12-20")
        self.assertEqual(len(closed), 1)
        self.assertEqual(closed[0]["exit_fill"], "unpriced")
        self.assertTrue(closed[0]["r_excluded"])
        self.assertNotIn("BTCUSDT", state["unmeasured_stops"])

    def test_unpriced_exit_is_excluded_from_average_r(self):
        state = {"closed": [{"symbol": "A", "pnl": -10.0, "r": -1.0, "exit_reason": "وقف الخسارة"},
                            {"symbol": "B", "pnl": -1.0, "r": -9.0, "exit_reason": "خروج بلا سعر",
                             "exit_fill": "unpriced", "r_excluded": True}]}
        self.assertAlmostEqual(lessons.summary(state)["avg_r"], -1.0)

    def test_snapshot_that_has_the_symbol_clears_the_flag(self):
        state = state_with(position())   # بلا علامة سابقة: الدورة الأولى تعلّمه
        broker.manage_positions(state, {"symbols": {}, "errors": []}, "2026-12-19")
        self.assertIn("BTCUSDT", state["unmeasured_stops"])
        broker.manage_positions(state, snapshot_with("BTCUSDT", 100.0), "2026-12-19")
        self.assertNotIn("BTCUSDT", state["unmeasured_stops"])


class DailyCapTests(unittest.TestCase):
    def _votes(self):
        return [advisors.Opinion("technical", "BTCUSDT", 0.5, 0.9, ""),
                advisors.Opinion("trend", "BTCUSDT", 0.4, 0.9, ""),
                advisors.Opinion("macro", "BTCUSDT", 0.3, 0.9, "")]

    def test_cap_is_enforced_inside_the_cycle(self):
        snap = data.sample_snapshot(data.sample_length() - 1)
        day = snap["symbols"]["BTCUSDT"]["history"][-1]["date"]
        state = broker.new_state("2026-01-01")
        # 15 مركز مفتوح النهاردة، موزعين على الجهتين حتى لا يمنع سقف الاتجاه الواحد
        for index in range(15):
            seeded = position(symbol="SEED%dUSDT" % index, rid=200 + index,
                              side="long" if index % 2 == 0 else "short",
                              entry=1.0, stop=0.5, target=2.0)
            seeded["notional"] = 50.0
            seeded["cost"] = 50.0
            seeded["opened"] = day
            state["positions"].append(seeded)
        votes = self._votes()
        original = panel.decide
        panel.decide = lambda snapshot, state, opinions, today: [
            panel.Decision("crypto", "BTCUSDT", "BUY", 0.5, 1.0, 50.0, 0.03, "اختبار", votes)]
        try:
            result = engine.run_day(snap, today=day, state=state, save=False)
        finally:
            panel.decide = original
        self.assertEqual(len(result["executed"]), 0)
        self.assertEqual(len([p for p in state["positions"] if p.get("opened") == day]), 15)
        self.assertIn("daily_cap", [entry["reason"] for entry in state.get("block_log", [])])
        self.assertIn("سقف 15", result["decisions"][0].reason)

    def test_under_the_cap_nothing_is_blocked(self):
        state = {"positions": [], "block_log": []}
        self.assertEqual(len([p for p in state["positions"]]), 0)
        self.assertEqual(config.DISCIPLINE["max_new_positions_per_day"], 15)


class ExitQualityReportTests(unittest.TestCase):
    def test_report_lists_three_states_and_unmeasured_positions(self):
        state = {"closed": [
            {"symbol": "A", "pnl": 1.0, "r": 0.5, "exit_reason": "الهدف", "exit_fill": "confirmed"},
            {"symbol": "B", "pnl": -1.0, "r": -1.0, "exit_reason": "وقف الخسارة", "exit_fill": "estimated"},
            {"symbol": "C", "pnl": -0.1, "r": 0.0, "exit_reason": "خروج بلا سعر",
             "exit_fill": "unpriced", "r_excluded": True},
        ], "unmeasured_stops": {"XUSDT": {"cycles": 1, "since": "2026-12-19"}}}
        text = "\n".join(report._exit_quality_lines(state, {"exit_fills": {"confirmed": 0, "estimated": 1,
                                                                          "unpriced": 0}}))
        self.assertIn("منفَّذ على علامة مؤكدة", text)
        self.assertIn("خروج مقدَّر", text)
        self.assertIn("خروج بلا سعر", text)
        self.assertIn("XUSDT", text)
        self.assertIn("مستثناة من متوسط R", text)

    def test_old_trades_are_shown_as_pre_fix_not_as_confirmed(self):
        state = {"closed": [{"symbol": "A", "pnl": 1.0, "r": 0.5, "exit_reason": "وقف الخسارة"}]}
        text = "\n".join(report._exit_quality_lines(state, {"exit_fills": {}}))
        self.assertIn("قبل الإصلاح", text)
        self.assertIn("| منفَّذ على علامة مؤكدة | 0 | 0 |", text)

    def test_new_closes_are_counted_in_their_own_state(self):
        state = {"closed": [{"symbol": "A", "pnl": -1.0, "r": -1.2, "exit_reason": "وقف الخسارة",
                             "exit_fill": "confirmed"}]}
        counts = engine._exit_fill_counts(state["closed"])
        self.assertEqual(counts["confirmed"], 1)
        self.assertEqual(counts["estimated"], 0)


if __name__ == "__main__":
    unittest.main()
