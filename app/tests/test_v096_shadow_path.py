"""مسار الظل — المرحلة 1 من الخيار (ج) (19 ديسمبر 2026).

قرار Main: قبل فتح تجميع العائلات لايف، نجمع أرقاماً من الدورات الحقيقية:
توزيع الدرجة الجديدة، وعدد الرموز اللي تمر عند كل عتبة، وكم قراراً كان هيتغير.
الفلاج `config.SHADOW_PATH` افتراضي مقفول.

القاعدة الحاكمة في كل اختبار هنا: **صفر تغيير في التداول**. لو `action` أو
`notional` اختلفوا بفتح الفلاج، الاختبار يفشل — الظل مقياس لا قرار.
"""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tb import broker, config, data, engine, report, shadow  # noqa: E402


class FlagMixin:
    def setUp(self):
        self.old_shadow = config.SHADOW_PATH
        self.old_families = config.FAMILY_AGGREGATION
        config.SHADOW_PATH = True
        config.FAMILY_AGGREGATION = False
        self.addCleanup(self._restore)

    def _restore(self):
        config.SHADOW_PATH = self.old_shadow
        config.FAMILY_AGGREGATION = self.old_families


def sample_snapshot(offset=1):
    return data.sample_snapshot(data.sample_length() - offset)


def snapshot_day(snapshot):
    """تاريخ آخر نقطة في العينة. لازم يكون هو «اليوم»: الدورة تعلّم البيانات
    القديمة كـ«متقادمة» وتفرّغ اللقطة، والقرارات تبقى صفر وده يفرّغ الظل."""
    first = next(iter(snapshot["symbols"].values()))
    return first["history"][-1]["date"]


def run(snapshot, state, day=None, **kwargs):
    return engine.run_day(snapshot, today=day or snapshot_day(snapshot), state=state,
                          save=False, **kwargs)


def day_of(result):
    """سجل اليوم من الحالة الناتجة: هو مصدر `decision_log` و`decision_counts`."""
    days = (result.get("state") or {}).get("days") or []
    return days[-1] if days else {}


def actions(result):
    return [(row["symbol"], row["action"], round(row["notional"], 6))
            for row in day_of(result).get("decision_log") or []]


class FlagTests(unittest.TestCase):
    def test_default_is_off(self):
        # الفلاج مقفول ما لم يُفتح صراحةً من البيئة أو من هنا.
        import importlib
        import os
        previous = os.environ.pop("TB_SHADOW_PATH", None)
        try:
            importlib.reload(config)
            self.assertFalse(config.SHADOW_PATH)
        finally:
            if previous is not None:
                os.environ["TB_SHADOW_PATH"] = previous
            importlib.reload(config)


class ZeroChangeTests(FlagMixin, unittest.TestCase):
    def test_decisions_and_execution_are_identical_with_the_flag_on(self):
        snapshot = sample_snapshot()
        base_state = broker.new_state("2026-12-01")
        config.SHADOW_PATH = False
        off = run(snapshot, copy.deepcopy(base_state))
        config.SHADOW_PATH = True
        on = run(snapshot, copy.deepcopy(base_state))
        self.assertEqual(actions(off), actions(on))
        self.assertEqual(off.get("executed"), on.get("executed"))
        self.assertEqual(day_of(off)["decision_counts"], day_of(on)["decision_counts"])
        self.assertEqual(day_of(off)["equity_by_currency"], day_of(on)["equity_by_currency"])

    def test_the_live_decision_is_not_rewritten_by_the_shadow(self):
        snapshot = sample_snapshot()
        state = broker.new_state("2026-12-01")
        result = run(snapshot, state)
        record = day_of(result)["shadow"]
        self.assertTrue(record["enabled"])
        old = {row["symbol"]: row["old_score"] for row in record["symbols"]}
        for row in day_of(result)["decision_log"]:
            if row["symbol"] in old:
                # درجة الظل «القديمة» هي نفس درجة القرار الحقيقي بالحرف.
                self.assertAlmostEqual(old[row["symbol"]], round(row["score"], 3), places=3)


