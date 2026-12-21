"""اختبارات مزايا 0.7.0: لوحة النتائج، التمركز، فروق المنصات، العناوين، الاستراتيجيات، المحادثة، دورة المنتصف."""

import json
import os
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import mock

from tb import arbitrage, broker, chat, config, data, engine, panel, positioning, report, scoreboard, strategies, wallets
from tb import state as state_mod


class TempDirs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._old_state = config.STATE_DIR
        self._old_reports = config.REPORT_DIR
        self.state = Path(self.tmp.name) / "state"
        self.reports = Path(self.tmp.name) / "reports"
        config.STATE_DIR = self.state
        config.REPORT_DIR = self.reports
        self.addCleanup(self._restore)

    def _restore(self):
        config.STATE_DIR = self._old_state
        config.REPORT_DIR = self._old_reports
        os.environ.pop("TB_STATE_DIR", None)
        os.environ.pop("TB_REPORT_DIR", None)


def make_state(today="2026-12-02"):
    return broker.new_state(today)


class TestScoreboard(TempDirs):
    def test_first_day_marks_start(self):
        state = make_state()
        view = scoreboard.build(state, "2026-12-02", 50.0)
        self.assertEqual(view["start_date"], "2026-12-02")
        self.assertEqual(view["elapsed_days"], 0)
        self.assertAlmostEqual(view["start"], 100000 + 10000 * 50.0)
        self.assertFalse(view["drawdown_breach"])
        self.assertTrue(view["dream_lines"])

    def test_target_and_drawdown(self):
        state = make_state("2026-11-01")
        board = state.setdefault("scoreboard", {})
        board["start_date"] = "2026-11-01"
        state["equity_history"] = [
            {"date": "2026-11-01", "by_currency": {"EGP": 100000.0, "USD": 10000.0}},
            {"date": "2026-11-15", "by_currency": {"EGP": 108000.0, "USD": 10800.0}},
            {"date": "2026-12-01", "by_currency": {"EGP": 90000.0, "USD": 9000.0}},
        ]
        view = scoreboard.build(state, "2026-12-01", 50.0)
        self.assertEqual(view["elapsed_days"], 30)
        self.assertIsNotNone(view["target_now"])
        self.assertFalse(view["on_track"])          # هبط دون المسار
        self.assertTrue(view["drawdown"] < 0)
        self.assertTrue(view["drawdown_breach"])    # هبوط يتجاوز 10% من القمة

    def test_no_rate_shows_honest_note(self):
        state = make_state()
        view = scoreboard.build(state, "2026-12-02", None)
        self.assertFalse(view["has_rate"])
        self.assertIsNone(view["current"])

    def test_now_comes_from_markets_not_the_daily_row(self):
        """20 ديسمبر 2026: "الآن" من markets مع وقت العلامة، والسجل للخط اليومي."""
        state = make_state("2026-12-01")
        state["scoreboard"] = {"start_date": "2026-12-01"}
        state["markets"]["egx"]["equity"] = 100049.15
        state["markets"]["crypto"]["equity"] = 3928.20
        state["markets"]["global"]["equity"] = 5986.93
        state["marks"] = {"as_of": "2026-12-20T12:17:16+00:00"}
        state["equity_history"] = [
            {"date": "2026-12-19", "by_currency": {"EGP": 99872.79, "USD": 9918.26}},
        ]
        view = scoreboard.build(state, "2026-12-20", 50.0, live=scoreboard.live_totals(state))
        self.assertEqual(view["current_source"], "markets")
        self.assertAlmostEqual(view["current"], 100049.15 + (3928.20 + 5986.93) * 50.0)
        self.assertEqual(view["as_of"], "2026-12-20T12:17:16+00:00")
        self.assertEqual(view["last_row"]["date"], "2026-12-19")
        # من غير live السلوك القديم كما هو: آخر سطر في السجل
        old = scoreboard.build(state, "2026-12-20", 50.0)
        self.assertEqual(old["current_source"], "equity_history")
        self.assertAlmostEqual(old["current"], 99872.79 + 9918.26 * 50.0)

    def test_the_report_line_names_the_mark_time_and_the_daily_point(self):
        state = make_state("2026-12-01")
        state["scoreboard"] = {"start_date": "2026-12-01", "usd_egp": 50.0}
        state["markets"]["egx"]["equity"] = 100049.15
        state["marks"] = {"as_of": "2026-12-20T12:17:16+00:00"}
        state["equity_history"] = [
            {"date": "2026-12-19", "by_currency": {"EGP": 99872.79, "USD": 9918.26}},
        ]
        text = "\n".join(report._scoreboard_lines(state, "2026-12-20"))
        self.assertIn("2026-12-20 12:17", text)
        self.assertIn("2026-12-19", text)
        self.assertIn("600,049.15", text)   # 100,049.15 + (10,000 + 10,000) × 50

    def test_without_a_rate_it_still_shows_now_from_markets(self):
        """20 ديسمبر 2026: الحالة الحقيقية في الإنتاج، مفيش سعر صرف مرجعي،
        واللوحة كانت تعرض رأس المال بس. دلوقتي تعرض رصيد الكتب الحقيقي."""
        state = make_state("2026-12-01")
        state["scoreboard"] = {"start_date": "2026-12-01"}
        state["markets"]["egx"]["equity"] = 100049.15
        state["marks"] = {"as_of": "2026-12-20T12:17:16+00:00"}
        text = "\n".join(report._scoreboard_lines(state, "2026-12-20"))
        self.assertIn("سعر صرف الدولار المرجعي غير متاح", text)
        self.assertIn("100,049.15 جنيه", text)
        self.assertIn("2026-12-20 12:17", text)


