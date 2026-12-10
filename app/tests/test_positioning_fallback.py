"""اختبارات سلسلة مصادر بيانات التمركز: أرشيف Binance Vision أولاً ثم OKX حية.

باينانس fapi تُرجع 451 من سيرفرات GitHub الأمريكية (حجب جغرافي/ترخيصي دائم)،
فخرجت من السلسلة. المصدر الأول الآن ملفات data.binance.vision اليومية الثابتة،
وبديلها OKX العامة. الاختبارات هنا لا تلمس الشبكة: كل جلب مُقلَّد.
"""

import io
import unittest
import zipfile
from datetime import datetime, timedelta, timezone
from unittest import mock

from tb import data, positioning


METRICS_HEADER = ("create_time,symbol,sum_open_interest,sum_open_interest_value,"
                  "count_toptrader_long_short_ratio,sum_toptrader_long_short_ratio,"
                  "count_long_short_ratio,sum_taker_long_short_vol_ratio")
PREMIUM_HEADER = ("open_time,open,high,low,close,volume,close_time,quote_volume,count,"
                  "taker_buy_volume,taker_buy_quote_volume,ignore")

OKX_FUNDING = {"code": "0", "data": [{"fundingRate": "0.0001", "instId": "BTC-USDT-SWAP"}]}
OKX_OI = {"code": "0", "data": [{"oi": "1000", "oiCcy": "12.5", "instId": "BTC-USDT-SWAP"}]}
OKX_LSR = {"code": "0", "data": [["1796659200000", "2.05"], ["1796572800000", "2.18"]]}
FNG = {"data": [{"value": "6", "value_classification": "Extreme Fear"}]}


def _zip(name, text):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        bundle.writestr(name, text)
    return buffer.getvalue()


def _stamp(hours_ago=0.0):
    return (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).strftime("%Y-%m-%d %H:%M:%S")


def metrics_zip(rows, symbol="BTCUSDT"):
    body = "\n".join(",".join(str(cell) for cell in row) for row in rows)
    return _zip("%s-metrics.csv" % symbol, METRICS_HEADER + "\n" + body + "\n")


def premium_zip(rows, symbol="BTCUSDT"):
    body = "\n".join(",".join(str(cell) for cell in row) for row in rows)
    return _zip("%s-1h.csv" % symbol, PREMIUM_HEADER + "\n" + body + "\n")


def metrics_row(hours_ago=2.0, oi="109544.388", lsr="2.47562450", count_lsr="2.10690428"):
    return [_stamp(hours_ago), "BTCUSDT", oi, "5182933064.4189", lsr, "1.58232300",
            count_lsr, "2.32115500"]


def premium_row(hours_ago=2.0, close="-0.00052156"):
    opened = datetime.now(timezone.utc) - timedelta(hours=hours_ago)
    open_ms = int(opened.timestamp() * 1000)
    return [open_ms, "-0.00088788", "0.00018254", "-0.00132554", close, "0",
            open_ms + 3599999, "0", "720", "0", "0", "0"]


class FakeArchive(object):
    """يقلّد data._http_bytes: ملفات الأرشيف المضغوطة، و404 لما لم يُنشر بعد."""

    def __init__(self, metrics=None, premium=None, missing=False):
        self.metrics = metrics if metrics is not None else metrics_zip([metrics_row()])
        self.premium = premium if premium is not None else premium_zip([premium_row()])
        self.missing = missing
        self.urls = []

    def __call__(self, url, timeout=20):
        self.urls.append(url)
        if self.missing:
            raise data.DataError("المصدر رفض الطلب (HTTP 404)")
        if "premiumIndexKlines" in url:
            return self.premium
        return self.metrics


