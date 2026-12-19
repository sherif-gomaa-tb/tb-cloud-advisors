"""مصادر بيانات السوق.

أولوية المصادر لكل رمز:
  1) ملف CSV يدوي يضعه المستخدم في data/manual/<الرمز>.csv (تاريخ،إغلاق)
  2) مصدر عام مجاني: Coinbase للعملات الرقمية، Yahoo Finance للمؤشرات
  3) بيانات العينة المحلية عند تعذر الاتصال

لا مفاتيح ولا حسابات مطلوبة. المصادر العامة قد تتوقف أو تتغير، ولذلك يعتذر
المستشار عن أي رمز بلا بيانات بدلاً من التخمين.
"""

import csv
import io
import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from . import config


class DataError(Exception):
    pass


# رموز المصادر العامة
# v0.8.2: أي رمز عملات رقمية في قائمة السوق له منتج Coinbase مطابق (BASE-USD).
# القائمة القديمة كانت مكتوبة يدوياً؛ الآن تُشتق من الإعدادات ويبقى الاستثناء الصريح ممكناً.
COINBASE_OVERRIDES = {"BTCUSDT": "BTC-USD"}
COINBASE_MAP = dict(COINBASE_OVERRIDES)
for _symbol in config.MARKETS["crypto"]["symbols"]:
    COINBASE_MAP.setdefault(_symbol, _symbol.replace("USDT", "-USD"))
YAHOO_MAP = {"^SPX": "^GSPC", "^NDX": "^NDX", "EGX30": "^CASE30", "SPY": "SPY", "QQQ": "QQQ"}


def _http_bytes(url, timeout=20):
    """البايتات كما هي: لازمة لملفات الأرشيف المضغوطة (zip)، لا للنص فقط."""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; trading-businessman/0.1; personal research tool)",
            "Accept": "*/*",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        raise DataError("المصدر رفض الطلب (HTTP %s)" % exc.code) from exc
    except urllib.error.URLError as exc:
        raise DataError("تعذر الاتصال بالمصدر: %s" % exc) from exc
    except Exception as exc:  # noqa: BLE001
        raise DataError("خطأ في القراءة من المصدر: %s" % exc) from exc


def _http_text(url, timeout=20):
    return _http_bytes(url, timeout=timeout).decode("utf-8", "replace")


def _http_json(url, timeout=20):
    try:
        return json.loads(_http_text(url, timeout=timeout))
    except ValueError as exc:
        raise DataError("استجابة غير صالحة من المصدر") from exc


# ---------------------------------------------------------------------------
# 1) ملفات يدوية
# ---------------------------------------------------------------------------
def manual_csv(symbol, days=60):
    path = config.DATA_DIR / "manual" / ("%s.csv" % symbol.replace("^", ""))
    if not path.exists():
        raise DataError("لا يوجد ملف يدوي")
    rows = []
    with path.open(encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            date_value = row.get("date") or row.get("Date") or row.get("التاريخ")
            close_value = row.get("close") or row.get("Close") or row.get("إغلاق")
            if not date_value or close_value in (None, ""):
                continue
            try:
                rows.append({"date": str(date_value).strip(), "close": float(close_value)})
            except ValueError:
                continue
    if len(rows) < 20:
        raise DataError("الملف اليدوي لا يحتوي سلسلة كافية (أقل من 20 يوماً)")
    rows.sort(key=lambda item: item["date"])
    return rows[-days:]


# ---------------------------------------------------------------------------
# 2) المصادر العامة
# ---------------------------------------------------------------------------
def coinbase_daily(symbol, days=60):
    product = COINBASE_MAP.get(symbol, symbol)
    url = "https://api.exchange.coinbase.com/products/%s/candles?granularity=86400" % product
    rows = _http_json(url)
    if not isinstance(rows, list) or len(rows) < 20:
        raise DataError("Coinbase لم يرجع سلسلة كافية")
    out = []
    for row in reversed(rows):
        ts = datetime.fromtimestamp(row[0], tz=timezone.utc)
        # 19 ديسمبر 2026 (المرحلة 4 (أ)): الحجم كان بيتسقط (row[5]) فماكانش يوصل
        # لأي خبير، وCHECKLIST كان بيقول لكل خبير «الحجم غير متاح». نفس النداء، صفر تكلفة.
        try:
            volume = float(row[5])
        except (IndexError, TypeError, ValueError):
            volume = None
        out.append({"date": ts.date().isoformat(), "close": float(row[4]), "volume": volume})
    return out[-days:]


def yahoo_daily(symbol, days=60):
    mapped = YAHOO_MAP.get(symbol, symbol)
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/%s?range=6mo&interval=1d"
           % urllib.parse.quote(mapped))
    payload = _http_json(url)
    try:
        result = payload["chart"]["result"][0]
        stamps = result.get("timestamp") or []
        closes = result["indicators"]["quote"][0]["close"]
    except (KeyError, IndexError, TypeError) as exc:
        raise DataError("Yahoo لم يرجع بيانات صالحة لهذا الرمز") from exc

    out = []
    for stamp, close in zip(stamps, closes):
        if close is None:
            continue
        ts = datetime.fromtimestamp(stamp, tz=timezone.utc)
        out.append({"date": ts.date().isoformat(), "close": float(close)})
    if len(out) < 20:
        raise DataError("المصدر يرجع سعراً واحداً بلا سلسلة تاريخية لهذا الرمز")
    return out[-days:]