class TestPositioning(TempDirs):
    def test_cache_roundtrip_and_summary(self):
        doc = {"fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "symbols": {"BTCUSDT": {"funding_rate": 0.0001, "open_interest": 123.0, "long_short_ratio": 1.2}},
               "fear_greed": {"value": 55, "label_en": "Greed"}, "errors": []}
        positioning.save_cache(doc)
        got = positioning.get()
        self.assertTrue(got.get("from_cache"))
        lines = positioning.summary_lines(got)
        self.assertTrue(any("تمويل" in line for line in lines))
        self.assertTrue(any("الخوف والطمع" in line for line in lines))

    def test_failure_returns_note_not_exception(self):
        def boom():
            raise data.DataError("لا شبكة")
        got = positioning.get(force=True, fetch=boom)
        self.assertEqual(got.get("available"), False)
        self.assertIn("غير متاحة", positioning.summary_lines(got)[0])


class TestArbitrage(TempDirs):
    def fake(self, exchange, coin):
        table = {"binance": 100.0, "coinbase": 100.4, "bybit": 99.9, "okx": 100.1}
        return table[exchange]

    def test_scan_logs_and_fees(self):
        now = datetime.now(timezone.utc).replace(microsecond=0)
        result = arbitrage.scan(now=now, fetch=self.fake)
        self.assertTrue(result["rows"])
        row = result["rows"][0]
        self.assertEqual(row["buy_at"], "bybit")
        self.assertEqual(row["sell_at"], "coinbase")
        self.assertAlmostEqual(row["net_pct"], row["gross_pct"] - 0.25, places=3)
        summary = arbitrage.recent_summary()
        self.assertGreater(summary["scans"], 0)
        self.assertIn("تاكر", summary["fees_note"])

    def test_outlier_price_is_dropped_not_shown_as_gap(self):
        def bad(exchange, coin):
            return {"binance": 73.0, "coinbase": 73.1, "bybit": 60000.0, "okx": 73.05}[exchange]
        result = arbitrage.scan(fetch=bad)
        for row in result["rows"]:
            self.assertLess(row["gross_pct"], 1.0)
            self.assertNotEqual(row["sell_at"], "bybit")
        self.assertTrue(any("شاذ" in e for e in result["errors"]))

    def test_two_exchange_absurd_gap_skipped(self):
        def two(exchange, coin):
            if exchange in ("binance", "coinbase"):
                return {"binance": 73.0, "coinbase": 6000.0}[exchange]
            raise data.DataError("x")
        result = arbitrage.scan(fetch=two)
        self.assertEqual(result["rows"], [])

    def test_summary_empty(self):
        summary = arbitrage.recent_summary()
        self.assertEqual(summary["scans"], 0)


