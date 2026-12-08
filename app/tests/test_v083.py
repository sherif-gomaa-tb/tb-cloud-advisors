"""v0.8.3: تنظيم معدل استدعاءات المزود — تباعد بين الطلبات وإعادة محاولة عند 429."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tb import config, model  # noqa: E402
from tests.test_model import FakeTransport, make_client  # noqa: E402


class TestPacing(unittest.TestCase):
    def setUp(self):
        self._saved = {k: config.MODEL.get(k) for k in
                       ("min_call_interval_seconds", "rate_limit_retries", "rate_limit_backoff_seconds")}
        config.MODEL["min_call_interval_seconds"] = 5.0
        config.MODEL["rate_limit_retries"] = 2
        config.MODEL["rate_limit_backoff_seconds"] = 30.0

    def tearDown(self):
        for k, v in self._saved.items():
            config.MODEL[k] = v

    def test_retry_after_429_then_success(self):
        ok = {"advisor": "technical", "stance": 0.4, "confidence": 0.6, "reason": "اتجاه صاعد واضح على اليومي"}
        client, transport = make_client([model.RateLimitError("429"), ok])
        client._sleep = lambda seconds: None
        out = client.complete_json("sys", "user")
        self.assertEqual(out["stance"], 0.4)
        self.assertEqual(len(transport.calls), 2)
        self.assertFalse(client.rate_limited)

    def test_gives_up_after_retries(self):
        # v0.8.8: التباعد صار 6 + هامش عشوائي، فنعطّل التباعد هنا حتى يبقى القياس
        # على البقاء بعد 429 وحده.
        saved_gap = config.MODEL.get("min_call_interval_seconds")
        saved_jitter = config.MODEL.get("min_call_interval_jitter_seconds")
        config.MODEL["min_call_interval_seconds"] = 0
        config.MODEL["min_call_interval_jitter_seconds"] = 0
        try:
            client, transport = make_client([model.RateLimitError("429")] * 10)
            sleeps = []
            client._sleep = lambda seconds: sleeps.append(seconds)
            with self.assertRaises(model.RateLimitError):
                client.complete_json("sys", "user")
        finally:
            config.MODEL["min_call_interval_seconds"] = saved_gap
            config.MODEL["min_call_interval_jitter_seconds"] = saved_jitter
        self.assertEqual(len(transport.calls), 3)
        self.assertTrue(client.rate_limited)
        backoffs = [x for x in sleeps if x > 6]  # نستثني انتظار التباعد القصير بين المحاولات
        self.assertEqual(backoffs, [30.0, 60.0])  # تصاعدي

    def test_paces_between_calls(self):
        ok = {"advisor": "technical", "stance": 0.2, "confidence": 0.5, "reason": "سبب كافٍ للاختبار هنا"}
        client, transport = make_client([ok, ok])
        sleeps = []
        client._sleep = lambda seconds: sleeps.append(seconds)
        client.complete_json("sys", "u1")
        client.complete_json("sys", "u2")
        self.assertTrue(any(s > 0 for s in sleeps), sleeps)
        self.assertEqual(len(transport.calls), 2)

    def test_config_declares_pacing(self):
        self.assertGreater(float(config.MODEL["min_call_interval_seconds"]), 0)
        self.assertGreaterEqual(int(config.MODEL["rate_limit_retries"]), 1)


if __name__ == "__main__":
    unittest.main()
