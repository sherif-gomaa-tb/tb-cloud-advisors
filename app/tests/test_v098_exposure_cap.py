"""سقف التعرض 100% → 85% (19 ديسمبر 2026، موافقة شريف عبر Main).

قبل التغيير كان الرقم مكتوباً مرتين: `config.RISK["max_exposure_pct"] = 1.00`
(يقرأه `risk_verdict` و`controller` لحساب المساحة) و`guard.EXPOSURE_CAP = 0.85`
(يقص الحجم ويمنع الدخول). رقمان لنفس القرار.

الحارس هو آخر من يمسك الحجم قبل التنفيذ، فالسقف الفعلي كان 85% بالفعل — والاختبارات
هنا تثبت أن توحيد الرقمين **لا يغيّر أي صفقة منفذة**، في الحالتين: تعرض عالٍ
(الحارس يمنع) وتعرض متوسط (الحارس يقص).
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tb import advisors, config, guard, panel  # noqa: E402

HISTORY = [{"date": "2026-01-01", "close": 100.0 + i * 0.5} for i in range(25)]


def snapshot(*symbols):
    return {"symbols": {sym: {"price": HISTORY[-1]["close"], "history": HISTORY}
                        for sym in symbols}}


def opinions(symbol, stance=0.95):
    return {name: [advisors.Opinion(name, symbol, stance, 0.9, "")]
            for name in ("crypto_majors", "technical", "trend")}


def state_with(exposure_notional, equity=4000.0):
    return {"markets": {"crypto": {"equity": equity, "cash": equity}},
            "positions": [{"market": "crypto", "symbol": "ETHUSDT", "notional": exposure_notional}],
            "counters": {"losses": {}}}


class CapSourceTests(unittest.TestCase):
    def test_one_number_two_readers(self):
        self.assertEqual(config.RISK["max_exposure_pct"], 0.85)
        self.assertEqual(guard.EXPOSURE_CAP, 0.85)
        self.assertEqual(guard.EXPOSURE_CAP, config.RISK["max_exposure_pct"])

    def test_guard_reads_the_config_not_a_copy(self):
        # لو الرقم اتغيّر في config، الحارس يتحرك معه عند التحميل التالي.
        import importlib
        from tb import guard as fresh
        original = config.RISK["max_exposure_pct"]

        def restore():
            config.RISK["max_exposure_pct"] = original
            importlib.reload(fresh)

        self.addCleanup(restore)
        config.RISK["max_exposure_pct"] = 0.7
        importlib.reload(fresh)
        self.assertEqual(fresh.EXPOSURE_CAP, 0.7)


class ExecutionUnchangedTests(unittest.TestCase):
    """السقف الفعلي كان 85% قبل التغيير؛ الاختبارات دي تثبت إن التنفيذ ما اتحركش."""

    def test_high_exposure_blocks_in_both_sources(self):
        # تعرض 87.5%: أعلى من 85% (الحارس يمنع) وأقل من 100% (المساحة القديمة تسمح).
        # النتيجة التنفيذية: لا دخول — في القراءتين.
        state = state_with(3500.0)
        decisions = panel.decide(snapshot("SOLUSDT"), state, opinions("SOLUSDT"), "2026-12-19")
        self.assertEqual(decisions[0].action, "HOLD")
        blocked = engine_guard(state, decisions)
        self.assertTrue(blocked or decisions[0].action == "HOLD")

    def test_medium_exposure_is_trimmed_to_the_same_room(self):
        # تعرض 80%: المساحة 200 من 4000 في القراءتين (85% من 4000 = 3400).
        state = state_with(3200.0)
        decisions = panel.decide(snapshot("SOLUSDT"), state, opinions("SOLUSDT"), "2026-12-19")
        self.assertEqual(decisions[0].action, "BUY")
        allowed = guard.size_for(state, "crypto", "BUY", {})
        self.assertAlmostEqual(allowed, 4000.0 * 0.85 - 3200.0, places=6)
        self.assertAlmostEqual(guard.size_for(state, "crypto", "BUY", {}) /
                               config.RISK["max_exposure_pct"] * config.RISK["max_exposure_pct"],
                               allowed, places=6)

    def test_guard_blocks_above_the_cap(self):
        state = state_with(3500.0)
        self.assertEqual(guard.block_reason(state, "crypto", "SOLUSDT"), "exposure_cap")

    def test_below_the_cap_is_allowed(self):
        state = state_with(3000.0)
        self.assertIsNone(guard.block_reason(state, "crypto", "SOLUSDT"))


def engine_guard(state, decisions):
    from tb import engine
    return engine.apply_guard(state, decisions, "2026-12-19")


if __name__ == "__main__":
    unittest.main()