class TestWallets(TempDirs):
    def test_tick_and_change(self):
        os.environ["TB_WALLET_ADDRESSES"] = "bc1qexampleaddress00000000000000000000"
        self.addCleanup(lambda: os.environ.pop("TB_WALLET_ADDRESSES", None))
        balances = iter([(100000, 1), (150000, 2)])
        result1 = wallets.tick(fetch=lambda addr: next(balances))
        self.assertTrue(result1["configured"])
        self.assertIsNone(result1["results"][0]["change_sats"])
        result2 = wallets.tick(fetch=lambda addr: (150000, 2))
        self.assertEqual(result2["results"][0]["change_sats"], 50000)
        self.assertEqual(wallets.fmt_btc(150000), "0.00150000")

    def test_unconfigured(self):
        os.environ.pop("TB_WALLET_ADDRESSES", None)
        self.assertFalse(wallets.tick()["configured"])


class TestStrategies(TempDirs):
    def snapshot(self, closes_map):
        symbols = {}
        for symbol, values in closes_map.items():
            history = [{"date": "2026-11-%02d" % min(i + 1, 28), "close": v} for i, v in enumerate(values)]
            symbols[symbol] = {"history": history, "price": values[-1], "prev_close": values[-2]}
        return {"as_of": "t", "source": "sample", "symbols": symbols, "errors": []}

    def test_breakout_fires(self):
        values = [100.0] * 59 + [120.0]
        snap = self.snapshot({"BTCUSDT": values})
        ops = strategies._breakout(snap, {})
        self.assertTrue(ops[0].active)
        self.assertGreater(ops[0].stance, 0)

    def test_rotation_picks_leader(self):
        up = [100.0 + i for i in range(60)]
        flat = [50.0] * 60
        snap = self.snapshot({"BTCUSDT": up, "ETHUSDT": flat})
        ops = strategies._rotation(snap, {})
        leader = [o for o in ops if o.active]
        self.assertEqual(leader[0].symbol, "BTCUSDT")

    def test_funding_uses_positioning(self):
        values = [100.0] * 60
        snap = self.snapshot({"BTCUSDT": values})
        # 10 ديسمبر 2026: الحارس يحتاج وقت بيانات؛ بلا وقت تُعتبر غير صالحة ولا تُستخدم.
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        snap["positioning"] = {"fetched_at": stamp,
                               "symbols": {"BTCUSDT": {"funding_rate": -0.001,
                                                        "as_of": {"funding_rate": stamp}}}}
        ops = strategies._funding(snap, {})
        self.assertTrue(ops[0].active)
        self.assertGreater(ops[0].stance, 0)

    def test_grid_buy_and_sell(self):
        state = make_state()
        t0 = datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc)
        strategies.grid_update(state, {"BTCUSDT": 100.0}, t0)
        events = strategies.grid_update(state, {"BTCUSDT": 98.9}, t0)
        self.assertTrue(any("شراء" in e for e in events))
        events = strategies.grid_update(state, {"BTCUSDT": 100.1}, t0)
        self.assertTrue(any("بيع" in e for e in events))
        self.assertGreater(state["grid"]["realized_usd"], 0)

    def test_dca_baseline(self):
        snap = self.snapshot({"BTCUSDT": [100.0 + i for i in range(60)]})
        base = strategies.dca_baseline(snap)
        self.assertEqual(base["invested"], 300.0)
        self.assertGreater(base["value_now"], 0)


