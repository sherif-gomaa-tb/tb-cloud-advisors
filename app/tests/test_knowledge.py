import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tb import knowledge  # noqa: E402


class TestKnowledge(unittest.TestCase):
    def setUp(self):
        self.old = os.environ.get("TB_KNOWLEDGE")
        os.environ.pop("TB_KNOWLEDGE", None)

    def tearDown(self):
        if self.old is None:
            os.environ.pop("TB_KNOWLEDGE", None)
        else:
            os.environ["TB_KNOWLEDGE"] = self.old

    def test_library_has_notes(self):
        status = knowledge.library_status()
        self.assertTrue(status["enabled"])
        self.assertGreaterEqual(status["count"], 10)

    def test_every_note_has_source_line(self):
        for name in knowledge.library_status()["files"]:
            text = (knowledge.KNOWLEDGE_DIR / name).read_text(encoding="utf-8")
            self.assertIn("المصدر:", text, name)

    def test_notes_for_known_advisor(self):
        text = knowledge.notes_for("technical")
        self.assertTrue(text)
        self.assertLessEqual(len(text), knowledge.MAX_CHARS)
        self.assertIn("المصدر:", text)

    def test_notes_for_unknown_advisor_empty(self):
        self.assertEqual(knowledge.notes_for("risk"), "")
        self.assertEqual(knowledge.notes_for("nonexistent"), "")

    def test_off_switch(self):
        os.environ["TB_KNOWLEDGE"] = "off"
        self.assertFalse(knowledge.enabled())
        self.assertEqual(knowledge.notes_for("technical"), "")
        self.assertFalse(knowledge.library_status()["enabled"])

    def test_all_mapped_files_exist(self):
        for advisor_id, names in knowledge.ADVISOR_NOTES.items():
            for name in names:
                self.assertTrue((knowledge.KNOWLEDGE_DIR / name).is_file(),
                                "%s -> %s" % (advisor_id, name))

    def test_prompt_wiring_includes_notes(self):
        from tb import model_advisors, model
        captured = {}

        class FakeClient(model.ModelClient):
            def __init__(self):
                pass

            def complete_json(self, system_prompt, user_prompt):
                captured["prompt"] = user_prompt
                return {"symbol": "BTCUSDT", "stance": 0.5, "confidence": 0.5, "reason": "x"}

        history = [{"date": "2026-11-%02d" % (i + 1), "close": 59000.0 + i * 40}
                   for i in range(28)] + [{"date": "2026-12-01", "close": 60100.0},
                                          {"date": "2026-12-02", "close": 60200.0}]
        snapshot = {"symbols": {"BTCUSDT": {
            "history": history,
            "price": 60200.0, "prev_close": 60100.0, "source": "test"}}}
        opinion, status = model_advisors.model_opinion(FakeClient(), "crypto_majors", "BTCUSDT", snapshot)
        self.assertIn("مكتبة المعرفة", captured["prompt"])
        self.assertIn("خصوصية العملات الرقمية", captured["prompt"])

    def test_prompt_wiring_respects_off(self):
        from tb import model_advisors, model
        os.environ["TB_KNOWLEDGE"] = "off"
        captured = {}

        class FakeClient(model.ModelClient):
            def __init__(self):
                pass

            def complete_json(self, system_prompt, user_prompt):
                captured["prompt"] = user_prompt
                return {"symbol": "BTCUSDT", "stance": 0.5, "confidence": 0.5, "reason": "x"}

        history = [{"date": "2026-11-%02d" % (i + 1), "close": 59000.0 + i * 40}
                   for i in range(28)] + [{"date": "2026-12-01", "close": 60100.0},
                                          {"date": "2026-12-02", "close": 60200.0}]
        snapshot = {"symbols": {"BTCUSDT": {
            "history": history,
            "price": 60200.0, "prev_close": 60100.0, "source": "test"}}}
        model_advisors.model_opinion(FakeClient(), "crypto_majors", "BTCUSDT", snapshot)
        self.assertNotIn("مكتبة المعرفة", captured["prompt"])


if __name__ == "__main__":
    unittest.main()