def yahoo_last_bar(symbol, timeout=20):
    """آخر شمعة 5 دقائق من Yahoo: (السعر، تاريخ الشمعة). None إن لم يوجد سعر.

    v0.8.9: العلامة تحتاج تاريخ السعر معه، لا سعره فقط، حتى لا يبدو إغلاق يوم
    سابق سعراً حالياً. على حساب النتائج (Main): أي كتاب يُسعَّر من إغلاق يومي
    يسجّل تاريخ الإغلاق الذي استخدمه."""
    mapped = YAHOO_MAP.get(symbol, symbol)
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/%s?range=5d&interval=5m"
           % urllib.parse.quote(mapped))
    payload = _http_json(url, timeout=timeout)
    try:
        result = payload["chart"]["result"][0]
        stamps = result.get("timestamp") or []
        closes = result["indicators"]["quote"][0]["close"]
    except (KeyError, IndexError, TypeError) as exc:
        raise DataError("Yahoo لم يرجع سعراً لحظياً صالحاً لهذا الرمز") from exc
    for stamp, close in zip(reversed(stamps), reversed(closes or [])):
        if close:
            day = datetime.fromtimestamp(stamp, tz=timezone.utc).date().isoformat()
            return {"price": float(close), "date": day}
    return None


def yahoo_last(symbol, timeout=20):
    """آخر سعر متداول داخل الجلسة من Yahoo. None إن لم يوجد سعر، ولا يُخمَّن شيء."""
    bar = yahoo_last_bar(symbol, timeout=timeout)
    return bar["price"] if bar else None


TV_EGX_SCAN = "https://scanner.tradingview.com/egypt/scan"


def _http_post_json(url, body, timeout=20):
    payload = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; trading-businessman/0.1; personal research tool)",
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        raise DataError("المصدر رفض الطلب (HTTP %s)" % exc.code) from exc
    except urllib.error.URLError as exc:
        raise DataError("تعذر الاتصال بالمصدر: %s" % exc) from exc
    except ValueError as exc:
        raise DataError("استجابة غير صالحة من المصدر") from exc
    except Exception as exc:  # noqa: BLE001
        raise DataError("خطأ في القراءة من المصدر: %s" % exc) from exc


def tradingview_quote(symbol, timeout=20):
    """سعر السهم المصري من ماسح TradingView العام مع نسبة التغير والجلسة.

    v0.8.6: توقف Yahoo عن تحديث أسهم البورصة المصرية (آخر شمعة 3 ديسمبر)، فبقيت
    علامات الكتاب المصري على إغلاق قديم. v0.8.8: نرجع مع السعر نسبة التغير
    واسم الجلسة، فيعرف المستدعي هل السعر داخل الجلسة أم إغلاق. يرجع None إذا لم
    يوجد سعر، ولا يُخمَّن شيء."""
    code = symbol.split(".")[0].upper()
    payload = _http_post_json(
        TV_EGX_SCAN,
        {"symbols": {"tickers": ["EGX:" + code], "query": {"types": []}},
         "columns": ["close", "change", "current_session", "update_mode", "update_time"]},
        timeout=timeout,
    )
    try:
        row = payload["data"][0]["d"]
        price = float(row[0])
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    if price <= 0:
        return None
    change = row[1] if len(row) > 1 else None
    session = row[2] if len(row) > 2 else None
    mode = row[3] if len(row) > 3 else None
    try:
        change = float(change) if change is not None else None
    except (TypeError, ValueError):
        change = None
    # 7 Dec 2026: تاريخ الجلسة التي يخصها السعر، من update_time في الماسح نفسه.
    # بدونه كانت العلامة تُحفظ بلا تاريخ، فيختفي تاريخ إغلاق صحيح كان معروفاً.
    day = None
    try:
        stamp = row[4] if len(row) > 4 else None
        if stamp:
            day = datetime.fromtimestamp(float(stamp), timezone.utc).date().isoformat()
    except (TypeError, ValueError, OSError, OverflowError):
        day = None
    return {"price": price, "change_pct": change, "session": session, "update_mode": mode, "date": day}


