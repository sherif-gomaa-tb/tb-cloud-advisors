"""اختبارات حارس الكتب - المواصفة المعدلة (6 ديسمبر 2026): لا سقف أسماء، تكبير اتجاهي."""

import unittest
from unittest import mock

from tb import guard


def _state(cr=4018.81, cash=3528.39, pos=None):
    return {"markets": {"crypto": {"equity": cr, "cash": cash},
                        "global": {"equity": 5988.75, "cash": 5399.4},
                        "egx": {"equity": 100000.0, "cash": 100000.0}},
            "positions": pos or []}


def _pos(sym, n, book="crypto", side="long"):
    return {"symbol": sym, "market": book, "notional": n, "qty": 1.0, "entry": 1.0, "side": side}


def test_latch_on_breach_and_no_auto_clear():
    s = _state(cr=3400.0)
    guard.latch(s, "2026-12-10")
    assert "crypto" in guard.halted(s)
    s["markets"]["crypto"]["equity"] = 4100.0
    guard.latch(s, "2026-12-11")
    assert "crypto" in guard.halted(s)


def test_resume_only_manually():
    s = _state(cr=3400.0)
    guard.latch(s, "2026-12-10")
    assert guard.resume(s, "crypto") is not None
    assert "crypto" not in guard.halted(s)


def test_no_name_cap_at_nineteen_positions():
    s = _state(pos=[_pos("A%d" % i, 150.0) for i in range(19)])
    assert guard.block_reason(s, "crypto", "NEW") != "name_cap"


def test_exposure_cap_blocks_at_85pct():
    s = _state(pos=[_pos("A", 3416.0)])
    assert guard.block_reason(s, "crypto", "NEW") == "exposure_cap"


def test_size_12pct_when_room_allows():
    assert abs(guard.size_for(_state(), "crypto", "BUY") - 4018.81 * 0.12) < 0.01


def test_size_respects_room_and_floor():
    s = _state(pos=[_pos("A", 3300.0)])            # room = 115.99
    assert abs(guard.size_for(s, "crypto", "BUY") - (4018.81 * 0.85 - 3300.0)) < 0.01
    s2 = _state(pos=[_pos("A", 3215.0)])           # room = 200.99 > floor 200.94
    assert abs(guard.size_for(s2, "crypto", "BUY") - 200.94) < 1.0


def test_sell_short_allowed_only_crypto():
    assert guard.size_for(_state(), "crypto", "SELL") > 0
    assert guard.size_for(_state(), "global", "SELL") == 0


def test_upsize_is_direction_aware():
    s = _state(pos=[_pos("BTC", 200.0, side="short"), _pos("ADA", 200.0, side="long")])
    assert guard.upsize_for(s, "crypto", "BTC", "SELL") > 0      # SELL يوافق short
    assert guard.upsize_for(s, "crypto", "BTC", "BUY") == 0      # BUY على short = خروج
    assert guard.upsize_for(s, "crypto", "ADA", "BUY") > 0
    assert guard.upsize_for(s, "crypto", "ADA", "SELL") == 0


def test_controller_clamp():
    assert abs(guard.clamp(9999.0, _state(), "crypto") - 4018.81 * 0.12) < 0.01


def test_block_log_records_reason():
    s = _state(pos=[_pos("A", 3416.0)])
    guard.log_block(s, "2026-12-10", "crypto", "NEW", guard.block_reason(s, "crypto", "NEW"))
    assert s["block_log"][-1]["reason"] == "exposure_cap"


def test_batch_of_entries_cannot_pass_a_stale_room():
    """12 كانت تمر معاً لأن كل قرار يرى نفس التعرض القديم. الآن التعرض يتراكم داخل الدورة."""
    from types import SimpleNamespace
    from tb import engine
    s = _state(pos=[_pos("OLD", 2324.0)])
    decisions = [SimpleNamespace(action="SELL", market="crypto", symbol="C%d" % i, notional=150.0,
                                 reason="", net_score=-0.5) for i in range(12)]
    engine.apply_guard(s, decisions, "2026-12-06")
    taken = sum(d.notional for d in decisions if d.action != "HOLD")
    assert 2324.0 + taken <= 4018.81 * 0.85 + 0.01
    assert any(d.action == "HOLD" for d in decisions)


def test_pending_counts_in_exposure_and_block():
    s = _state(pos=[_pos("A", 3000.0)])
    assert guard.exposure(s, "crypto", {"crypto": 400.0}) == 3400.0
    assert guard.block_reason(s, "crypto", "NEW", {"crypto": 416.0}) == "exposure_cap"



# ---- سقف الاتجاه الواحد (6 ديسمبر 2026، بموافقة شريف) ----
import unittest


def _split(shorts_n, longs_n):
    pos = [_pos("S%d" % i, shorts_n, side="short") for i in range(19)]
    pos += [_pos("L%d" % i, longs_n, side="long") for i in range(3)]
    return pos


