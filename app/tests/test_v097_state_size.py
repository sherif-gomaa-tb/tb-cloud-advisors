"""حجم ملف الحالة (19 ديسمبر 2026، قرار Main).

`state/live.json` وصل 37.7 ميجا، والريبو بيحفظه كل دورة (10 دورات في اليوم).
السبب مقيس: نسخ `pre_day` القديمة (15 ميجا بلا قارئ)، وسجل الدورات النهارية بلا
سقف (3.7 ميجا)، ومسافات `indent=2` (13.9 ميجا). الاختبارات هنا بتثبّت إن التلاتة
اتظبطوا، وإن الحالة بتفضل تُقرأ وتُكتب صح بعد التغيير.
"""
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tb import broker, config, data, engine, state as state_mod  # noqa: E402


class CompactSaveTests(unittest.TestCase):
    def test_saved_file_has_no_pretty_printing(self):
        state = broker.new_state("2026-12-01")
        state["positions"] = [{"symbol": "BTCUSDT", "market": "crypto", "notional": 100.0}]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "live.json"
            state_mod.save(state, mode="live", path=path)
            text = path.read_text(encoding="utf-8")
        self.assertNotIn("\n", text.strip())
        self.assertIn('"positions":[', text)
        self.assertEqual(json.loads(text)["positions"][0]["symbol"], "BTCUSDT")

    def test_round_trip_keeps_the_state(self):
        state = broker.new_state("2026-12-01")
        state["notes_ar"] = "نص عربي"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "live.json"
            state_mod.save(state, mode="live", path=path)
            loaded = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(loaded["notes_ar"], "نص عربي")
        self.assertEqual(loaded["markets"].keys(), state["markets"].keys())


def snapshot():
    return data.sample_snapshot(data.sample_length() - 1)


def day_of(snap):
    return next(iter(snap["symbols"].values()))["history"][-1]["date"]


class PreDayTests(unittest.TestCase):
    def test_only_today_is_kept(self):
        state = broker.new_state("2026-01-01")
        state["pre_day"] = {"2026-12-%02d" % day: {"stale": True} for day in range(10, 18)}
        snap = snapshot()
        today = day_of(snap)
        engine.run_day(snap, today=today, state=state, save=False, cycle="full")
        self.assertEqual(list(state["pre_day"].keys()), [today])

    def test_force_still_restores_the_same_day(self):
        # القارئ الوحيد لـpre_day هو إعادة تشغيل الدورة الكاملة، ولازم يفضل شغّال.
        state = broker.new_state("2026-01-01")
        snap = snapshot()
        today = day_of(snap)
        engine.run_day(copy.deepcopy(snap), today=today, state=state, save=False, cycle="full")
        before = json.dumps(state.get("positions"), sort_keys=True)
        engine.run_day(copy.deepcopy(snap), today=today, state=state, save=False, cycle="full",
                       force=True)
        self.assertIn(today, state.get("pre_day") or {})
        self.assertEqual(json.dumps(state.get("positions"), sort_keys=True), before)


class LogCapTests(unittest.TestCase):
    def test_intraday_log_is_capped(self):
        state = broker.new_state("2026-01-01")
        state["intraday_days"] = [{"date": "2026-11-%02d" % (i % 28 + 1), "slot": "%02d:00" % (i % 24)}
                                  for i in range(60)]
        snap = snapshot()
        engine.run_day(snap, today=day_of(snap), state=state, save=False, cycle="intraday",
                       slot="10:30")
        self.assertEqual(len(state["intraday_days"]), 20)

    def test_midday_log_is_capped(self):
        state = broker.new_state("2026-01-01")
        state["midday_days"] = [{"date": "2026-11-%02d" % (i % 28 + 1)} for i in range(45)]
        snap = snapshot()
        engine.run_day(snap, today=day_of(snap), state=state, save=False, cycle="midday")
        self.assertEqual(len(state["midday_days"]), 30)

    def test_slot_dedupe_still_sees_today(self):
        # السقف ما يكسرش فحص تكرار الخانة: آخر يومين محفوظين دائماً.
        state = broker.new_state("2026-01-01")
        state["intraday_days"] = [{"date": "2026-11-01", "slot": "10:30"} for _ in range(40)]
        snap = snapshot()
        today = day_of(snap)
        engine.run_day(snap, today=today, state=state, save=False, cycle="intraday", slot="10:30")
        again = engine.run_day(snapshot(), today=today, state=state, save=False,
                               cycle="intraday", slot="10:30")
        self.assertTrue(again.get("skipped"))


if __name__ == "__main__":
    unittest.main()
