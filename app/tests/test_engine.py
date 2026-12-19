"""اختبارات آلية للمحرك والوسيط الورقي."""

import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tb import advisors, broker, config, data, engine, learning, panel, report  # noqa: E402


def series(start, step, days=60):
    out = []
    price = start
    for index in range(days):
        price = price * (1 + step)
        out.append({"date": "2026-01-%02d" % ((index % 28) + 1), "close": price})
    return out


def snapshot_for(prices):
    """prices: {symbol: [closes]}"""
    snapshot = {"as_of": "test", "source": "test", "symbols": {}, "errors": []}
    for symbol, closes in prices.items():
        history = [{"date": "2026-01-%02d" % ((i % 28) + 1), "close": value}
                   for i, value in enumerate(closes)]
        snapshot["symbols"][symbol] = {
            "history": history,
            "price": closes[-1],
            "prev_close": closes[-2],
            "source": "test",
        }
    return snapshot


class TestRiskAndSizing(unittest.TestCase):
    def test_position_never_exceeds_limits(self):
        state = broker.new_state("2026-01-01")
        market = "crypto"
        equity = state["markets"][market]["equity"]
        cash = state["markets"][market]["cash"]
        snap = snapshot_for({"BTCUSDT": [100 + i for i in range(40)]})
        verdict = advisors.risk_verdict(snap, state, market, "BTCUSDT", equity, cash)
        self.assertTrue(verdict.approved)
        notional = equity * verdict.max_notional_pct
        self.assertLessEqual(notional, equity * config.RISK["max_position_pct"] + 1e-9)
        self.assertLessEqual(notional, cash + 1e-9)

    def test_exposure_cap_blocks(self):
        state = broker.new_state("2026-01-01")
        equity = state["markets"]["crypto"]["equity"]
        state["positions"] = [{
            "market": "crypto", "symbol": "ETHUSDT", "notional": equity * config.RISK["max_exposure_pct"],
            "qty": 1.0, "entry": 100.0, "stop": 90.0, "target": 120.0,
            "opened": "2026-01-01", "cost": equity * config.RISK["max_exposure_pct"], "risk_amount": 1.0,
            "score": 0.5, "reason": "", "opinions": {}, "id": 1,
        }]
        snap = snapshot_for({"BTCUSDT": [100 + i for i in range(40)]})
        verdict = advisors.risk_verdict(snap, state, "crypto", "BTCUSDT", equity, state["markets"]["crypto"]["cash"])
        self.assertFalse(verdict.approved)


class TestBroker(unittest.TestCase):
    def _state_with_position(self, entry=100.0, stop=95.0, target=110.0):
        state = broker.new_state("2026-01-01")
        state["markets"]["crypto"]["cash"] -= 1000
        state["positions"] = [{
            "id": 1, "market": "crypto", "symbol": "BTCUSDT", "qty": 10.0,
            "entry": entry, "stop": stop, "target": target, "opened": "2026-01-01",
            "cost": 1001.0, "notional": 1000.0, "risk_amount": 50.0,
            "score": 0.5, "reason": "اختبار", "opinions": {"technical": 0.6},
        }]
        return state

    def test_stop_loss_closes_with_loss(self):
        state = self._state_with_position()
        snap = snapshot_for({"BTCUSDT": [94.0, 95.0, 94.0]})
        closed = broker.manage_positions(state, snap, "2026-01-05")
        self.assertEqual(len(closed), 1)
        self.assertLess(closed[0]["pnl"], 0)
        self.assertEqual(closed[0]["exit_reason"], "وقف الخسارة")
        self.assertEqual(state["positions"], [])

    def test_target_closes_with_profit(self):
        state = self._state_with_position()
        snap = snapshot_for({"BTCUSDT": [111.0, 112.0, 111.0]})
        closed = broker.manage_positions(state, snap, "2026-01-05")
        self.assertEqual(len(closed), 1)
        self.assertGreater(closed[0]["pnl"], 0)
        self.assertEqual(closed[0]["exit_reason"], "الهدف")

    def test_holding_period_exit(self):
        state = self._state_with_position()
        snap = snapshot_for({"BTCUSDT": [100.0, 101.0, 100.5]})
        closed = broker.manage_positions(state, snap, "2026-01-20")
        self.assertEqual(len(closed), 1)
        self.assertEqual(closed[0]["exit_reason"], "انتهاء مدة الاحتفاظ")