class ExecutedTradeTests(FlagMixin, unittest.TestCase):
    """الاختبار اللي بيهم: دورة فيها صفقات فعلية، مش كلها انتظار.

    سقف الاتجاه الواحد (one_side_cap) بيقفل الدخول على كتاب فاضي، فبيتفتح هنا
    عن قصد: الغرض قياس إن الظل ما بيغيّرش صفقة منفّذة، مش اختبار الحارس نفسه.
    """

    def setUp(self):
        super().setUp()
        from tb import guard
        self.old_cap = guard.ONE_SIDE_CAP
        guard.ONE_SIDE_CAP = {}
        self.addCleanup(lambda: setattr(guard, "ONE_SIDE_CAP", self.old_cap))

    def test_executed_trades_are_identical_in_both_flag_states(self):
        snapshot = sample_snapshot()
        base_state = broker.new_state("2026-01-01")
        config.SHADOW_PATH = False
        off = run(copy.deepcopy(snapshot), copy.deepcopy(base_state))
        config.SHADOW_PATH = True
        on = run(copy.deepcopy(snapshot), copy.deepcopy(base_state))
        self.assertTrue(off["executed"], "السيناريو لازم يفتح صفقة، وإلا الاختبار بلا معنى")
        self.assertEqual(off["executed"], on["executed"])
        self.assertEqual(actions(off), actions(on))
        self.assertEqual(off["state"]["positions"], on["state"]["positions"])

    def test_shadow_leaves_the_opinions_and_decisions_untouched(self):
        snapshot = sample_snapshot()
        state = broker.new_state("2026-01-01")
        result = run(copy.deepcopy(snapshot), state)
        opinions = result["opinions"]
        before = {advisor: [(item.symbol, item.stance, item.confidence)
                            for item in items] for advisor, items in opinions.items()}
        decisions = result["decisions"]
        snapshot_before = [(decision.symbol, decision.action, round(decision.notional, 6),
                            round(decision.net_score, 6)) for decision in decisions]
        record = shadow.evaluate(opinions, decisions, state, result["snapshot"], result["date"],
                                 "full")
        after = {advisor: [(item.symbol, item.stance, item.confidence)
                           for item in items] for advisor, items in opinions.items()}
        self.assertEqual(before, after)
        self.assertEqual(snapshot_before,
                         [(decision.symbol, decision.action, round(decision.notional, 6),
                           round(decision.net_score, 6)) for decision in decisions])
        self.assertTrue(record["symbols"])


