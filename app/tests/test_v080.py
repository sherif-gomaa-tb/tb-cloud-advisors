import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tb import advisors, broker, config, model, model_advisors, panel  # noqa: E402
from tb.model_advisors import model_expert_batch  # noqa: E402
from tests.test_engine import snapshot_for  # noqa: E402

SYMS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT", "ADAUSDT"]


def snap():
    return snapshot_for({s: [100 + i * 0.5 for i in range(130)] for s in SYMS})


def directional(symbols, stance=0.6):
    return {"advisor": "x", "opinions": [
        {"symbol": s, "stance": stance, "confidence": 0.7, "evidence": ["RSI 61", "فوق المتوسط 20 بنسبة 3%"],
         "levels": "100-120", "invalidation": "إغلاق تحت 98", "change_mind": "كسر المتوسط",
         "reason": "اتجاه صاعد واضح من الأرقام", "abstain": False} for s in symbols]}


class Fake:
    def __init__(self, items):
        self.items = list(items)
        self.calls = 0

    def complete_json(self, system, user):
        self.calls += 1
        item = self.items.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class TestRoster(unittest.TestCase):
    def test_ten_experts_plus_market_experts_plus_three_gates(self):
        ids = [a for a, _ in config.ADVISORS]
        # v0.8.1: عشرة خبراء رقمية + خبير البورصة المصرية + خبير الأسهم العالمية + ثلاثة ضوابط
        self.assertEqual(len(ids), 15)
        self.assertIn("egx", ids)
        self.assertIn("global", ids)
        self.assertEqual(set(config.MODEL["default_advisors"]), set(ids[:10]))
        for gate in ("risk", "discipline", "reviewer"):
            self.assertIn(gate, ids)
            self.assertNotIn(gate, model_advisors.REMITS)

    def test_rules_fallback_has_stock_advisors(self):
        ops = advisors.collect_opinions(snap(), broker.new_state("2026-12-04"))
        self.assertIn("egx", ops)
        self.assertIn("global", ops)
        # لا بيانات أسهم في هذه اللقطة، فيمتنع الخبيران بدل التخمين
        self.assertTrue(all(not opinion.active for opinion in ops["egx"]))
        self.assertTrue(all(not opinion.active for opinion in ops["global"]))


class TestBatch(unittest.TestCase):
    def test_one_call_covers_all_symbols(self):
        # v0.8.2: الخبير يغطي كل عملات السوق، والرموز التي لا بيانات لها تمتنع بلا استدعاء.
        c = Fake([directional(SYMS)])
        ops, caut, sts = model_expert_batch(c, "trend", snap(), {})
        self.assertEqual(c.calls, 1)
        self.assertEqual({o.symbol for o in ops}, set(model_advisors.ADVISOR_SYMBOLS["trend"]))
        active = {o.symbol for o in ops if o.active}
        self.assertEqual(active, set(SYMS))
        self.assertTrue(all(s["ok"] for s in sts if s.get("symbol") in SYMS))

    def test_ten_experts_ten_calls_per_cycle(self):
        c = Fake([directional(model_advisors.ADVISOR_SYMBOLS[a]) if a not in model_advisors.CAUTION_ADVISORS
                  else {"cautions": [{"symbol": s, "caution": 0.4, "evidence": ["ATR 3%", "RSI 70"], "reason": "تمدد"}
                                     for s in SYMS]}
                  for a in config.MODEL["default_advisors"]])
        state = broker.new_state("2026-12-04")
        ops, sts = model_advisors.model_opinions(c, snap(), state, list(config.MODEL["default_advisors"]))
        self.assertEqual(c.calls, 10)
        self.assertNotIn("risk_expert", ops)
        self.assertNotIn("skeptic", ops)
        self.assertEqual(len(ops), 8)
        self.assertIn("BTCUSDT", state["caution"]["by_symbol"])

    def test_missing_evidence_symbol_is_neutral_not_vote(self):
        bad = directional(["BTCUSDT", "ETHUSDT"])
        bad["opinions"][0]["evidence"] = ["لا رقم"]
        # v0.9.1: الرمز الذي غاب أو رُفض رأيه يُسأل عنه مرة ثانية في مكالمة أصغر؛
        # فإن غاب مجدداً يبقى محايداً ولا يُحتسب صوتاً.
        c = Fake([bad, directional(["ETHUSDT"])])
        ops, _, sts = model_advisors.model_expert_batch(c, "trend", snap(), {})
        self.assertEqual(c.calls, 2)
        by = {o.symbol: o for o in ops}
        self.assertFalse(by["BTCUSDT"].active)
        self.assertTrue(by["ETHUSDT"].active)
        self.assertFalse(by["SOLUSDT"].active)   # لم يرد الخبير عليه في المكالمتين

    def test_total_failure_retries_once_then_neutral(self):
        c = Fake([model.ModelError("x"), model.ModelError("y")])
        ops, caut, sts = model_advisors.model_expert_batch(c, "meanrev", snap(), {})
        self.assertEqual(c.calls, 2)
        self.assertTrue(all(not o.active for o in ops))
        self.assertEqual(caut, {})

    def test_rate_limit_does_not_retry(self):
        c = Fake([model.RateLimitError("429")])
        ops, _, _ = model_advisors.model_expert_batch(c, "meanrev", snap(), {})
        self.assertEqual(c.calls, 1)
        self.assertTrue(all(not o.active for o in ops))


class TestCaution(unittest.TestCase):
    def test_only_reduces_never_increases_or_blocks(self):
        s = {"caution": {"date": "2026-12-04", "by_symbol": {"BTCUSDT": {"a": {"caution": 1.0}, "b": {"caution": 0.2}}}}}
        n, note = panel._apply_caution(s, "BTCUSDT", 1000.0, "2026-12-04")
        self.assertEqual(n, 500.0)
        self.assertTrue(note)
        s["caution"]["by_symbol"]["BTCUSDT"]["a"]["caution"] = 5   # قيمة شاذة تقص عند 1
        self.assertEqual(panel._apply_caution(s, "BTCUSDT", 1000.0, "2026-12-04")[0], 500.0)
        s["caution"]["by_symbol"]["BTCUSDT"]["a"]["caution"] = -3
        self.assertLessEqual(panel._apply_caution(s, "BTCUSDT", 1000.0, "2026-12-04")[0], 1000.0)

    def test_stale_or_missing_caution_changes_nothing(self):
        s = {"caution": {"date": "2026-12-03", "by_symbol": {"BTCUSDT": {"a": {"caution": 1.0}}}}}
        self.assertEqual(panel._apply_caution(s, "BTCUSDT", 1000.0, "2026-12-04")[0], 1000.0)
        self.assertEqual(panel._apply_caution({}, "BTCUSDT", 1000.0, "2026-12-04")[0], 1000.0)


if __name__ == "__main__":
    unittest.main()