class TestDisciplineAndReviewer(unittest.TestCase):
    def test_two_losses_block_symbol(self):
        state = broker.new_state("2026-01-01")
        state["counters"]["losses"]["BTCUSDT"] = {"count": 2, "last": "2026-01-10"}
        verdict = advisors.discipline_verdict(state, "BTCUSDT", "2026-01-11")
        self.assertFalse(verdict.allowed)

    def test_cool_off_expires(self):
        state = broker.new_state("2026-01-01")
        state["counters"]["losses"]["BTCUSDT"] = {"count": 2, "last": "2026-01-01"}
        verdict = advisors.discipline_verdict(state, "BTCUSDT", "2026-01-10")
        self.assertTrue(verdict.allowed)

    def test_reviewer_reduces_on_disagreement(self):
        votes = [
            advisors.Opinion("technical", "X", 0.8, 0.8, ""),
            advisors.Opinion("global", "X", -0.8, 0.8, ""),
            advisors.Opinion("egx", "X", 0.6, 0.8, ""),
            advisors.Opinion("macro", "X", -0.6, 0.8, ""),
        ]
        adjusted, agreement, note = advisors.reviewer_adjust(0.2, votes)
        self.assertLess(agreement, 0.6)
        self.assertLess(abs(adjusted), 0.3)


class TestLearning(unittest.TestCase):
    def test_weights_move_with_results(self):
        state = broker.new_state("2026-01-01")
        trade = {"opinions": {"technical": 0.7, "macro": -0.5}, "r": 2.0, "pnl": 100.0}
        learning.update_from_trade(state, trade)
        self.assertGreater(state["weights"]["technical"], 1.0)
        self.assertLess(state["weights"]["macro"], 1.0)

        losing = {"opinions": {"technical": 0.7}, "r": -1.5, "pnl": -50.0}
        before = state["weights"]["technical"]
        learning.update_from_trade(state, losing)
        self.assertLess(state["weights"]["technical"], before)

    def test_weights_stay_in_bounds(self):
        state = broker.new_state("2026-01-01")
        for _ in range(200):
            learning.update_from_trade(state, {"opinions": {"technical": 0.9}, "r": 3.0, "pnl": 10.0})
        self.assertLessEqual(state["weights"]["technical"], config.LEARNING["max_weight"] + 1e-9)
        for _ in range(400):
            learning.update_from_trade(state, {"opinions": {"technical": 0.9}, "r": -3.0, "pnl": -10.0})
        self.assertGreaterEqual(state["weights"]["technical"], config.LEARNING["min_weight"] - 1e-9)


class TestEngine(unittest.TestCase):
    def test_demo_days_produce_report_and_state(self):
        state = broker.new_state("2026-01-01")
        total = data.sample_length()
        self.assertGreater(total, 30)
        result = None
        for index in range(total - 4, total):
            snap = data.sample_snapshot(index)
            day = snap["symbols"]["BTCUSDT"]["history"][-1]["date"]
            result = engine.run_day(snap, today=day, state=state, save=False)

        self.assertIsNotNone(result)
        self.assertIn("mixed_total_do_not_display", result)
        text = report.build_markdown(result)
        self.assertIn("قرارات المجلس", text)
        self.assertIn("محاكاة ورقية", text)
        self.assertEqual(len(state["days"]), 4)

    def test_decisions_never_execute_without_risk_approval(self):
        state = broker.new_state("2026-01-01")
        snap = data.sample_snapshot(data.sample_length() - 1)
        opinions = advisors.collect_opinions(snap, state)
        decisions = panel.decide(snap, state, opinions, "2026-01-01")
        for decision in decisions:
            if decision.action == "BUY":
                self.assertGreater(decision.notional, 0)
                self.assertGreater(decision.stop_pct, 0)


