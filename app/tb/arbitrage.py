"""مراقبة فروق الأسعار بين المنصات (عرض فقط، لا تنفيذ أبداً).

يجلب سعر نفس العملة من عدة منصات عامة، ويحسب الفرق قبل الرسوم وبعدها
(رسوم تاكر 0.1% لكل طرف + تكلفة نقل تقريبية). الخبرة العملية: بعد الرسوم
يكون الفرق سالباً أو قريباً من الصفر شبه دائماً، والتقرير يقول ذلك صراحة.
"""

import json
import os
from datetime import datetime, timedelta, timezone

from . import config, data

TAKER_FEE_PCT = 0.001      # 0.1% رسوم تاكر لكل طرف
TRANSFER_COST_PCT = 0.0005  # تكلفة نقل تقريبية بين منصتين
COINS = ("BTC", "ETH", "SOL")
LOG_NAME = "arbitrage_log.jsonl"
KEEP_HOURS = 48
MAX_DEVIATION = 0.03  # سعر يبعد أكثر من 3% عن وسيط المنصات يُعتبر شاذاً (سعر قديم أو معطوب) ويُهمل


def _bases():
    return {
        "binance": os.environ.get("TB_BINANCE_BASE") or "https://api.binance.com",
        "coinbase": os.environ.get("TB_COINBASE_BASE") or "https://api.exchange.coinbase.com",
        "bybit": os.environ.get("TB_BYBIT_BASE") or "https://api.bybit.com",
        "okx": os.environ.get("TB_OKX_BASE") or "https://www.okx.com",
    }


def _fetch_one(exchange, coin):
    base = _bases()[exchange]
    if exchange == "binance":
        row = data._http_json("%s/api/v3/ticker/price?symbol=%sUSDT" % (base, coin), timeout=10)
        return float(row["price"])
    if exchange == "coinbase":
        row = data._http_json("%s/products/%s-USD/ticker" % (base, coin), timeout=10)
        return float(row["price"])
    if exchange == "bybit":
        row = data._http_json("%s/v5/market/tickers?category=spot&symbol=%sUSDT" % (base, coin), timeout=10)
        items = (row.get("result") or {}).get("list") or []
        return float(items[0]["lastPrice"])
    if exchange == "okx":
        row = data._http_json("%s/api/v5/market/ticker?instId=%s-USDT" % (base, coin), timeout=10)
        items = row.get("data") or []
        return float(items[0]["last"])
    raise data.DataError("منصة غير معروفة")


def fetch_all(fetch=None):
    """يرجع {العملة: {المنصة: السعر}} مع الفشل الجزئي مسموحاً."""
    prices = {}
    errors = []
    for coin in COINS:
        prices[coin] = {}
        for exchange in ("binance", "coinbase", "bybit", "okx"):
            try:
                price = (fetch or _fetch_one)(exchange, coin)
                if price and price > 0:
                    prices[coin][exchange] = price
            except (data.DataError, KeyError, TypeError, ValueError, IndexError) as exc:
                errors.append("%s/%s: %s" % (exchange, coin, str(exc)[:60]))
    return _drop_outliers(prices, errors), errors


def _drop_outliers(prices, errors):
    """يهمل الأسعار الشاذة بدل عرضها كفرق. مع منصتين فقط وفرق أكبر من الحد يُهمل الاثنان لعدم معرفة الصحيح."""
    clean = {}
    for coin, book in prices.items():
        if len(book) >= 3:
            vals = sorted(book.values())
            med = vals[len(vals) // 2] if len(vals) % 2 else (vals[len(vals) // 2 - 1] + vals[len(vals) // 2]) / 2
            kept = {}
            for ex, px in book.items():
                if abs(px / med - 1.0) > MAX_DEVIATION:
                    errors.append("%s/%s: سعر شاذ أُهمل" % (ex, coin))
                else:
                    kept[ex] = px
            clean[coin] = kept
        elif len(book) == 2 and max(book.values()) / min(book.values()) - 1.0 > MAX_DEVIATION:
            errors.append("%s: فرق غير معقول بين منصتين، أُهملت العملة" % coin)
            clean[coin] = {}
        else:
            clean[coin] = book
    return clean


def scan(now=None, fetch=None):
    """فحص واحد: يحسب الفروق ويضيفها لسجل لا يُحذف منه (يُقتطع القديم فقط)."""
    now = now or datetime.now(timezone.utc)
    prices, errors = fetch_all(fetch)
    rows = []
    for coin, book in prices.items():
        if len(book) < 2:
            continue
        low_ex = min(book, key=book.get)
        high_ex = max(book, key=book.get)
        low, high = book[low_ex], book[high_ex]
        gross = high / low - 1.0
        net = gross - 2 * TAKER_FEE_PCT - TRANSFER_COST_PCT
        rows.append({
            "ts": now.isoformat(timespec="seconds"),
            "coin": coin,
            "buy_at": low_ex, "sell_at": high_ex,
            "low": round(low, 6), "high": round(high, 6),
            "gross_pct": round(gross * 100, 4),
            "net_pct": round(net * 100, 4),
            "exchanges": len(book),
        })
    if rows:
        _append(rows, now)
    return {"rows": rows, "errors": errors, "checked_at": now.isoformat(timespec="seconds")}


def _log_path():
    return config.STATE_DIR / LOG_NAME


def _append(rows, now):
    path = _log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    cutoff = now - timedelta(hours=KEEP_HOURS)
    kept = []
    if path.exists():
        try:
            with path.open(encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        row = json.loads(line)
                        if datetime.fromisoformat(row["ts"].replace("Z", "+00:00")) >= cutoff:
                            kept.append(line)
                    except (ValueError, KeyError):
                        continue
        except OSError:
            pass
    with path.open("w", encoding="utf-8") as handle:
        for line in kept:
            handle.write(line + "\n")
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def recent_summary(hours=24):
    """ملخص آخر 24 ساعة: أكبر فرق إجمالي وصافي، وهل ظهر فرق موجب بعد الرسوم يوماً."""
    path = _log_path()
    if not path.exists():
        return {"scans": 0, "note": "لا يوجد سجل فروق بعد."}
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    best_gross = None
    best_net = None
    positive_seen = False
    scans = 0
    try:
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                try:
                    if datetime.fromisoformat(row["ts"].replace("Z", "+00:00")) < cutoff:
                        continue
                except (KeyError, ValueError):
                    continue
                scans += 1
                if best_gross is None or row["gross_pct"] > best_gross["gross_pct"]:
                    best_gross = row
                if best_net is None or row["net_pct"] > best_net["net_pct"]:
                    best_net = row
                if row.get("net_pct", 0) > 0:
                    positive_seen = True
    except OSError:
        return {"scans": 0, "note": "تعذر قراءة سجل الفروق."}
    return {
        "scans": scans,
        "best_gross": best_gross,
        "best_net": best_net,
        "positive_seen": positive_seen,
        "fees_note": "بعد رسوم تاكر %.1f%% لكل طرف وتكلفة نقل %.2f%%." % (TAKER_FEE_PCT * 100, TRANSFER_COST_PCT * 100),
    }
