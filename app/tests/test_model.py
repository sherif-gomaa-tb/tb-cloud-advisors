"""اختبارات طبقة النموذج بمزود وهمي (بدون أي اتصال شبكي أو استدعاء مدفوع)."""

import json
import sys
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tb import broker, config, controller, engine, model, model_advisors, report  # noqa: E402


class TransportFailureTests(unittest.TestCase):
    """v0.8.7: مهلة الشبكة لا تسقط الدورة كلها. 17 ديسمبر 2026: صارت عابرة وتُعاد قبل الاستسلام."""

    def _with_urlopen(self, exc):
        original = urllib.request.urlopen
        urllib.request.urlopen = lambda *a, **k: (_ for _ in ()).throw(exc)
        try:
            model._http_transport("https://example.invalid/v1", {}, {}, 45)
        finally:
            urllib.request.urlopen = original

    def test_transport_timeout_raises_model_error(self):
        with self.assertRaises(model.ModelError):
            self._with_urlopen(TimeoutError("The read operation timed out"))

    def test_client_retries_transport_timeout_then_raises(self):
        # 17 ديسمبر 2026 (شريف عبر Main): المهلة تُعاد حتى نفاد المحاولات، ثم ترفع ModelError.
        attempts = 1 + int(config.MODEL.get("rate_limit_retries") or 0)
        client, transport = make_client([TimeoutError("The read operation timed out")] * attempts)
        with self.assertRaises(model.ModelError):
            client.complete_json("system", "user")
        self.assertEqual(len(transport.calls), attempts)
        self.assertTrue(client.failures)

    def test_client_recovers_after_transport_timeout(self):
        client, transport = make_client([
            TimeoutError("The read operation timed out"),
            {"advisor": "technical", "stance": 0.4, "confidence": 0.6,
             "reason": "المتوسط القصير أعلى من الطويل"},
        ])
        payload = client.complete_json("system", "user")
        self.assertAlmostEqual(payload["stance"], 0.4)
        self.assertEqual(len(transport.calls), 2)