class TestShortSide(unittest.TestCase):
    def _state_with_short(self):
        state = broker.new_state("2026-01-01")
        state["markets"]["crypto"]["cash"] -= 1.0
        state["positions"] = [{
            "id": 1, "market": "crypto", "side": "short", "symbol": "BTCUSDT",
            "qty": 10.0, "entry": 100.0, "stop": 105.0, "target": 90.0,
            "opened": "2026-01-01", "cost": 1.0, "notional": 1000.0,
            "risk_amount": 50.0, "score": -0.6, "reason": "اختبار",
            "opinions": {"technical": -0.7},
        }]
        return state

    def test_short_target_profit(self):
        state = self._state_with_short()
        snap = snapshot_for({"BTCUSDT": [91.0, 90.0, 89.5]})
        closed = broker.manage_positions(state, snap, "2026-01-04")
        self.assertEqual(len(closed), 1)
        self.assertEqual(closed[0]["side"], "short")
        self.assertGreater(closed[0]["pnl"], 0)
        self.assertEqual(closed[0]["exit_reason"], "الهدف")

    def test_short_stop_loss(self):
        state = self._state_with_short()
        snap = snapshot_for({"BTCUSDT": [104.0, 105.5, 106.0]})
        closed = broker.manage_positions(state, snap, "2026-01-04")
        self.assertEqual(len(closed), 1)
        self.assertLess(closed[0]["pnl"], 0)
        self.assertEqual(closed[0]["exit_reason"], "وقف الخسارة")

    def test_learning_rewards_bearish_advisor_on_short(self):
        state = broker.new_state("2026-01-01")
        trade = {"opinions": {"technical": -0.8, "macro": 0.5}, "r": 1.8, "pnl": 90.0, "side": "short"}
        learning.update_from_trade(state, trade)
        self.assertGreater(state["weights"]["technical"], 1.0)
        self.assertLess(state["weights"]["macro"], 1.0)


class TestIdempotenceAndFreshness(unittest.TestCase):
    def _snapshot(self):
        snapshot = data.sample_snapshot(data.sample_length() - 1)
        day = snapshot["symbols"]["BTCUSDT"]["history"][-1]["date"]
        return snapshot, day

    def test_same_day_twice_is_skipped(self):
        snapshot, day = self._snapshot()
        state = broker.new_state(day)
        engine.run_day(snapshot, today=day, state=state, mode="demo", save=False)
        positions = len(state["positions"])
        second = engine.run_day(snapshot, today=day, state=state, mode="demo", save=False)
        self.assertTrue(second["skipped"])
        self.assertEqual(len(state["positions"]), positions)
        self.assertEqual(len(state["days"]), 1)

    def test_force_reruns_the_day_without_duplicating_positions(self):
        snapshot, day = self._snapshot()
        state = broker.new_state(day)
        engine.run_day(snapshot, today=day, state=state, mode="demo", save=False)
        positions = len(state["positions"])
        cash = dict((market, state["markets"][market]["cash"]) for market in state["markets"])
        again = engine.run_day(snapshot, today=day, state=state, mode="demo", force=True, save=False)
        self.assertFalse(again["skipped"])
        self.assertEqual(len(state["days"]), 1)
        self.assertEqual(len(state["positions"]), positions)
        for market, value in cash.items():
            self.assertAlmostEqual(state["markets"][market]["cash"], value, places=9)

    def test_stale_symbols_are_dropped(self):
        snapshot = {
            "as_of": "test",
            "source": "test",
            "symbols": {"BTCUSDT": {"history": [{"date": "2020-01-01", "close": 100.0},
                                                  {"date": "2020-01-02", "close": 101.0}],
                                    "price": 101.0, "prev_close": 100.0}},
            "errors": [],
        }
        state = broker.new_state("2026-12-01")
        result = engine.run_day(snapshot, today="2026-12-01", state=state, mode="demo", save=False)
        self.assertIn("BTCUSDT", [item["symbol"] for item in snapshot["errors"]])
        self.assertEqual([d for d in result["decisions"] if d.action in ("BUY", "SELL")], [])
        self.assertEqual(result["executed"], [])


