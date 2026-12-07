"""اختبارات بديل OKX لبيانات التمركز: باينانس ترجع 451 من سيرفرات GitHub الأمريكية.

التمركز لازم يفضل شغال: تمويل وفائدة مفتوحة ونسبة شراء/بيع لكل رمز، من مصدر
عام بلا مفاتيح. لو باينانس ردت 451 أو أي فشل، OKX هي البديل.
"""

import unittest
from unittest import mock

from tb import data, positioning


OKX_FUNDING = {"code": "0", "data": [{"fundingRate": "0.0001", "instId": "BTC-USDT-SWAP"}]}
OKX_OI = {"code": "0", "data": [{"oi": "1000", "oiCcy": "12.5", "instId": "BTC-USDT-SWAP"}]}
OKX_LSR = {"code": "0", "data": [["1796659200000", "2.05"], ["1796572800000", "2.18"]]}
FNG = {"data": [{"value": "6", "value_classification": "Extreme Fear"}]}
BINANCE_FUNDING = [{"fundingRate": "0.0003"}]
BINANCE_OI = {"openInterest": "2500"}
BINANCE_LSR = [{"longShortRatio": "1.75"}]


class FakeHTTP(object):
    """يقلّد data._http_json: باينانس ترمي 451، وOKX ترد حسب okx_metrics."""

    def __init__(self, binance_ok=False, okx_metrics=("funding", "oi", "lsr"), fng_ok=True):
        self.binance_ok = binance_ok
        self.okx_metrics = set(okx_metrics)
        self.fng_ok = fng_ok
        self.calls = 0

    def __call__(self, url, timeout=20):
        self.calls += 1
        if "fapi.binance.com" in url:
            if not self.binance_ok:
                raise data.DataError("HTTP 451")
            if "fundingRate" in url:
                return BINANCE_FUNDING
            if "openInterest" in url:
                return BINANCE_OI
            return BINANCE_LSR
        if "okx.com" in url:
            if "funding-rate" in url:
                if "funding" not in self.okx_metrics:
                    raise data.DataError("HTTP 500")
                return OKX_FUNDING
            if "open-interest" in url:
                if "oi" not in self.okx_metrics:
                    raise data.DataError("HTTP 500")
                return OKX_OI
            if "long-short-account-ratio" in url:
                if "lsr" not in self.okx_metrics:
                    raise data.DataError("HTTP 500")
                return OKX_LSR
            raise data.DataError("مسار OKX غير معروف")
        if not self.fng_ok:
            raise data.DataError("HTTP 503")
        return FNG


class TestPositioningFallback(unittest.TestCase):
    def test_okx_fills_all_metrics_when_binance_451(self):
        with mock.patch.object(positioning.data, "_http_json", FakeHTTP()):
            doc = positioning.fetch_live()
        self.assertEqual(sorted(doc["symbols"]), ["BTCUSDT", "ETHUSDT", "SOLUSDT"])
        for entry in doc["symbols"].values():
            self.assertAlmostEqual(entry["funding_rate"], 0.0001)
            self.assertAlmostEqual(entry["open_interest"], 12.5)
            self.assertAlmostEqual(entry["long_short_ratio"], 2.05)
            self.assertEqual(entry["sources"],
                             {"funding_rate": "okx", "open_interest": "okx", "long_short_ratio": "okx"})
        self.assertEqual(doc["providers"], {"okx": 9})
        self.assertEqual(doc["fear_greed"]["value"], 6)

    def test_binance_preferred_when_reachable(self):
        with mock.patch.object(positioning.data, "_http_json", FakeHTTP(binance_ok=True)):
            doc = positioning.fetch_live()
        self.assertEqual(doc["providers"], {"binance": 9})
        for entry in doc["symbols"].values():
            self.assertAlmostEqual(entry["funding_rate"], 0.0003)
            self.assertAlmostEqual(entry["open_interest"], 2500.0)
            self.assertAlmostEqual(entry["long_short_ratio"], 1.75)

    def test_partial_metric_failure_keeps_the_rest(self):
        with mock.patch.object(positioning.data, "_http_json", FakeHTTP(okx_metrics=("funding",))):
            doc = positioning.fetch_live()
        entry = doc["symbols"]["BTCUSDT"]
        self.assertAlmostEqual(entry["funding_rate"], 0.0001)
        self.assertNotIn("open_interest", entry)
        self.assertNotIn("long_short_ratio", entry)
        self.assertTrue(doc["errors"])
        self.assertEqual(doc["providers"], {"okx": 3})

    def test_total_failure_still_raises(self):
        with mock.patch.object(positioning.data, "_http_json", FakeHTTP(okx_metrics=(), fng_ok=False)):
            with self.assertRaises(data.DataError):
                positioning.fetch_live()

    def test_empty_symbols_says_so_instead_of_passing_silently(self):
        # الحالة اللي خبّت العطل: الخوف والطمع شغال والتمركز فاضي، والدورة تفضل ناجحة
        with mock.patch.object(positioning.data, "_http_json", FakeHTTP(okx_metrics=())):
            doc = positioning.fetch_live()
        self.assertEqual(doc["symbols"], {})
        text = "\n".join(positioning.summary_lines(doc))
        self.assertIn("غير متاحة اليوم", text)

    def test_summary_names_okx_as_the_source(self):
        with mock.patch.object(positioning.data, "_http_json", FakeHTTP()):
            doc = positioning.fetch_live()
        text = "\n".join(positioning.summary_lines(doc))
        self.assertIn("OKX", text)
        self.assertIn("2.05", text)
        self.assertIn("خوف شديد", text)

    def test_empty_cache_does_not_block_a_new_fetch(self):
        import tempfile
        from datetime import datetime, timezone
        from pathlib import Path as _Path
        from tb import config
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        old_dir = config.STATE_DIR
        config.STATE_DIR = _Path(tmp.name)
        self.addCleanup(lambda: setattr(config, "STATE_DIR", old_dir))
        positioning.save_cache({"fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                "symbols": {}, "fear_greed": {"value": 6, "label_en": "Extreme Fear"}})
        with mock.patch.object(positioning.data, "_http_json", FakeHTTP()) as fake:
            doc = positioning.get()
        self.assertGreater(fake.calls, 0)
        self.assertFalse(doc.get("from_cache"))
        self.assertEqual(doc["providers"], {"okx": 9})

    def test_symbol_mapping_to_okx_instruments(self):
        self.assertEqual(positioning._okx_inst("BTCUSDT"), "BTC-USDT-SWAP")
        self.assertEqual(positioning._okx_ccy("SOLUSDT"), "SOL")


if __name__ == "__main__":
    unittest.main()
