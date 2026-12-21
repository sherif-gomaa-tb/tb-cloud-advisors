"""21 Dec 2026: علامة الفحص تُحفظ في state/live.json حتى لو رصيد الكتاب ما اتغيرش.

العيب اللي بيغطيه الاختبار: _write_marks بتحسب العلامات وتحدّث marks.as_of في الذاكرة،
لكن manage_open_crypto كانت بتحفظ الملف بس لو رصيد كتاب اتغيّر (updated) أو كان فيه
حدث شبكة. فلو الأسعار اتجددت والرصيد قرّب لنفس القرشين، live.json ما بيتكتبش، ووقت
«آخر تحديث» على الصفحة يجمّد بينما الفحص الآلي شغّال. الاختبار بيشتغل على الحفظ نفسه
(الملف على القرص) مش على الذاكرة.
"""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tb import config, state as state_mod, watch  # noqa: E402


def _state():
    return {
        "version": "0.8.9",
        "markets": {
            "egx": {"cash": 0.0, "equity": 0.0},
            "global": {"cash": 5988.75, "equity": 5988.75},
            "crypto": {"cash": 1000.0, "equity": 1010.0},
        },
        "positions": [
            {"id": 1, "market": "crypto", "side": "long", "symbol": "BTCUSDT", "qty": 0.1,
             "entry": 100.0, "stop": 90.0, "target": 120.0, "notional": 10.0, "cost": 10.0,
             "risk_amount": 1.0, "opened": "2026-12-20", "opinions": {"crypto": 1},
             "score": 0.5, "reason": "t", "strategy": ["panel"]},
        ],
        "closed": [],
        "block_log": [],
        "counters": {},
        "next_id": 2,
        "marks": {"as_of": "2026-12-21T02:53:22+00:00", "prices": {"BTCUSDT": 100.0}},
    }


class TestMarksArePersistedEveryTick(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_dir = config.STATE_DIR
        config.STATE_DIR = Path(self.tmp.name)
        self.now = datetime(2026, 12, 21, 3, 12, 25, tzinfo=timezone.utc)

    def tearDown(self):
        config.STATE_DIR = self.old_dir
        self.tmp.cleanup()

    def _seed(self):
        state_mod.save(_state(), "live")

    def _disk(self):
        with open(Path(self.tmp.name) / "live.json", encoding="utf-8") as fh:
            return json.load(fh)

    def test_tick_persists_new_marks_when_no_book_equity_moves(self):
        self._seed()
        # حركة سعرية أصغر من قرشين على رصيد الكتاب: equity تفضل 1010.00
        watch.manage_open_crypto({"BTCUSDT": 100.001}, now=self.now)
        disk = self._disk()
        self.assertEqual(disk["marks"]["as_of"], "2026-12-21T03:12:25+00:00")
        self.assertAlmostEqual(disk["marks"]["prices"]["BTCUSDT"], 100.001, places=6)
        self.assertEqual(disk["markets"]["crypto"]["equity"], 1010.0)

    def test_tick_still_persists_when_prices_are_byte_identical(self):
        self._seed()
        watch.manage_open_crypto({"BTCUSDT": 100.0}, now=self.now)
        self.assertEqual(self._disk()["marks"]["as_of"], "2026-12-21T03:12:25+00:00")

    def test_write_marks_reports_a_change_even_without_an_equity_move(self):
        st = _state()
        changed = watch._write_marks(st, {"BTCUSDT": 100.001}, self.now)
        self.assertTrue(changed)
        self.assertEqual(st["marks"]["as_of"], "2026-12-21T03:12:25+00:00")


if __name__ == "__main__":
    unittest.main()
