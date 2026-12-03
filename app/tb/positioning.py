"""بيانات التمركز والمشاعر: تمويل وفائدة مفتوحة ونسب شراء/بيع من باينانس، ومؤشر الخوف والطمع.

مصادر عامة بلا مفاتيح ولا حسابات. تُجلب مرة كل فترة (تخزين مؤقت)، وتفشل بهدوء:
غيابها لا يوقف الدورة، والتقرير يذكر بوضوح متى كانت البيانات غير متاحة.
"""

import json
import os
import tempfile
import time
from datetime import datetime, timezone

from . import config, data

CACHE_MINUTES = 30
FILE_NAME = "positioning.json"
FUTURES_SYMBOLS = ("BTCUSDT", "ETHUSDT", "SOLUSDT")


def _fapi_base():
    return os.environ.get("TB_BINANCE_FAPI_BASE") or "https://fapi.binance.com"


def _fng_base():
    return os.environ.get("TB_FNG_BASE") or "https://api.alternative.me"


def _path():
    return config.STATE_DIR / FILE_NAME


def load_cache():
    path = _path()
    if not path.exists():
        return None
    try:
        with path.open(encoding="utf-8") as handle:
            return json.load(handle)
    except (ValueError, OSError):
        return None


def save_cache(doc):
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False, dir=str(path.parent))
    try:
        json.dump(doc, handle, ensure_ascii=False)
        handle.flush()
        os.fsync(handle.fileno())
    finally:
        handle.close()
    os.replace(handle.name, path)


def fetch_live():
    """يجلب البيانات الحية. يرمي DataError عند فشل كلي، ويكمل بالفشل الجزئي."""
    out = {"fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "symbols": {}, "fear_greed": None, "errors": []}
    for symbol in FUTURES_SYMBOLS:
        entry = {}
        try:
            rows = data._http_json("%s/fapi/v1/fundingRate?symbol=%s&limit=1" % (_fapi_base(), symbol), timeout=12)
            if isinstance(rows, list) and rows:
                entry["funding_rate"] = float(rows[-1]["fundingRate"])
        except (data.DataError, KeyError, TypeError, ValueError) as exc:
            out["errors"].append("تمويل %s: %s" % (symbol, str(exc)[:80]))
        try:
            row = data._http_json("%s/fapi/v1/openInterest?symbol=%s" % (_fapi_base(), symbol), timeout=12)
            entry["open_interest"] = float(row["openInterest"])
        except (data.DataError, KeyError, TypeError, ValueError) as exc:
            out["errors"].append("فائدة مفتوحة %s: %s" % (symbol, str(exc)[:80]))
        try:
            rows = data._http_json("%s/futures/data/topLongShortAccountRatio?symbol=%s&period=1d&limit=1"
                                   % (_fapi_base(), symbol), timeout=12)
            if isinstance(rows, list) and rows:
                entry["long_short_ratio"] = float(rows[-1]["longShortRatio"])
        except (data.DataError, KeyError, TypeError, ValueError) as exc:
            out["errors"].append("نسبة شراء/بيع %s: %s" % (symbol, str(exc)[:80]))
        if entry:
            out["symbols"][symbol] = entry
    try:
        row = data._http_json("%s/fng/?limit=1" % _fng_base(), timeout=12)
        items = row.get("data") or []
        if items:
            out["fear_greed"] = {"value": int(items[0]["value"]),
                                 "label_en": str(items[0].get("value_classification", ""))}
    except (data.DataError, KeyError, TypeError, ValueError) as exc:
        out["errors"].append("مؤشر الخوف والطمع: %s" % str(exc)[:80])
    if not out["symbols"] and out["fear_greed"] is None:
        raise data.DataError("تعذر جلب أي بيانات تمركز: " + "; ".join(out["errors"][:2]))
    return out


def get(force=False, fetch=None):
    """يرجع أحدث بيانات (من التخزين المؤقت إن كانت حديثة). لا يرمي استثناء أبداً."""
    cache = load_cache()
    if cache and not force:
        try:
            age = time.time() - datetime.fromisoformat(cache["fetched_at"].replace("Z", "+00:00")).timestamp()
            if age < CACHE_MINUTES * 60:
                cache["from_cache"] = True
                return cache
        except (KeyError, ValueError):
            pass
    try:
        doc = (fetch or fetch_live)()
    except Exception as exc:  # noqa: BLE001 - الفشل هنا لا يوقف الدورة أبداً
        if cache:
            cache["from_cache"] = True
            cache["stale_note"] = "تعذر تحديث بيانات التمركز (%s)؛ المعروض آخر جلب ناجح." % str(exc)[:60]
            return cache
        return {"available": False,
                "note": "بيانات التمركز والمشاعر غير متاحة اليوم (%s)." % str(exc)[:80],
                "errors": [str(exc)[:120]]}
    doc["from_cache"] = False
    save_cache(doc)
    return doc


FNG_AR = {"Extreme Fear": "خوف شديد", "Fear": "خوف", "Neutral": "محايد",
          "Greed": "طمع", "Extreme Greed": "طمع شديد"}


def summary_lines(doc):
    """سطور عربية قصيرة للتقرير ولأسئلة المستشارين."""
    if not doc or doc.get("available") is False:
        return [(doc or {}).get("note") or "بيانات التمركز غير متاحة."]
    lines = []
    for symbol, entry in sorted((doc.get("symbols") or {}).items()):
        parts = []
        if entry.get("funding_rate") is not None:
            parts.append("تمويل %+.3f%%" % (entry["funding_rate"] * 100))
        if entry.get("open_interest") is not None:
            parts.append("فائدة مفتوحة %s عقداً" % format(int(entry["open_interest"]), ","))
        if entry.get("long_short_ratio") is not None:
            parts.append("نسبة الشراء للبيع %.2f" % entry["long_short_ratio"])
        if parts:
            lines.append("%s: %s" % (symbol, "، ".join(parts)))
    fng = doc.get("fear_greed")
    if fng:
        lines.append("مؤشر الخوف والطمع: %d (%s)" % (fng["value"], FNG_AR.get(fng.get("label_en"), fng.get("label_en") or "—")))
    if doc.get("stale_note"):
        lines.append(doc["stale_note"])
    return lines