class TestPaperArithmetic(unittest.TestCase):
    def _snap(self, price):
        return snapshot_for({"BTCUSDT": [price, price, price]})

    def test_long_roundtrip_matches_pnl(self):
        state = broker.new_state("2026-01-01")
        decision = panel.Decision("crypto", "BTCUSDT", "BUY", 0.5, 1.0, 400.0, 0.03, "اختبار")
        position = broker.open_position(state, decision, 100.0, "2026-01-01", [])
        self.assertIsNotNone(position)
        self.assertGreaterEqual(state["markets"]["crypto"]["cash"], 0)
        cash_before = state["markets"]["crypto"]["cash"]
        cost = position["cost"]
        trade = broker.close_position(state, position, 110.0, "2026-01-02", "اختبار")
        self.assertAlmostEqual(state["markets"]["crypto"]["cash"],
                               cash_before + trade["pnl"] + cost, places=9)
        after = broker.market_equity(state, "crypto", self._snap(110.0))
        self.assertAlmostEqual(after, state["markets"]["crypto"]["cash"], places=9)
        self.assertGreater(trade["pnl"], 0)

    def test_short_roundtrip_matches_pnl(self):
        state = broker.new_state("2026-01-01")
        decision = panel.Decision("crypto", "BTCUSDT", "SELL", -0.5, 1.0, 400.0, 0.03, "اختبار")
        position = broker.open_position(state, decision, 100.0, "2026-01-01", [])
        self.assertEqual(position["side"], "short")
        cash_before = state["markets"]["crypto"]["cash"]
        trade = broker.close_position(state, position, 90.0, "2026-01-02", "اختبار")
        self.assertAlmostEqual(state["markets"]["crypto"]["cash"], cash_before + trade["pnl"], places=9)
        after = broker.market_equity(state, "crypto", self._snap(90.0))
        self.assertAlmostEqual(after, state["markets"]["crypto"]["cash"], places=9)
        self.assertGreater(trade["pnl"], 0)

    def test_opening_never_overspends_cash(self):
        state = broker.new_state("2026-01-01")
        cash = state["markets"]["crypto"]["cash"]
        decision = panel.Decision("crypto", "BTCUSDT", "BUY", 0.9, 1.0, cash * 2, 0.03, "اختبار")
        position = broker.open_position(state, decision, 100.0, "2026-01-01", [])
        self.assertLessEqual(position["notional"], cash)
        self.assertGreaterEqual(state["markets"]["crypto"]["cash"], 0)


if __name__ == "__main__":
    unittest.main()


class TestSkippedSummaryKeepsResult(unittest.TestCase):
    def test_skip_rebuilds_summary_from_saved_day(self):
        import importlib
        run = importlib.import_module("run")
        snapshot = data.sample_snapshot(data.sample_length() - 1)
        day = snapshot["symbols"]["BTCUSDT"]["history"][-1]["date"]
        state = broker.new_state(day)
        engine.run_day(snapshot, today=day, state=state, mode="demo", save=False)
        second = engine.run_day(snapshot, today=day, state=state, mode="demo", save=False)
        self.assertTrue(second["skipped"])
        run._print_summary(second)
        summary = dict(run._LAST_SUMMARY)
        self.assertFalse(summary["skipped"])
        self.assertTrue(summary["from_existing"])
        self.assertEqual(summary["date"], day)
        self.assertTrue(summary["equity"])
        self.assertEqual(summary["actions"], len([d for d in state["days"][0]["decisions"] if d["action"] in ("BUY", "SELL")]))