class FakeOKX(object):
    """يقلّد data._http_json لواجهات OKX ومؤشر الخوف والطمع."""

    def __init__(self, okx_ok=False, okx_metrics=("funding", "oi", "lsr"), fng_ok=True):
        self.okx_ok = okx_ok
        self.okx_metrics = set(okx_metrics)
        self.fng_ok = fng_ok
        self.calls = 0

    def __call__(self, url, timeout=20):
        self.calls += 1
        if "okx.com" in url:
            if not self.okx_ok:
                raise data.DataError("المصدر رفض الطلب (HTTP 451)")
            if "funding-rate" in url:
                if "funding" not in self.okx_metrics:
                    raise data.DataError("المصدر رفض الطلب (HTTP 500)")
                return OKX_FUNDING
            if "open-interest" in url:
                if "oi" not in self.okx_metrics:
                    raise data.DataError("المصدر رفض الطلب (HTTP 500)")
                return OKX_OI
            if "long-short-account-ratio" in url:
                if "lsr" not in self.okx_metrics:
                    raise data.DataError("المصدر رفض الطلب (HTTP 500)")
                return OKX_LSR
            raise data.DataError("مسار OKX غير معروف")
        if not self.fng_ok:
            raise data.DataError("المصدر رفض الطلب (HTTP 503)")
        return FNG


def _fetch(archive, okx):
    with mock.patch.object(positioning.data, "_http_bytes", archive), \
            mock.patch.object(positioning.data, "_http_json", okx):
        return positioning.fetch_live()