TV_GLOBAL_SCAN = "https://scanner.tradingview.com/global/scan"
FUNDAMENTAL_COLUMNS = ["close", "change", "volume", "average_volume_10d_calc", "market_cap_basic",
                       "price_earnings_ttm", "earnings_per_share_basic_ttm", "total_revenue",
                       "return_on_equity", "debt_to_equity", "sector"]


def tradingview_fundamentals(symbols, timeout=20):
    """أرقام الأساسيات لأسهم البورصة المصرية من ماسح TradingView (7 ديسمبر 2026).

    نفس المصدر الذي أصلح سعر المصري، وفيه مكرر الربح وربحية السهم والإيرادات والعائد
    على حقوق الملكية والمديونية والقطاع. العمود الغائب يبقى None، ولا يُخترع رقم.
    يرجع {symbol: {...}} للرموز التي عاد لها صف فقط."""
    wanted = [symbol for symbol in symbols if str(symbol).upper().endswith(".CA")]
    if not wanted:
        return {}
    tickers = ["EGX:" + symbol.split(".")[0].upper() for symbol in wanted]
    payload = _http_post_json(
        TV_EGX_SCAN,
        {"symbols": {"tickers": tickers, "query": {"types": []}}, "columns": FUNDAMENTAL_COLUMNS},
        timeout=timeout,
    )
    names = ("close", "change_pct", "volume", "avg_volume_10d", "market_cap", "pe", "eps",
             "revenue", "roe", "debt_to_equity", "sector")
    out = {}
    for row in payload.get("data") or []:
        ticker = str(row.get("s") or "")
        code = ticker.split(":")[-1].upper()
        symbol = next((s for s in wanted if s.split(".")[0].upper() == code), None)
        if symbol is None:
            continue
        values = row.get("d") or []
        entry = {}
        for index, name in enumerate(names):
            value = values[index] if index < len(values) else None
            if name == "sector":
                entry[name] = value or None
            elif isinstance(value, (int, float)):
                entry[name] = float(value)
            else:
                entry[name] = None
        out[symbol] = entry
    return out


def tradingview_macro(timeout=20):
    """الدولار وعائد السندات من ماسح TradingView العام (للخبير الماكرو في السوق العالمي).

    يرجع {"dxy": {...}, "us10y": {...}}؛ القيمة الغائبة تبقى None."""
    payload = _http_post_json(
        TV_GLOBAL_SCAN,
        {"symbols": {"tickers": ["TVC:DXY", "TVC:US10Y"], "query": {"types": []}},
         "columns": ["close", "change"]},
        timeout=timeout,
    )
    out = {"dxy": None, "us10y": None}
    for row in payload.get("data") or []:
        ticker = str(row.get("s") or "").upper()
        values = row.get("d") or []
        try:
            level = float(values[0])
        except (IndexError, TypeError, ValueError):
            continue
        change = None
        if len(values) > 1 and isinstance(values[1], (int, float)):
            change = float(values[1])
        # الماسح يرسل التغير بالنسبة المئوية (0.25 = 0.25%)، والتخزين ككسر.
        fraction = None if change is None else round(change / 100.0, 6)
        if ticker == "TVC:DXY":
            out["dxy"] = {"level": level, "change_pct": fraction}
        elif ticker == "TVC:US10Y":
            out["us10y"] = {"level": level, "change_pct": fraction}
    return out


def tradingview_last(symbol, timeout=20):
    """آخر سعر فقط، للتوافق مع المستدعين القدامى."""
    quote = tradingview_quote(symbol, timeout=timeout)
    return quote["price"] if quote else None


def fetch_history(symbol, days=60):
    try:
        return manual_csv(symbol, days)
    except DataError:
        pass
    if symbol in COINBASE_MAP:
        return coinbase_daily(symbol, days)
    return yahoo_daily(symbol, days)


def fetch_usd_egp():
    """سعر صرف مرجعي للعرض فقط (لدمج المحفظة في لوحة النتائج). ليس سعر تداول."""
    url = "https://query1.finance.yahoo.com/v8/finance/chart/USDEGP%%3DX?range=5d&interval=1d"
    payload = _http_json(url)
    try:
        closes = payload["chart"]["result"][0]["indicators"]["quote"][0]["close"]
        values = [close for close in closes if close]
        return float(values[-1])
    except (KeyError, IndexError, TypeError) as exc:
        raise DataError("تعذر جلب سعر الصرف المرجعي") from exc


