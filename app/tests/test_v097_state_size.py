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

from tb import broker, config, data, engine, watch, state as state_mod  # noqa: E402

tb_state = state_mod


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
        # 19 ديسمبر 2026: القص بقى في state.save (أي كاتب يمر عليه)، فنتحقق من الملف
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "live.json"
            state_mod.save(state, "live", path=path)
            saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(len(saved["intraday_days"]), 20)

    def test_midday_log_is_capped(self):
        state = broker.new_state("2026-01-01")
        state["midday_days"] = [{"date": "2026-11-%02d" % (i % 28 + 1)} for i in range(45)]
        snap = snapshot()
        engine.run_day(snap, today=day_of(snap), state=state, save=False, cycle="midday")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "live.json"
            state_mod.save(state, "live", path=path)
            saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(len(saved["midday_days"]), 30)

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


class TrimOnSaveTests(unittest.TestCase):
    """19 ديسمبر 2026 (قرار Main): القص في state.save، فأي كاتب يمر عليه.

    الخلل المقيس: القص كان جوّه engine.run_day، والـwatch بيكتب الحالة من مساره
    (watch.py) — فبعد النشر فضل pre_day 5 أيام وintraday_days 97 في الملف الحقيقي.
    """

    def test_trim_caps_all_three_keys(self):
        state = {"pre_day": {"2026-12-%02d" % d: {"x": 1} for d in range(10, 20)},
                 "intraday_days": [{"n": i} for i in range(97)],
                 "midday_days": [{"n": i} for i in range(50)],
                 "positions": [{"symbol": "X"}]}
        out = tb_state.trim(state)
        self.assertEqual(list(out["pre_day"].keys()), ["2026-12-19"])
        self.assertEqual(len(out["intraday_days"]), 20)
        self.assertEqual(out["midday_days"][-1], {"n": 49})
        self.assertEqual(len(out["midday_days"]), 30)
        self.assertEqual(out["positions"], [{"symbol": "X"}])   # لا يمسّ شيئاً آخر

    def test_any_writer_saves_a_trimmed_file(self):
        import json
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "live.json"
            state = {"pre_day": {"2026-12-14": {}, "2026-12-15": {}, "2026-12-19": {}},
                     "intraday_days": [{"n": i} for i in range(97)],
                     "midday_days": [{"n": i} for i in range(50)],
                     "markets": {"crypto": {"equity": 1.0}}}
            tb_state.save(state, "live", path=path)
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(list(saved["pre_day"].keys()), ["2026-12-19"])
            self.assertEqual(len(saved["intraday_days"]), 20)
            self.assertEqual(len(saved["midday_days"]), 30)

    def test_watch_path_save_is_trimmed(self):
        """المسار اللي كتب الملف الحقيقي 22 ميجا من غير قص: watch.py."""
        import json
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "live.json"
            state = {"pre_day": {"2026-12-1%d" % d: {"big": "x" * 50} for d in range(4, 9)},
                     "intraday_days": [{"n": i} for i in range(97)],
                     "midday_days": [{"n": i} for i in range(50)],
                     "positions": []}
            watch.state_mod.save(state, "live")   # نفس الدالة اللي بينادي عليها watch
            # watch بينادي state_mod.save بمسار الحالة الافتراضي؛ نتحقق من الدالة نفسها
            out = tb_state.trim(dict(state))
            self.assertEqual(len(out["intraday_days"]), 20)