class TestChat(TempDirs):
    def test_refuses_trade(self):
        state = make_state()
        result = chat.answer("اشتري لي بيتكوين", state=state)
        self.assertTrue(result["ok"])
        self.assertIn("لا أستطيع تنفيذ", result["answer"])
        self.assertIn("ليست نصيحة استثمارية", result["answer"])
        self.assertFalse(result["used_model"])

    def test_concept_from_notes(self):
        result = chat.answer("ما معنى القيمة المتوقعة في التداول؟", state=make_state())
        self.assertTrue(result["ok"])
        self.assertIn("القيمة المتوقعة", result["answer"])

    def test_state_question(self):
        result = chat.answer("كم نتيجة المحفظة الورقية الآن؟", state=make_state())
        self.assertIn("المحفظة الورقية", result["answer"])

    def test_daily_cap(self):
        os.environ["TB_CHAT_CAP"] = "2"
        self.addCleanup(lambda: os.environ.pop("TB_CHAT_CAP", None))
        state = make_state()
        chat.answer("سؤال أول عن المحفظة؟", state=state)
        chat.answer("سؤال ثان عن المحفظة؟", state=state)
        result = chat.answer("سؤال ثالث عن المحفظة؟", state=state)
        self.assertFalse(result["ok"])
        self.assertIn("الحد اليومي", result["error"])

    def test_model_path_with_stub(self):
        class Stub:
            available = True

            def complete_json(self, system, user):
                return {"answer": "وقف الخسارة هو سعر خروج مسبق يحدد أكبر خسارة تقبلها."}
        result = chat.answer("ما هو وقف الخسارة؟", state=make_state(), client=Stub())
        self.assertTrue(result["used_model"])
        self.assertIn("وقف الخسارة", result["answer"])


class TestMiddayCycle(TempDirs):
    def snapshot(self, day):
        history = [{"date": day, "close": 100.0 + i} for i in range(60)]
        return {"as_of": "t", "source": "sample", "errors": [],
                "symbols": {"BTCUSDT": {"history": history, "price": history[-1]["close"],
                                        "prev_close": history[-2]["close"]}}}

    def test_midday_and_full_coexist(self):
        today = "2026-12-02"
        state = make_state(today)
        snap = self.snapshot(today)
        mid = engine.run_day(snap, today=today, state=state, mode="live", save=False, cycle="midday")
        self.assertFalse(mid["skipped"])
        self.assertEqual(len(state.get("midday_days", [])), 1)
        self.assertEqual(len(state.get("days", [])), 0)
        full = engine.run_day(snap, today=today, state=state, mode="live", save=False, cycle="full")
        self.assertFalse(full["skipped"])
        self.assertEqual(len(state.get("days", [])), 1)
        again = engine.run_day(snap, today=today, state=state, mode="live", save=False, cycle="midday")
        self.assertTrue(again["skipped"])
        # سجل حقوق الملكية: نقطة واحدة لليوم (الدورة الكاملة فقط)
        self.assertEqual(len([r for r in state.get("equity_history", []) if r["date"] == today]), 1)

    def test_the_daily_row_is_replaced_when_the_daily_runs_twice(self):
        """20 ديسمبر 2026: إطلاق كامل مبكر (07:00) ثم المسائية (17:07) — سطر واحد لليوم.

        سطر 18 ديسمبر في الإنتاج أُطلق 07:00 قبل الافتتاح وسجّل قيمة 17 ديسمبر،
        ودورة 17:07 اتخطّت بعده، فسطر الحقوق اليومي ما تقدّمش. الاختبار ده يثبّت
        إن المسائية بتشتغل وإن سطر اليوم بيتستبدل بدل ما يتكرر.
        """
        today = "2026-12-02"
        state = make_state(today)
        snap = self.snapshot(today)
        early = engine.run_day(snap, today=today, state=state, mode="live", save=False,
                               cycle="full", slot="07:00")
        self.assertFalse(early["skipped"])
        reference = state["pre_day"][today]
        evening = engine.run_day(snap, today=today, state=state, mode="live", save=False,
                                 cycle="full", slot="17:07")
        self.assertFalse(evening["skipped"])
        self.assertEqual(len([r for r in state["equity_history"] if r["date"] == today]), 1)
        self.assertEqual(len([d for d in state["days"] if d["date"] == today]), 1)
        # مرجع «ما قبل اليوم» يفضل بداية اليوم مش حالة 07:00
        self.assertIs(state["pre_day"][today], reference)

    def test_midday_does_not_touch_pre_day(self):
        today = "2026-12-02"
        state = make_state(today)
        snap = self.snapshot(today)
        engine.run_day(snap, today=today, state=state, mode="live", save=False, cycle="full")
        pre_ids = list((state.get("pre_day") or {}).keys())
        engine.run_day(snap, today=today, state=state, mode="live", save=False, cycle="midday", force=True)
        self.assertEqual(list((state.get("pre_day") or {}).keys()), pre_ids)