def fetch_crypto(symbols, days=60, workers=6):
    """جلب سلسلة يومية لكل رمز عملات رقمية على التوازي (المصدر عام وسريع، والتوازي يقلّل زمن الدورة)."""
    from concurrent.futures import ThreadPoolExecutor

    out, errors = {}, []

    def one(symbol, attempts=2):
        last = ""
        for attempt in range(attempts):
            try:
                return symbol, fetch_history(symbol, days), None
            except DataError as exc:
                last = str(exc)
                if "429" in last and attempt + 1 < attempts:
                    import time
                    time.sleep(0.6)
                    continue
                break
        return symbol, None, last

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for symbol, history, error in pool.map(one, symbols):
            if error is not None:
                errors.append({"symbol": symbol, "error": error})
                continue
            out[symbol] = history
    return out, errors


def fetch_snapshot(days=60):
    snapshot = {
        "as_of": datetime.now().isoformat(timespec="seconds"),
        "source": "live",
        "symbols": {},
        "errors": [],
    }
    crypto_symbols = list(config.MARKETS["crypto"]["symbols"])
    crypto_history, crypto_errors = fetch_crypto(crypto_symbols, days)
    snapshot["errors"].extend(crypto_errors)
    for market in config.MARKETS.values():
        symbols = market["symbols"]
        for symbol in symbols:
            if symbol in crypto_history:
                history = crypto_history[symbol]
            elif symbol in crypto_symbols:
                continue
            else:
                try:
                    history = fetch_history(symbol, days)
                except DataError as exc:
                    snapshot["errors"].append({"symbol": symbol, "error": str(exc)})
                    continue
            price = history[-1]["close"]
            price_src = "yahoo_daily"
            # v0.8.8: أسهم البورصة المصرية تُسعَّر من ماسح TradingView، لا من آخر
            # إغلاق يومي في Yahoo. قبل هذا كانت الدورة تعيد تسعير الكتاب المصري
            # على إغلاق الجلسة السابقة، والفحص التالي يعيده لسعر الجلسة، فيتحرك
            # الرصيد 351 جنيهاً ذهاباً وإياباً بلا حركة سوق.
            tv_date = None
            if symbol.upper().endswith(".CA"):
                try:
                    quote = tradingview_quote(symbol)
                except DataError:
                    quote = None
                if quote and quote.get("price"):
                    price = quote["price"]
                    price_src = "tradingview"
                    tv_date = quote.get("date")
            snapshot["symbols"][symbol] = {
                "history": history,
                "price": price,
                "prev_close": history[-2]["close"] if len(history) > 1 else history[-1]["close"],
                "source": "public",
                "price_src": price_src,
                "price_date": tv_date if price_src == "tradingview" else history[-1]["date"],
            }
    if not snapshot["symbols"]:
        raise DataError("تعذر جلب أي بيانات سوق من المصادر العامة")
    return snapshot


# ---------------------------------------------------------------------------
# 3) بيانات العينة المحلية
# ---------------------------------------------------------------------------
def load_sample():
    path = config.DATA_DIR / "sample_prices.json"
    if not path.exists():
        raise DataError("ملف بيانات العينة غير موجود: %s" % path)
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def sample_snapshot(day_index=-1):
    sample = load_sample()
    symbols = sample.get("symbols", {})
    snapshot = {
        "as_of": "%s (عينة محلية)" % sample.get("generated", "sample"),
        "source": "sample",
        "symbols": {},
        "errors": [],
    }
    for symbol, series in symbols.items():
        if not series:
            continue
        idx = day_index if day_index >= 0 else len(series) + day_index
        idx = max(1, min(idx, len(series) - 1))
        window = series[: idx + 1]
        snapshot["symbols"][symbol] = {
            "history": window,
            "price": window[-1]["close"],
            "prev_close": window[-2]["close"],
            "source": "sample",
        }
    return snapshot


def sample_length():
    sample = load_sample()
    lengths = [len(series) for series in sample.get("symbols", {}).values() if series]
    return min(lengths) if lengths else 0


def check_sources():
    report = []
    for symbol in [sym for market in config.MARKETS.values() for sym in market["symbols"]]:
        try:
            history = fetch_history(symbol, 10)
            report.append((symbol, "متاح", len(history), history[-1]["close"]))
        except DataError as exc:
            report.append((symbol, "غير متاح", 0, str(exc)))
    return report