class FakeTransport:
    """بديل الشبكة: يعيد ردوداً مُعدّة مسبقاً ويسجل كل استدعاء."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, url, headers, payload, timeout):
        self.calls.append({"url": url, "headers": dict(headers), "payload": payload})
        item = self.responses.pop(0) if self.responses else {"error": "no response"}
        if isinstance(item, Exception):
            raise item
        content = item if isinstance(item, str) else json.dumps(item, ensure_ascii=False)
        return {"choices": [{"message": {"content": content}}]}


def make_client(responses, advisors=("technical",), controller_on=False):
    cfg = model.ModelConfig(api_key="test-key", base_url="https://example.invalid/v1", model="test-model",
                            advisors=list(advisors), controller=controller_on)
    transport = FakeTransport(responses)
    return model.ModelClient(cfg, transport=transport), transport


def sample_snapshot():
    from tb import data
    return data.sample_snapshot(data.sample_length() - 1)


class TestConfiguration(unittest.TestCase):
    def test_unconfigured_does_not_call(self):
        cfg = model.ModelConfig()
        self.assertFalse(cfg.configured)
        client = model.ModelClient(cfg, transport=FakeTransport([]))
        with self.assertRaises(model.ModelError):
            client.complete_json("sys", "user")
        self.assertEqual(client.calls, 0)

    def test_from_env_reads_names_only(self):
        cfg = model.ModelConfig.from_env({
            "TB_MODEL_API_KEY": "k", "TB_MODEL_NAME": "m", "TB_MODEL_ADVISORS": "technical, global",
            "TB_MODEL_CONTROLLER": "1",
        })
        self.assertTrue(cfg.configured)
        self.assertEqual(cfg.advisors, ["technical", "global"])
        self.assertTrue(cfg.controller)

    def test_missing_name_reports_what_is_missing(self):
        cfg = model.ModelConfig.from_env({"TB_MODEL_API_KEY": "k"})
        self.assertFalse(cfg.configured)
        self.assertIn("TB_MODEL_NAME", cfg.status_ar)


class TestValidation(unittest.TestCase):
    def test_valid_opinion(self):
        payload = {"advisor": "technical", "stance": 0.6, "confidence": 0.7, "reason": "اتجاه صاعد واضح على المتوسطات"}
        stance, confidence, reason = model.validate_opinion(payload, "BTCUSDT", {"technical"})
        self.assertAlmostEqual(stance, 0.6)
        self.assertAlmostEqual(confidence, 0.7)
        self.assertIn("صاعد", reason)

    def test_abstain_payload(self):
        stance, reason = model.validate_opinion({"abstain": True, "reason": "لا تكفي البيانات"}, "X", {"technical"})
        self.assertIsNone(stance)
        self.assertEqual(reason, "لا تكفي البيانات")

    def test_out_of_range_stance_rejected(self):
        with self.assertRaises(model.ModelError):
            model.validate_opinion({"stance": 4, "confidence": 0.5, "reason": "سبب طويل بما يكفي"}, "X", {"technical"})

    def test_short_reason_rejected(self):
        with self.assertRaises(model.ModelError):
            model.validate_opinion({"stance": 0.2, "confidence": 0.5, "reason": "تم"}, "X", {"technical"})

    def test_unknown_advisor_rejected(self):
        with self.assertRaises(model.ModelError):
            model.validate_opinion({"advisor": "hacker", "stance": 0.2, "confidence": 0.5,
                                    "reason": "سبب طويل بما يكفي"}, "X", {"technical"})

    def test_decision_limits(self):
        with self.assertRaises(model.ModelError):
            model.validate_decision({"symbol": "BTCUSDT", "action": "BUY", "size_pct": 25,
                                     "stop_pct": 3, "reason": "سبب طويل بما يكفي"}, {"BTCUSDT"})
        with self.assertRaises(model.ModelError):
            model.validate_decision({"symbol": "BTCUSDT", "action": "BUY", "size_pct": 5,
                                     "stop_pct": 0.2, "reason": "سبب طويل بما يكفي"}, {"BTCUSDT"})
        with self.assertRaises(model.ModelError):
            model.validate_decision({"symbol": "DOGE", "action": "BUY", "size_pct": 5,
                                     "stop_pct": 3, "reason": "سبب طويل بما يكفي"}, {"BTCUSDT"})

    def test_decision_clean(self):
        clean = model.validate_decision({"symbol": "BTCUSDT", "action": "SELL", "size_pct": 8,
                                         "stop_pct": 3.5, "reason": "كسر الاتجاه الصاعد"}, {"BTCUSDT"})
        self.assertEqual(clean["action"], "SELL")
        self.assertAlmostEqual(clean["size_pct"], 0.08)
        self.assertAlmostEqual(clean["stop_pct"], 0.035)


class TestModelAdvisorCalls(unittest.TestCase):
    def test_opinion_used_when_valid(self):
        client, transport = make_client([{"advisor": "technical", "stance": 0.5, "confidence": 0.6,
                                          "reason": "المتوسط القصير أعلى من الطويل", "evidence": ["RSI 61", "سعر 100 فوق المتوسط 95"], "levels": "دعم 95", "invalidation": "إغلاق تحت 95", "change_mind": "كسر الدعم"}])
        opinion, status = model_advisors.model_opinion(client, "technical", "BTCUSDT", sample_snapshot())
        self.assertTrue(status.ok)
        self.assertIsNotNone(opinion)
        self.assertGreater(opinion.stance, 0)
        self.assertEqual(len(transport.calls), 1)
        self.assertIn("Authorization", transport.calls[0]["headers"])

    def test_retry_then_abstain_on_bad_json(self):
        client, transport = make_client(["هذا ليس JSON", {"stance": 9, "confidence": 1, "reason": "سبب طويل بما يكفي"}])
        opinion, status = model_advisors.model_opinion(client, "technical", "BTCUSDT", sample_snapshot())
        self.assertFalse(status.ok)
        self.assertEqual(status.attempts, 2)
        self.assertEqual(opinion.stance, 0.0)
        self.assertIn("تعذر", opinion.reason)
        self.assertEqual(len(transport.calls), 2)

    def test_recovers_on_second_attempt(self):
        client, transport = make_client(["نص غير صالح",
                                         {"advisor": "technical", "stance": -0.4, "confidence": 0.5,
                                          "reason": "كسر دعم مهم على الشارت", "evidence": ["RSI 61", "سعر 100 فوق المتوسط 95"], "levels": "دعم 95", "invalidation": "إغلاق تحت 95", "change_mind": "كسر الدعم"}])
        opinion, status = model_advisors.model_opinion(client, "technical", "BTCUSDT", sample_snapshot())
        self.assertTrue(status.ok)
        self.assertEqual(status.attempts, 2)
        self.assertLess(opinion.stance, 0)

    def test_opinion_without_evidence_rejected_then_recovers(self):
        good = {"advisor": "technical", "stance": 0.3, "confidence": 0.5, "reason": "اتجاه صاعد معتدل", "evidence": ["RSI 61", "سعر 100 فوق المتوسط 95"], "levels": "دعم 95", "invalidation": "إغلاق تحت 95", "change_mind": "كسر الدعم"}
        bad = {"advisor": "technical", "stance": 0.3, "confidence": 0.5, "reason": "اتجاه صاعد معتدل"}
        client, transport = make_client([bad, good])
        opinion, status = model_advisors.model_opinion(client, "technical", "BTCUSDT", sample_snapshot())
        self.assertTrue(status.ok)
        self.assertEqual(status.attempts, 2)
        self.assertIn("الإبطال", opinion.reason)

    def test_no_evidence_twice_falls_back_neutral(self):
        bad = {"advisor": "technical", "stance": 0.3, "confidence": 0.5, "reason": "اتجاه صاعد معتدل"}
        client, transport = make_client([bad, bad])
        opinion, status = model_advisors.model_opinion(client, "technical", "BTCUSDT", sample_snapshot())
        self.assertFalse(status.ok)
        self.assertEqual(opinion.stance, 0.0)

    def test_abstain_needs_no_evidence(self):
        client, transport = make_client([{"abstain": True, "reason": "إشارات متضاربة"}])
        opinion, status = model_advisors.model_opinion(client, "technical", "BTCUSDT", sample_snapshot())
        self.assertTrue(status.ok)
        self.assertEqual(opinion.stance, 0.0)

    def test_persona_and_checklist_in_prompt(self):
        # 19 ديسمبر 2026: كانت بتدور على كلمة «الإبطال» جوه بند موحّد في CHECKLIST،
        # والبند ده اتشال في المرحلة 4 (أ) عن قصد (قاعدة حسم لكل خبير بدل الموحدة).
        # الاختبار بقى يتحقق من اللي حلّ محلها فعلاً: قاعدة الحسم الخاصة بالخبير،
        # وشرط الإبطال في مخطط الإخراج — أقوى من الأول، مش أضعف.
        client, transport = make_client([{"abstain": True, "reason": "إشارات متضاربة"}])
        model_advisors.model_opinion(client, "macro", "BTCUSDT", sample_snapshot())
        body = str(transport.calls[0])
        self.assertIn("ماكرو", body)
        self.assertIn("قاعدة حسمك", body)
        self.assertIn("invalidation", body)

    def test_missing_data_abstains_without_calling(self):
        client, transport = make_client([{"stance": 0.5, "confidence": 0.5, "reason": "سبب طويل بما يكفي"}])
        snapshot = {"symbols": {}, "errors": []}
        opinion, status = model_advisors.model_opinion(client, "technical", "BTCUSDT", snapshot)
        self.assertFalse(status.ok)
        self.assertEqual(len(transport.calls), 0)
        self.assertEqual(opinion.stance, 0.0)


class TestControllerFallback(unittest.TestCase):
    def test_invalid_decisions_fall_back(self):
        bad = {"decisions": [{"symbol": "BTCUSDT", "action": "BUY", "size_pct": 90, "stop_pct": 1,
                              "reason": "سبب طويل بما يكفي"}]}
        client, _ = make_client([bad], advisors=("technical",), controller_on=True)
        state = broker.new_state("2026-12-01")
        snapshot = sample_snapshot()
        from tb import advisors as adv
        opinions = adv.collect_opinions(snapshot, state)
        decisions, status = controller.model_decisions(client, snapshot, state, opinions, "2026-12-01")
        self.assertIsNone(decisions)
        self.assertFalse(status["used"])
        self.assertTrue(status["rejected"])

    def test_valid_decision_used(self):
        good = {"decisions": [{"symbol": "BTCUSDT", "action": "BUY", "size_pct": 5, "stop_pct": 3,
                               "reason": "اتجاه صاعد مع اتفاق المستشارين"}]}
        client, _ = make_client([good], advisors=("technical",), controller_on=True)
        state = broker.new_state("2026-12-01")
        snapshot = sample_snapshot()
        from tb import advisors as adv
        opinions = adv.collect_opinions(snapshot, state)
        decisions, status = controller.model_decisions(client, snapshot, state, opinions, "2026-12-01")
        self.assertIsNotNone(decisions)
        self.assertTrue(status["used"])
        decision = [d for d in decisions if d.symbol == "BTCUSDT"][0]
        self.assertEqual(decision.action, "BUY")
        self.assertLessEqual(decision.notional, state["markets"]["crypto"]["equity"] * config.RISK["max_position_pct"] + 1e-6)


class TestEngineWithModel(unittest.TestCase):
    def test_report_marks_model_used(self):
        responses = [{"advisor": "technical", "stance": 0.6, "confidence": 0.7,
                      "reason": "اتجاه صاعد على المتوسطات"}] * 12
        client, transport = make_client(responses, advisors=("technical",), controller_on=False)
        snapshot = sample_snapshot()
        day = snapshot["symbols"]["BTCUSDT"]["history"][-1]["date"]
        state = broker.new_state(day)
        result = engine.run_day(snapshot, today=day, state=state, mode="demo", client=client, save=False)
        self.assertTrue(result["model_status"]["configured"])
        self.assertTrue(transport.calls)
        text = report.build_markdown(result)
        self.assertIn("حالة طبقة النموذج", text)
        self.assertIn("النموذج مهيأ", text)

    def test_report_marks_rules_only_when_unconfigured(self):
        client, transport = make_client([], advisors=())
        client.config.api_key = None
        snapshot = sample_snapshot()
        day = snapshot["symbols"]["BTCUSDT"]["history"][-1]["date"]
        state = broker.new_state(day)
        result = engine.run_day(snapshot, today=day, state=state, mode="demo", client=client, save=False)
        self.assertFalse(result["model_status"]["configured"])
        self.assertEqual(transport.calls, [])
        text = report.build_markdown(result)
        self.assertIn("غير مهيأ", text)
        self.assertIn("قواعد حتمية", text)


class TestRateLimit(unittest.TestCase):
    def setUp(self):
        self._saved = {k: config.MODEL.get(k) for k in ("min_call_interval_seconds", "rate_limit_retries", "rate_limit_backoff_seconds")}
        config.MODEL["min_call_interval_seconds"] = 0
        config.MODEL["rate_limit_backoff_seconds"] = 0

    def tearDown(self):
        for k, v in self._saved.items():
            config.MODEL[k] = v

    def test_429_stops_further_calls_and_run_falls_back_to_rules(self):
        client, transport = make_client([model.RateLimitError("429")] * 30, advisors=("technical", "egx", "global"))
        snapshot = sample_snapshot()
        day = snapshot["symbols"]["BTCUSDT"]["history"][-1]["date"]
        state = broker.new_state(day)
        result = engine.run_day(snapshot, today=day, state=state, mode="demo", client=client, save=False)
        self.assertTrue(client.rate_limited)
        # v0.8.3: محاولات محدودة (الأصل + إعادتان) ثم توقف باقي التشغيل
        self.assertEqual(len(transport.calls), 1 + int(config.MODEL["rate_limit_retries"]))
        self.assertTrue(result["decisions"])      # التشغيل اكتمل بالقواعد
        self.assertTrue(result["model_status"]["errors"])

    def test_503_is_retried_and_does_not_stop_the_run(self):
        """7 ديسمبر 2026: المزود رجّع 503 في 45 استدعاءً من 59، وكل واحد أسقط دفعة رموز كاملة.

        الآن 503 عابر: يُعاد الطلب بعد انتظار، والتشغيل يكمل."""
        saved = config.MODEL.get("transient_backoff_seconds")
        config.MODEL["transient_backoff_seconds"] = 0
        try:
            payload = {"choices": [{"message": {"content": json.dumps({"advisor": "technical", "opinions": []})}}]}
            calls = []

            def transport(url, headers, body, timeout):
                calls.append(1)
                if len(calls) == 1:
                    raise model.TransientError("المزود غير متاح مؤقتاً (HTTP 503)")
                return payload

            client = model.ModelClient(model.ModelConfig(api_key="k", model="m"), transport=transport)
            self.assertEqual(client.complete_json("s", "u"), {"advisor": "technical", "opinions": []})
            self.assertEqual(len(calls), 2)
            self.assertFalse(client.rate_limited)
            self.assertEqual(client.failures, [])
        finally:
            config.MODEL["transient_backoff_seconds"] = saved

    def test_http_503_maps_to_transient_error(self):
        import io
        import urllib.error
        import urllib.request
        original = urllib.request.urlopen

        def boom(*args, **kwargs):
            raise urllib.error.HTTPError("https://x.invalid", 503, "Unavailable", {}, io.BytesIO(b""))

        urllib.request.urlopen = boom
        try:
            with self.assertRaises(model.TransientError):
                model._http_transport("https://x.invalid", {}, {}, 1)
        finally:
            urllib.request.urlopen = original

    def test_http_429_maps_to_rate_limit_error(self):
        import io
        import urllib.error
        import urllib.request
        original = urllib.request.urlopen

        def boom(*args, **kwargs):
            raise urllib.error.HTTPError("https://x.invalid", 429, "Too Many", {}, io.BytesIO(b""))

        urllib.request.urlopen = boom
        try:
            with self.assertRaises(model.RateLimitError):
                model._http_transport("https://x.invalid", {}, {}, 1)
        finally:
            urllib.request.urlopen = original


if __name__ == "__main__":
    unittest.main()
