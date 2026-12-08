"""v0.8.8: تباعد أوسع بين نداءات المستشارين وبقاء أطول بعد 429 يحترم Retry-After.

8 ديسمبر 2026: دورة 07:00Z فشل فيها 262 من 332 خانة مزود بـ 429 (78.9%)، وصمت
الخبراء العشرة كلهم. هذه الاختبارات تحمي الصيانة التي أقرّها شريف عبر Main:
تباعد + هامش عشوائي، وبقاء يحترم مهلة المزود. لا تغيير في أي قرار أو حجم أو وقف.
"""

import io
import sys
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tb import config, model  # noqa: E402
from tests.test_model import make_client  # noqa: E402

OK = {"advisor": "technical", "stance": 0.4, "confidence": 0.6, "reason": "اتجاه صاعد واضح على اليومي"}


class TestRetryAfter(unittest.TestCase):
    def setUp(self):
        self._saved = {k: config.MODEL.get(k) for k in
                       ("min_call_interval_seconds", "min_call_interval_jitter_seconds",
                        "rate_limit_retries", "rate_limit_backoff_seconds",
                        "rate_limit_max_wait_seconds")}
        config.MODEL["min_call_interval_seconds"] = 0
        config.MODEL["min_call_interval_jitter_seconds"] = 0
        config.MODEL["rate_limit_retries"] = 2
        config.MODEL["rate_limit_backoff_seconds"] = 40.0
        config.MODEL["rate_limit_max_wait_seconds"] = 150.0

    def tearDown(self):
        for k, v in self._saved.items():
            config.MODEL[k] = v

    def test_parse_retry_after_seconds(self):
        self.assertEqual(model._parse_retry_after("120"), 120.0)
        self.assertEqual(model._parse_retry_after(" 7 "), 7.0)
        self.assertEqual(model._parse_retry_after("-5"), 0.0)
        self.assertIsNone(model._parse_retry_after(None))
        self.assertIsNone(model._parse_retry_after("not-a-number"))

    def test_parse_retry_after_http_date(self):
        # تاريخ HTTP بصيغة GMT يُترجم إلى ثوانٍ موجبة
        self.assertGreater(model._parse_retry_after("Wed, 21 Oct 2037 07:28:00 GMT"), 60.0)

    def test_header_is_read_from_http_429(self):
        original = urllib.request.urlopen
        err = urllib.error.HTTPError("https://example.invalid/v1", 429, "Too Many",
                                     {"Retry-After": "90"}, io.BytesIO(b""))
        urllib.request.urlopen = lambda *a, **k: (_ for _ in ()).throw(err)
        try:
            with self.assertRaises(model.RateLimitError) as ctx:
                model._http_transport("https://example.invalid/v1", {}, {}, 45)
        finally:
            urllib.request.urlopen = original
        self.assertEqual(ctx.exception.retry_after, 90.0)

    def test_retry_after_longer_than_backoff_is_honoured(self):
        client, transport = make_client([model.RateLimitError("429", retry_after=90.0), OK])
        sleeps = []
        client._sleep = lambda seconds: sleeps.append(seconds)
        out = client.complete_json("sys", "user")
        self.assertEqual(out["stance"], 0.4)
        self.assertIn(90.0, sleeps)          # مهلة المزود تغلبت على 40 ثانية
        self.assertEqual(len(transport.calls), 2)

    def test_retry_after_is_capped(self):
        client, transport = make_client([model.RateLimitError("429", retry_after=3600.0), OK])
        sleeps = []
        client._sleep = lambda seconds: sleeps.append(seconds)
        client.complete_json("sys", "user")
        self.assertEqual(max(sleeps), 150.0)  # السقف، لا ساعة كاملة

    def test_backoff_still_escalates_without_header(self):
        client, transport = make_client([model.RateLimitError("429"), model.RateLimitError("429"), OK])
        sleeps = []
        client._sleep = lambda seconds: sleeps.append(seconds)
        client.complete_json("sys", "user")
        self.assertEqual(sleeps, [40.0, 80.0])
        self.assertFalse(client.rate_limited)


class TestJitter(unittest.TestCase):
    def setUp(self):
        self._saved = {k: config.MODEL.get(k) for k in
                       ("min_call_interval_seconds", "min_call_interval_jitter_seconds")}
        config.MODEL["min_call_interval_seconds"] = 5.0
        config.MODEL["min_call_interval_jitter_seconds"] = 1.5

    def tearDown(self):
        for k, v in self._saved.items():
            config.MODEL[k] = v

    def test_pacing_stays_inside_the_band(self):
        import random
        client, transport = make_client([OK, OK, OK])
        client._random = random.Random(7)
        sleeps = []
        client._sleep = lambda seconds: sleeps.append(seconds)
        for _ in range(3):
            client.complete_json("sys", "user")
        gaps = [s for s in sleeps if s > 0]
        self.assertTrue(gaps)
        for gap in gaps:
            self.assertLessEqual(gap, 5.0 + 1.5)

    def test_zero_interval_does_not_pace(self):
        config.MODEL["min_call_interval_seconds"] = 0
        client, transport = make_client([OK])
        sleeps = []
        client._sleep = lambda seconds: sleeps.append(seconds)
        client.complete_json("sys", "user")
        self.assertEqual(sleeps, [])

    def test_jitter_actually_varies(self):
        import random

        class Clock:
            def __init__(self):
                self.t = 0.0

            def monotonic(self):
                return self.t

            def sleep(self, seconds):
                self.t += max(0.0, float(seconds))

        clock = Clock()
        original_time = model.time
        model.time = clock
        try:
            client, transport = make_client([OK] * 6)
            client._random = random.Random(11)
            targets = []
            for _ in range(6):
                before = client._last_call_at
                client._pace()
                targets.append(round(client._last_call_at - before, 3))
        finally:
            model.time = original_time
        for target in targets:
            self.assertGreaterEqual(target, 5.0)
            self.assertLessEqual(target, 6.5)
        self.assertGreater(len(set(targets)), 1)  # ليست كلها نفس الرقم


if __name__ == "__main__":
    unittest.main()