class RecordTests(FlagMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.snapshot = sample_snapshot()
        self.state = broker.new_state("2026-12-01")
        self.result = run(self.snapshot, self.state)
        self.record = day_of(self.result)["shadow"]

    def test_only_the_agreed_fields_per_symbol(self):
        # تصحيح Main: ثلاثة حقول لكل رمز، لا كل الحقول، حتى لا تتضخم الحالة.
        # وطلب تانٍ منه: صفقة الظل اللي كانت هتدخل تسجّل دخولها ووقفها وهدفها،
        # عشان نتحقق من نتيجتها لاحقاً بالسعر الحقيقي.
        for row in self.record["symbols"]:
            base = {"symbol", "old_score", "new_score", "would_action"}
            if row["would_action"] in ("BUY", "SELL"):
                self.assertEqual(set(row), base | {"side", "entry", "stop", "target"})
            else:
                self.assertEqual(set(row), base)

    def test_entry_levels_sit_on_the_right_side(self):
        entered = [row for row in self.record["symbols"]
                   if row["would_action"] in ("BUY", "SELL")]
        self.assertTrue(entered, "لازم يكون فيه صفقة ظل واحدة على الأقل في السيناريو")
        for row in entered:
            if row["side"] == "long":
                self.assertLess(row["stop"], row["entry"])
                self.assertLess(row["entry"], row["target"])
            else:
                self.assertLess(row["target"], row["entry"])
                self.assertLess(row["entry"], row["stop"])

    def test_entries_ledger_carries_the_date(self):
        ledger = shadow.entries(self.state)
        self.assertEqual(len(ledger), len([row for row in self.record["symbols"]
                                           if row["would_action"] in ("BUY", "SELL")]))
        for item in ledger:
            self.assertEqual(item["date"], snapshot_day(self.snapshot))
            self.assertIn(item["side"], ("long", "short"))
            self.assertIn("entry", item)

    def test_every_scored_symbol_has_a_row(self):
        self.assertEqual(len(self.record["symbols"]),
                         len(day_of(self.result)["decision_log"]))
        self.assertEqual(self.record["counts"]["scored"], len(self.record["symbols"]))

    def test_would_action_is_a_real_action(self):
        for row in self.record["symbols"]:
            self.assertIn(row["would_action"], ("BUY", "SELL", "HOLD"))

    def test_distribution_covers_the_new_scores(self):
        distribution = self.record["distribution"]
        values = [row["new_score"] for row in self.record["symbols"]]
        self.assertIsNotNone(distribution["median"])
        self.assertAlmostEqual(distribution["min"], min(values), places=3)
        self.assertAlmostEqual(distribution["max"], max(values), places=3)
        self.assertLessEqual(distribution["min"], distribution["p25"])
        self.assertLessEqual(distribution["p25"], distribution["median"])
        self.assertLessEqual(distribution["median"], distribution["p75"])
        self.assertLessEqual(distribution["p75"], distribution["max"])

    def test_threshold_table_is_monotonic(self):
        thresholds = self.record["thresholds"]
        self.assertEqual(set(thresholds), {"0.20", "0.15", "0.12", "0.10", "0.08", "0.06"})
        passes = [thresholds[key]["pass"] for key in ("0.20", "0.15", "0.12", "0.10", "0.08", "0.06")]
        self.assertEqual(passes, sorted(passes))
        for key, bucket in thresholds.items():
            self.assertLessEqual(bucket["change"], bucket["pass"])
            self.assertLessEqual(bucket["pass"], len(self.record["symbols"]))

    def test_gate_change_is_measured_against_the_old_gate(self):
        # التغيير يُقاس بين بوابة المسار القديم وبوابة التجميع، لا بين التجميع
        # والقرار الحقيقي — وإلا نُسب إلى التجميع ما أوقفه حارس مخاطرة.
        counts = self.record["counts"]
        self.assertIn("old_gate_actions", counts)
        self.assertEqual(sum(counts["old_gate_actions"].values()), counts["scored"])
        entries = sum(value for key, value in counts["would_actions"].items() if key in ("BUY", "SELL"))
        self.assertLessEqual(counts["new_entries"] + counts["blocked_elsewhere"], entries)

    def test_status_summary_carries_the_shadow_numbers(self):
        from run import _shadow_summary
        summary = _shadow_summary(self.result)
        self.assertTrue(summary["enabled"])
        self.assertEqual(summary["scored"], self.record["counts"]["scored"])
        self.assertEqual(summary["calls"], 0)
        self.assertIn("0.20", summary["thresholds"])

    def test_shadow_makes_no_extra_model_calls(self):
        # المرحلة 1: نفس الآراء، تجميع مختلف. صفر نداءات زيادة.
        self.assertEqual(self.record["calls"], 0)
        self.assertEqual(self.record["failed"], 0)

    def test_report_shows_the_shadow_section(self):
        text = report.build_markdown(self.result)
        self.assertIn("مسار الظل", text)
        self.assertIn("القرار الحقيقي لم يتغيّر", text)

    def test_report_hides_it_when_the_flag_is_off(self):
        config.SHADOW_PATH = False
        result = run(self.snapshot, broker.new_state("2026-12-01"))
        self.assertEqual(day_of(result)["shadow"], {"enabled": False})
        self.assertNotIn("مسار الظل", report.build_markdown(result))


class FailureIsolationTests(FlagMixin, unittest.TestCase):
    def test_a_shadow_crash_never_stops_the_cycle(self):
        snapshot = sample_snapshot()
        base_state = broker.new_state("2026-12-01")
        config.SHADOW_PATH = False
        baseline = run(snapshot, copy.deepcopy(base_state))

        config.SHADOW_PATH = True
        original = shadow.evaluate
        self.addCleanup(lambda: setattr(shadow, "evaluate", original))

        def boom(*args, **kwargs):
            raise RuntimeError("ظل مكسور")

        shadow.evaluate = boom
        state = copy.deepcopy(base_state)
        result = run(snapshot, state)
        self.assertEqual(actions(baseline), actions(result))
        self.assertEqual(baseline.get("executed"), result.get("executed"))
        record = day_of(result)["shadow"]
        self.assertTrue(record["enabled"])
        self.assertEqual(record["failed"], 1)
        self.assertIn("ظل مكسور", record["error"])
        self.assertIn("فشل مسار الظل", report.build_markdown(result))

    def test_failure_is_recorded_in_the_daily_row(self):
        snapshot = sample_snapshot()
        state = broker.new_state("2026-12-01")
        original = shadow.evaluate
        self.addCleanup(lambda: setattr(shadow, "evaluate", original))
        shadow.evaluate = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x"))
        run(snapshot, state)
        row = state["shadow_daily"][-1]
        self.assertEqual(row["failed"], 1)
        self.assertEqual(row["scored"], 0)


class FamiliesOnTests(FlagMixin, unittest.TestCase):
    def test_shadow_steps_aside_when_families_drive_the_real_decision(self):
        config.FAMILY_AGGREGATION = True
        result = run(sample_snapshot(), broker.new_state("2026-12-01"))
        record = day_of(result)["shadow"]
        self.assertTrue(record["enabled"])
        self.assertIn("skipped", record)
        self.assertEqual(record["symbols"], [])


class DailyTests(FlagMixin, unittest.TestCase):
    def test_daily_rows_are_kept_and_capped(self):
        state = {}
        for index in range(shadow.DAILY_KEEP + 5):
            shadow.remember(state, {"date": "2026-12-%02d" % (index % 28 + 1), "cycle": "full",
                                    "scored": 2, "would_change": 1, "calls": 0, "failed": 0,
                                    "thresholds": {"0.20": {"pass": 1, "change": 1}},
                                    "distribution": {"median": 0.1}})
        self.assertEqual(len(state["shadow_daily"]), shadow.DAILY_KEEP)

    def test_totals_add_up(self):
        state = {"shadow_daily": [
            {"date": "2026-12-17", "cycle": "full", "scored": 4, "would_change": 2, "calls": 0,
             "failed": 0, "thresholds": {"0.20": {"pass": 2, "change": 2}},
             "distribution": {"median": 0.1}},
            {"date": "2026-12-18", "cycle": "full", "scored": 6, "would_change": 1, "calls": 0,
             "failed": 0, "thresholds": {"0.20": {"pass": 3, "change": 1}},
             "distribution": {"median": 0.2}},
            {"date": "2026-12-18", "cycle": "full", "skipped": "لا"},
        ]}
        total = shadow.totals(state)
        self.assertEqual(total["cycles"], 2)
        self.assertEqual(total["scored"], 10)
        self.assertEqual(total["would_change"], 3)
        self.assertEqual(total["thresholds"]["0.20"], {"pass": 5, "change": 3})
        self.assertAlmostEqual(total["change_rate"], 0.3)

    def test_daily_row_is_written_on_an_intraday_cycle_too(self):
        state = broker.new_state("2026-12-01")
        snapshot = sample_snapshot()
        run(snapshot, state, cycle="intraday", slot="10:30")
        self.assertTrue(state.get("shadow_daily"))
        self.assertEqual(state["shadow_daily"][-1]["cycle"], "intraday")

    def test_daily_row_is_written_on_a_full_cycle(self):
        state = broker.new_state("2026-12-01")
        self.snapshot = sample_snapshot()
        run(self.snapshot, state)
        self.assertTrue(state.get("shadow_daily"))
        self.assertEqual(state["shadow_daily"][-1]["date"], snapshot_day(self.snapshot))


class WouldActionTests(unittest.TestCase):
    def test_below_threshold_is_hold(self):
        snapshot = {"symbols": {"BTCUSDT": {"history": [{"close": 100.0 + i} for i in range(25)]}}}
        self.assertEqual(shadow._would_action(snapshot, "BTCUSDT", 0.19, 0.9, 3), "HOLD")

    def test_clear_long_is_a_buy(self):
        snapshot = {"symbols": {"BTCUSDT": {"history": [{"close": 100.0 + i} for i in range(25)]}}}
        self.assertEqual(shadow._would_action(snapshot, "BTCUSDT", 0.4, 0.9, 3), "BUY")

    def test_too_few_voices_is_hold(self):
        snapshot = {"symbols": {"BTCUSDT": {"history": [{"close": 100.0 + i} for i in range(25)]}}}
        self.assertEqual(shadow._would_action(snapshot, "BTCUSDT", 0.9, 0.9, 1), "HOLD")

    def test_low_agreement_is_hold(self):
        snapshot = {"symbols": {"BTCUSDT": {"history": [{"close": 100.0 + i} for i in range(25)]}}}
        self.assertEqual(shadow._would_action(snapshot, "BTCUSDT", 0.9, 0.5, 3), "HOLD")


if __name__ == "__main__":
    unittest.main()