class OneSideCapTest(unittest.TestCase):
    def test_blocks_short_that_breaks_sixty(self):
        # 19 قصير مقابل 3 طويل، كل مركز 100 دولار: القصير 1900 من 2200 = 86%
        s = _state(pos=_split(100.0, 100.0))
        reason, info = guard.one_side_check(s, "crypto", "SELL", 200.0)
        self.assertEqual(reason, "one_side_cap")
        self.assertEqual(info["side"], "short")
        self.assertGreater(info["side_pct"], 60.0)
        self.assertEqual(info["cap_pct"], 60.0)
        self.assertAlmostEqual(info["side_pct"] + info["other_pct"], 100.0, places=1)

    def test_allows_opposite_side_entry(self):
        s = _state(pos=_split(100.0, 100.0))
        reason, _ = guard.one_side_check(s, "crypto", "BUY", 200.0)
        self.assertIsNone(reason)

    def test_counts_entries_accepted_in_the_same_cycle(self):
        s = _state(pos=[_pos("L0", 500.0), _pos("L1", 500.0)])
        reason, info = guard.one_side_check(s, "crypto", "SELL", 600.0,
                                           {("crypto", "short"): 1000.0})
        self.assertEqual(reason, "one_side_cap")
        self.assertGreater(info["side_pct"], 60.0)

    def test_does_not_apply_to_other_books(self):
        s = _state(pos=[_pos("E%d" % i, 5000.0, book="egx", side="long") for i in range(19)])
        reason, _ = guard.one_side_check(s, "egx", "BUY", 5000.0)
        self.assertIsNone(reason)

    def test_never_touches_open_positions(self):
        s = _state(pos=_split(100.0, 100.0))
        before = [dict(p) for p in s["positions"]]
        guard.one_side_check(s, "crypto", "SELL", 500.0)
        self.assertEqual(s["positions"], before)

    def test_engine_blocks_one_side_and_logs_both_percentages(self):
        from tb import engine

        class D:
            def __init__(self, symbol, action, notional):
                self.symbol, self.market, self.action = symbol, "crypto", action
                self.notional, self.reason, self.score = notional, "", -0.4

        s = _state(pos=_split(100.0, 100.0))
        decisions = [D("S99", "SELL", 200.0), D("L99", "BUY", 200.0)]
        # 9 ديسمبر 2026: إيقاف الدخول في الكريبتو يسبق سقف الاتجاه، فنتحقق من السقف
        # نفسه وهو مرفوع مؤقتاً في هذا الاختبار (السلوك مُبقى للرجوع بكلمة واحدة).
        saved = guard.ENTRY_PAUSED
        guard.ENTRY_PAUSED = {}
        try:
            blocked = engine.apply_guard(s, decisions, "2026-12-06")
        finally:
            guard.ENTRY_PAUSED = saved
        self.assertTrue(any(b["reason"] == "one_side_cap" for b in blocked))
        self.assertEqual(decisions[0].action, "HOLD")
        self.assertNotEqual(decisions[1].action, "HOLD")
        logged = [e for e in s["block_log"] if e.get("reason") == "one_side_cap"]
        self.assertTrue(logged and "side_pct" in logged[-1] and "other_pct" in logged[-1])
        self.assertEqual(len(s["positions"]), 22)


class EntryPausedTest(unittest.TestCase):
    """9 ديسمبر 2026 (شريف عبر Main): إيقاف الدخول في كتاب الكريبتو فقط.

    10 ديسمبر 12:04 م: رُفع الإيقاف عن الكريبتو بموافقة شريف حتى يعمل سقف صفقات
    trend. الاختبارات دي بتشغّل المفتاح بنفسها، فتختبر الميكانيزم لا قيمة الإعداد
    الحالية، وتفضل صالحة لو رجع الإيقاف في أي وقت."""

    PAUSED = {"crypto": "اختبار"}

    class D:
        def __init__(self, symbol, action, notional, market="crypto"):
            self.symbol, self.market, self.action = symbol, market, action
            self.notional, self.reason, self.score = notional, "", -0.4

    def test_crypto_entries_blocked_egx_untouched(self):
        from tb import engine
        s = _state()
        decisions = [self.D("BTCUSDT", "BUY", 100.0),
                     self.D("COMI.CA", "BUY", 5000.0, market="egx")]
        with mock.patch.object(guard, "ENTRY_PAUSED", self.PAUSED):
            blocked = engine.apply_guard(s, decisions, "2026-12-09")
        self.assertEqual(decisions[0].action, "HOLD")
        self.assertEqual(decisions[0].notional, 0.0)
        self.assertNotEqual(decisions[1].action, "HOLD")
        self.assertTrue(any(b["reason"] == "entries_paused" and b["book"] == "crypto"
                            for b in blocked))
        self.assertTrue(any(e.get("reason") == "entries_paused"
                            for e in s["block_log"]))

    def test_pause_never_touches_open_positions(self):
        from tb import engine
        s = _state(pos=[_pos("ETHUSDT", 200.0, side="short")])
        before = [dict(p) for p in s["positions"]]
        with mock.patch.object(guard, "ENTRY_PAUSED", self.PAUSED):
            engine.apply_guard(s, [self.D("SOLUSDT", "BUY", 100.0)], "2026-12-09")
        self.assertEqual(s["positions"], before)

    def test_pause_does_not_block_stop_exits(self):
        # الخروج يتم في الخطوة 1 قبل الحارس؛ الحارس لا يلمس المركز المفتوح.
        s = _state(pos=[_pos("ETHUSDT", 200.0, side="short")])
        self.assertEqual(len(guard.open_positions(s, "crypto")), 1)
        with mock.patch.object(guard, "ENTRY_PAUSED", self.PAUSED):
            guard.block_reason(s, "crypto", "SOLUSDT")
        self.assertEqual(len(guard.open_positions(s, "crypto")), 1)

    def test_revert_by_clearing_the_flag(self):
        old = guard.ENTRY_PAUSED
        try:
            guard.ENTRY_PAUSED = {}
            s = _state()
            self.assertIsNone(guard.block_reason(s, "crypto", "BTCUSDT"))
        finally:
            guard.ENTRY_PAUSED = old