class TestLearningView(unittest.TestCase):
    def test_history_snapshot_and_windows(self):
        from tb import learning_view
        state = {"daily_scores": {"technical": {"n": 10, "hits": 6}}, "weights": {"technical": 1.1},
                 "closed": [], "lessons": []}
        learning_view.snapshot(state, "2026-12-01")
        learning_view.snapshot(state, "2026-12-01")
        self.assertEqual(len(state["learning_history"]), 1)
        state["daily_scores"]["technical"] = {"n": 20, "hits": 13}
        state["weights"]["technical"] = 1.25
        learning_view.snapshot(state, "2026-12-09")
        view = learning_view.build(state, "2026-12-09")
        row = next(r for r in view["rows"] if r["advisor"] == "technical")
        self.assertTrue(view["has_7d"])
        self.assertFalse(view["has_30d"])
        self.assertEqual(row["w7"], {"n": 10, "hits": 7, "rate": 0.7})
        self.assertIsNone(row["w30"])
        self.assertEqual(row["weight_7d_ago"], 1.1)
        self.assertEqual(view["weight_moves"][0]["now"], 1.25)

    def test_no_history_says_so_and_report_has_section(self):
        from tb import learning_view
        snapshot = data.sample_snapshot(data.sample_length() - 1)
        day = snapshot["symbols"]["BTCUSDT"]["history"][-1]["date"]
        state = broker.new_state(day)
        result = engine.run_day(snapshot, today=day, state=state, mode="demo", save=False)
        view = learning_view.build(state, day)
        self.assertFalse(view["has_7d"])
        text = report.build_markdown(result)
        self.assertIn("ماذا تعلّم المستشارون", text)
        self.assertIn("لا سجل كافٍ", text)
        self.assertNotIn("تدريب نموذج ناجح", text)

    def test_crypto_first_in_report(self):
        snapshot = data.sample_snapshot(data.sample_length() - 1)
        day = snapshot["symbols"]["BTCUSDT"]["history"][-1]["date"]
        state = broker.new_state(day)
        result = engine.run_day(snapshot, today=day, state=state, mode="demo", save=False)
        text = report.build_markdown(result)
        table = text[text.index("## قرارات المجلس"):]
        first_row = [l for l in table.splitlines() if l.startswith("| ") and "---" not in l][1]
        self.assertTrue(any(s in first_row for s in ("BTCUSDT", "ETHUSDT", "SOLUSDT")))
        portfolio = text[text.index("## المحفظة"):]
        self.assertIn("العملات الرقمية", [l for l in portfolio.splitlines() if l.startswith("| ")][2])


class TestPrecheckSkipsBeforeFetch(unittest.TestCase):
    """13 ديسمبر 2026: الخانة المكررة تخرج قبل جلب البيانات وقبل أي كتابة."""

    def test_duplicate_slot_exits_before_snapshot(self):
        import importlib
        from tb import state as state_mod
        run = importlib.import_module("run")
        state = {
            "days": [{"date": "2026-12-13", "slot": "17:07"}],
            "midday_days": [{"date": "2026-12-13", "slot": "11:11"}],
            "intraday_days": [{"date": "2026-12-13", "slot": "19:00"}],
        }
        original = state_mod.load
        state_mod.load = lambda mode="live", path=None: state
        try:
            dup = run._duplicate_cycle("live", "2026-12-13", "intraday", "19:00")
            self.assertTrue(dup["skipped"])
            self.assertIn("19:00", dup["reason"])
            self.assertIsNone(run._duplicate_cycle("live", "2026-12-13", "intraday", "20:30"))
            self.assertIsNotNone(run._duplicate_cycle("live", "2026-12-13", "full", None))
            self.assertIsNotNone(run._duplicate_cycle("live", "2026-12-13", "midday", None))
            self.assertIsNone(run._duplicate_cycle("live", "2026-12-13", "intraday", "19:00", force=True))
            self.assertIsNone(run._duplicate_cycle("live", "2026-12-14", "intraday", "19:00"))
        finally:
            state_mod.load = original