class TestStrategyTags(TempDirs):
    def test_decision_carries_tag_and_close_keeps_it(self):
        from tb import advisors
        votes = [advisors.Opinion("egx", "COMI.CA", 0.8, 0.8, "x"),
                 advisors.Opinion("strat_breakout", "COMI.CA", 0.6, 0.45, "y")]
        tags = strategies.tags_for(votes, "BUY")
        self.assertEqual(tags, ["strat_breakout"])
        today = "2026-12-02"
        state = make_state(today)
        history = [{"date": today, "close": 100.0 + i} for i in range(60)]
        snap = {"as_of": "t", "source": "sample", "errors": [],
                "symbols": {"COMI.CA": {"history": history, "price": 160.0, "prev_close": 159.0}}}
        opinions = {"egx": votes[:1] + [advisors.Opinion("egx", "COMI.CA", 0.8, 0.8, "x2")],
                    "technical": [advisors.Opinion("technical", "COMI.CA", 0.7, 0.7, "t")],
                    "strat_breakout": [votes[1]]}
        decisions = panel.decide(snap, state, opinions, today)
        buy = [d for d in decisions if d.action == "BUY"]
        self.assertTrue(buy)
        self.assertIn("strat_breakout", buy[0].strategy)
        position = broker.open_position(state, buy[0], 160.0, today, buy[0].votes)
        record = broker.close_position(state, position, 170.0, today, "الهدف")
        self.assertEqual(record["strategy"], ["strat_breakout"])
        review = strategies.review(state)
        self.assertIn("اختراق قمم", review["by_strategy"])


if __name__ == "__main__":
    unittest.main()


class TestDailyCap(unittest.TestCase):
    def test_daily_cap_is_15(self):
        from tb import advisors, config
        self.assertEqual(config.DISCIPLINE["max_new_positions_per_day"], 15)
        state = {"positions": [{"opened": "2026-12-03"} for _ in range(14)], "counters": {}, "start_capital": {}, "markets": {}}
        self.assertTrue(advisors.discipline_verdict(state, "BTCUSDT", "2026-12-03", "crypto").allowed)
        state["positions"].append({"opened": "2026-12-03"})
        self.assertFalse(advisors.discipline_verdict(state, "BTCUSDT", "2026-12-03", "crypto").allowed)


class TestV072Limits(unittest.TestCase):
    def test_new_limits(self):
        from tb import config, data
        self.assertEqual(config.RISK["max_exposure_pct"], 0.85)  # 19 ديسمبر 2026: رقم واحد مع الحارس
        self.assertEqual(config.RISK["max_position_pct"], 0.12)
        self.assertEqual(config.DECISION["min_net_score"], 0.20)
        self.assertEqual(config.DECISION["min_agreement"], 0.51)  # 7 Dec: a 50/50 split is not a signal
        self.assertEqual(config.DISCIPLINE["max_consecutive_losses"], 2)
        self.assertEqual(config.DISCIPLINE["halt_drawdown_pct"], 0.08)
        total = sum(len(m["symbols"]) for m in config.MARKETS.values())
        self.assertGreaterEqual(total, 15)
        for sym in config.MARKETS["crypto"]["symbols"]:
            self.assertIn(sym, data.COINBASE_MAP)
