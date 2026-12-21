"""خانة زمنية واحدة تُحسب مرة واحدة في اليوم، مهما كان السجل اللي كتب فيها.

7 ديسمبر 2026: كرون جيتهاب اليومي (7 17 * * *) اتأخر 58 دقيقة، وcloud_run.py
كان بيقرا الجدولة بـstartswith("17 ") فحوّله لدورة نهار بخانة 17:07، فنفّذ
نفس السلوت مرتين (34 استدعاء نموذج زيادة). الاختبارات دي بتثبّت الإصلاحين.
"""
import unittest

from tb import engine
from tb.schedule_map import cycle_and_slot


class TestScheduleMap(unittest.TestCase):
    def test_the_daily_cron_is_daily_not_an_intraday_slot(self):
        self.assertEqual(cycle_and_slot("7 17 * * *"), ("daily", None))

    def test_the_midday_cron_is_midday(self):
        self.assertEqual(cycle_and_slot("11 11 * * *"), ("midday", None))

    def test_other_crons_keep_their_slot_label(self):
        self.assertEqual(cycle_and_slot("0 7 * * *"), ("intraday", "07:00"))
        self.assertEqual(cycle_and_slot("30 10 * * *"), ("intraday", "10:30"))
        self.assertEqual(cycle_and_slot("0 19 * * *"), ("intraday", "19:00"))
        self.assertEqual(cycle_and_slot("30 20 * * *"), ("intraday", "20:30"))

    def test_an_unreadable_schedule_falls_back_to_daily(self):
        self.assertEqual(cycle_and_slot(""), ("daily", None))
        self.assertEqual(cycle_and_slot("nonsense"), ("daily", None))


class TestSlotAlreadyRan(unittest.TestCase):
    today = "2026-12-07"

    def test_a_late_intraday_1707_is_blocked_by_the_daily_record(self):
        state = {"days": [{"date": self.today, "cycle": "full"}], "intraday_days": []}
        self.assertTrue(engine._slot_already_ran(state, self.today, "intraday", "17:07"))

    def test_a_daily_run_is_blocked_when_an_intraday_1707_already_wrote(self):
        state = {"days": [], "intraday_days": [{"date": self.today, "slot": "17:07"}]}
        self.assertTrue(engine._slot_already_ran(state, self.today, "full", None))

    def test_another_slot_does_not_block(self):
        state = {"intraday_days": [{"date": self.today, "slot": "16:00"}]}
        self.assertFalse(engine._slot_already_ran(state, self.today, "intraday", "19:00"))

    def test_the_same_intraday_slot_twice_is_blocked(self):
        state = {"intraday_days": [{"date": self.today, "slot": "19:00"}]}
        self.assertTrue(engine._slot_already_ran(state, self.today, "intraday", "19:00"))

    def test_yesterday_does_not_block_today(self):
        state = {"days": [{"date": "2026-12-06", "cycle": "full"}],
                 "intraday_days": [{"date": "2026-12-06", "slot": "19:00"}]}
        self.assertFalse(engine._slot_already_ran(state, self.today, "intraday", "19:00"))
        self.assertFalse(engine._slot_already_ran(state, self.today, "full", None))

    def test_midday_is_blocked_by_an_earlier_midday_record(self):
        state = {"midday_days": [{"date": self.today, "cycle": "midday"}]}
        self.assertTrue(engine._slot_already_ran(state, self.today, "midday", None))
        self.assertFalse(engine._slot_already_ran(state, self.today, "intraday", "19:00"))

    def test_a_slot_less_daily_record_blocks_the_slot_it_was_dispatched_for(self):
        # 18 ديسمبر 2026: الدورة اليومية أُطلقت بخانة 07:00 وسجلها بلا خانة،
        # فدورة نهار لنفس الخانة لازم تتخطى.
        state = {"days": [{"date": self.today, "cycle": "full",
                           "dispatch_slot": "07:00"}]}
        self.assertTrue(engine._slot_already_ran(state, self.today, "intraday", "07:00"))

    def test_a_day_without_a_daily_record_runs_its_first_slot(self):
        state = {"days": [], "midday_days": [], "intraday_days": []}
        self.assertFalse(engine._slot_already_ran(state, self.today, "intraday", "07:00"))

    def test_a_daily_record_dispatched_at_1707_does_not_block_the_evening_slots(self):
        state = {"days": [{"date": self.today, "cycle": "full",
                           "dispatch_slot": "17:07"}]}
        self.assertTrue(engine._slot_already_ran(state, self.today, "intraday", "17:07"))
        self.assertFalse(engine._slot_already_ran(state, self.today, "intraday", "19:00"))
        self.assertFalse(engine._slot_already_ran(state, self.today, "intraday", "20:30"))

    def test_a_daily_record_dispatched_at_0700_does_not_block_the_evening_daily(self):
        # 20 ديسمبر 2026: سطر 18 ديسمبر أُطلق 07:00 قبل الافتتاح وسجله dispatch_slot
        # 07:00، وكان بيمنع دورة 17:07 من الشغل، فسطر الحقوق اليومي وقف على أسعار
        # اليوم اللي قبله. الخانة المعروفة تغطي نفسها بس.
        state = {"days": [{"date": self.today, "cycle": "full",
                           "dispatch_slot": "07:00"}]}
        self.assertFalse(engine._slot_already_ran(state, self.today, "full", "17:07"))
        self.assertTrue(engine._slot_already_ran(state, self.today, "full", "07:00"))
        self.assertFalse(engine._slot_already_ran(state, self.today, "intraday", "17:07"))

    def test_a_daily_record_dispatched_at_1707_still_blocks_a_second_daily(self):
        state = {"days": [{"date": self.today, "cycle": "full",
                           "dispatch_slot": "17:07"}]}
        self.assertTrue(engine._slot_already_ran(state, self.today, "full", "17:07"))

    def test_run_day_returns_skipped_instead_of_running(self):
        state = {"days": [{"date": self.today, "cycle": "full"}]}
        result = engine.run_day({}, today=self.today, state=state, save=False,
                                cycle="intraday", slot="17:07")
        self.assertTrue(result.get("skipped"))
        self.assertEqual(result.get("slot"), "17:07")