class TestPositioningSources(unittest.TestCase):
    def test_archive_fills_all_metrics_when_okx_blocked(self):
        doc = _fetch(FakeArchive(), FakeOKX(okx_ok=False))
        self.assertEqual(sorted(doc["symbols"]), ["BTCUSDT", "ETHUSDT", "SOLUSDT"])
        for entry in doc["symbols"].values():
            self.assertAlmostEqual(entry["open_interest"], 109544.388)
            self.assertAlmostEqual(entry["long_short_ratio"], 2.4756245)
            self.assertEqual(entry["sources"]["open_interest"], "binance_vision")
            self.assertEqual(entry["sources"]["long_short_ratio"], "binance_vision")
        # التمويل غاب من الأرشيف هنا؟ لا: ملف العلاوة موجود، فيُستخدم بديلاً لو غابت OKX
        self.assertEqual(doc["providers"], {"binance_vision": 9})
        self.assertEqual(doc["fear_greed"]["value"], 6)

    def test_okx_used_when_archive_is_missing(self):
        doc = _fetch(FakeArchive(missing=True), FakeOKX(okx_ok=True))
        self.assertEqual(doc["providers"], {"okx": 9})
        for entry in doc["symbols"].values():
            self.assertAlmostEqual(entry["funding_rate"], 0.0001)
            self.assertAlmostEqual(entry["open_interest"], 12.5)
            self.assertAlmostEqual(entry["long_short_ratio"], 2.05)
            self.assertEqual(entry["sources"]["funding_rate"], "okx")

    def test_archive_older_than_guard_falls_back_to_okx(self):
        old = FakeArchive(metrics=metrics_zip([metrics_row(hours_ago=30)]),
                          premium=premium_zip([premium_row(hours_ago=30)]))
        doc = _fetch(old, FakeOKX(okx_ok=True))
        self.assertEqual(doc["providers"], {"okx": 9})
        self.assertTrue(any("أقدم من 24" in line for line in doc["errors"]))

    def test_funding_comes_from_live_okx_not_the_premium_proxy(self):
        # معدل التمويل الفعلي أدق من مؤشر العلاوة، فOKX الحية أولاً للتمويل وحده.
        doc = _fetch(FakeArchive(), FakeOKX(okx_ok=True))
        for entry in doc["symbols"].values():
            self.assertAlmostEqual(entry["funding_rate"], 0.0001)
            self.assertEqual(entry["sources"]["funding_rate"], "okx")
            self.assertEqual(entry["sources"]["open_interest"], "binance_vision")

    def test_metrics_rows_are_not_time_ordered_in_the_file(self):
        # ملف metrics الحقيقي صفوفه غير مرتبة: الأحدث هو أكبر create_time لا آخر صف.
        newest, older = _stamp(1.0), _stamp(9.0)
        rows = [[newest, "BTCUSDT", "111.0", "1", "2.50", "1.5", "2.0", "2.3"],
                [older, "BTCUSDT", "999.0", "1", "1.10", "1.5", "2.0", "2.3"]]
        doc = _fetch(FakeArchive(metrics=metrics_zip(rows)), FakeOKX())
        entry = doc["symbols"]["BTCUSDT"]
        self.assertAlmostEqual(entry["open_interest"], 111.0)
        self.assertAlmostEqual(entry["long_short_ratio"], 2.50)
        self.assertEqual(entry["as_of"]["open_interest"], newest.replace(" ", "T") + "+00:00")

    def test_partial_metric_failure_keeps_the_rest(self):
        doc = _fetch(FakeArchive(missing=True), FakeOKX(okx_ok=True, okx_metrics=("funding",)))
        entry = doc["symbols"]["BTCUSDT"]
        self.assertAlmostEqual(entry["funding_rate"], 0.0001)
        self.assertNotIn("open_interest", entry)
        self.assertNotIn("long_short_ratio", entry)
        self.assertTrue(doc["errors"])
        self.assertEqual(doc["providers"], {"okx": 3})

    def test_total_failure_still_raises(self):
        with self.assertRaises(data.DataError):
            _fetch(FakeArchive(missing=True), FakeOKX(okx_ok=False, fng_ok=False))

    def test_empty_symbols_says_so_instead_of_passing_silently(self):
        # الحالة اللي خبّت العطل: الخوف والطمع شغال والتمركز فاضي، والدورة تفضل ناجحة
        doc = _fetch(FakeArchive(missing=True), FakeOKX(okx_ok=False, okx_metrics=()))
        self.assertEqual(doc["symbols"], {})
        text = "\n".join(positioning.summary_lines(doc))
        self.assertIn("غير متاحة اليوم", text)

    def test_summary_names_the_source(self):
        doc = _fetch(FakeArchive(), FakeOKX(okx_ok=True))
        text = "\n".join(positioning.summary_lines(doc))
        self.assertIn("OKX", text)
        self.assertIn("Binance Vision", text)
        self.assertIn("2.48", text)
        self.assertIn("خوف شديد", text)

    def test_empty_cache_does_not_block_a_new_fetch(self):
        import tempfile
        from pathlib import Path as _Path
        from tb import config
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        old_dir = config.STATE_DIR
        config.STATE_DIR = _Path(tmp.name)
        self.addCleanup(lambda: setattr(config, "STATE_DIR", old_dir))
        positioning.save_cache({"fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                "symbols": {}, "fear_greed": {"value": 6, "label_en": "Extreme Fear"}})
        okx = FakeOKX(okx_ok=True)
        with mock.patch.object(positioning.data, "_http_bytes", FakeArchive()), \
                mock.patch.object(positioning.data, "_http_json", okx):
            doc = positioning.get()
        self.assertGreater(okx.calls, 0)
        self.assertFalse(doc.get("from_cache"))
        self.assertEqual(doc["providers"], {"okx": 3, "binance_vision": 6})

    def test_symbol_mapping_to_okx_instruments(self):
        self.assertEqual(positioning._okx_inst("BTCUSDT"), "BTC-USDT-SWAP")
        self.assertEqual(positioning._okx_ccy("SOLUSDT"), "SOL")

    def test_archive_urls_point_at_the_daily_metrics_and_premium_files(self):
        archive = FakeArchive()
        _fetch(archive, FakeOKX())
        metrics_urls = [url for url in archive.urls if "metrics" in url]
        premium_urls = [url for url in archive.urls if "premiumIndexKlines" in url]
        self.assertTrue(metrics_urls)
        self.assertTrue(premium_urls)
        self.assertIn("data/futures/um/daily/metrics/BTCUSDT/BTCUSDT-metrics-", metrics_urls[0])
        self.assertIn("data/futures/um/daily/premiumIndexKlines/BTCUSDT/1h/BTCUSDT-1h-",
                      premium_urls[0])


if __name__ == "__main__":
    unittest.main()
