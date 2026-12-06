"""سطر إغلاقات اليوم في التقرير يجمع إغلاقات الدورة وإغلاقات المراقبة اللحظية.

الخلل الذي يحرسه هذا الاختبار: في 2026-12-06 أُغلق 14 مركزاً بوقف الخسارة بين الدورات،
وكتب التقرير في أعلاه «مراكز مغلقة اليوم: 0»، لأن العدّاد كان يرى إغلاقات الدورة فقط.
"""
import unittest

from tb import report


class ClosedTodayLineTest(unittest.TestCase):
    def test_counts_cycle_and_intraday_closes(self):
        result = {"date": "2026-12-06", "closed": [{"symbol": "X"}]}
        state = {"intraday_closed": [
            {"date": "2026-12-06", "symbol": "BTCUSDT", "pnl": -11.46},
            {"date": "2026-12-06", "symbol": "ETHUSDT", "pnl": -10.94},
            {"date": "2026-12-05", "symbol": "HBARUSDT", "pnl": -13.56},
        ]}
        line = report._closed_today_line(result, state)
        self.assertIn("3", line)
        self.assertIn("منها 2 أُغلقت بين الدورات", line)

    def test_without_intraday_closes_keeps_the_plain_line(self):
        result = {"date": "2026-12-06", "closed": [{"symbol": "X"}, {"symbol": "Y"}]}
        self.assertEqual(report._closed_today_line(result, {}), "- مراكز مغلقة اليوم: 2")

    def test_no_closes_at_all(self):
        self.assertEqual(report._closed_today_line({"date": "2026-12-06", "closed": []}, {}),
                         "- مراكز مغلقة اليوم: 0")


if __name__ == "__main__":
    unittest.main()
