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


def _okx_base():
    return os.environ.get("TB_OKX_BASE") or "https://www.okx.com"


def _okx_inst(symbol):
    base = symbol[:-4] if symbol.endswith("USDT") else symbol
    return "%s-USDT-SWAP" % base


def _okx_ccy(symbol):
    return symbol[:-4] if symbol.endswith("USDT") else symbol


def _funding_binance(symbol):
    rows = data._http_json("%s/fapi/v1/fundingRate?symbol=%s&limit=1" % (_fapi_base(), symbol), timeout=12)
    if isinstance(rows, list) and rows:
        return float(rows[-1]["fundingRate"])
    return None


def _funding_okx(symbol):
    row = data._http_json("%s/api/v5/public/funding-rate?instId=%s" % (_okx_base(), _okx_inst(symbol)), timeout=12)
    rows = (row or {}).get("data") or []
    if rows:
        return float(rows[0]["fundingRate"])
    return None


def _open_interest_binance(symbol):
    row = data._http_json("%s/fapi/v1/openInterest?symbol=%s" % (_fapi_base(), symbol), timeout=12)
    return float(row["openInterest"])


def _open_interest_okx(symbol):
    row = data._http_json("%s/api/v5/public/open-interest?instType=SWAP&instId=%s"
                          % (_okx_base(), _okx_inst(symbol)), timeout=12)
    rows = (row or {}).get("data") or []
    if rows:
        # oiCcy بالعملة نفسها، بنفس معنى openInterest في باينانس (مش عدد عقود)
        return float(rows[0].get("oiCcy") or rows[0]["oi"])
    return None


def _long_short_binance(symbol):
    rows = data._http_json("%s/futures/data/topLongShortAccountRatio?symbol=%s&period=1d&limit=1"
                           % (_fapi_base(), symbol), timeout=12)
    if isinstance(rows, list) and rows:
        return float(rows[-1]["longShortRatio"])
    return None


def _long_short_okx(symbol):
    row = data._http_json("%s/api/v5/rubik/stat/contracts/long-short-account-ratio?ccy=%s&period=1D"
                          % (_okx_base(), _okx_ccy(symbol)), timeout=12)
    rows = (row or {}).get("data") or []
    if rows:
        return float(rows[0][1])  # الأحدث أولاً
    return None


def _binance_then_okx(metric_ar, symbol, binance_fn, okx_fn):
    """يحاول باينانس ثم OKX: (القيمة أو None، اسم المصدر أو None، أخطاء).

    باينانس ترجع 451 من مناطق كثيرة (سيرفرات GitHub في أمريكا)، فـOKX بديل عام
    بنفس المعنى: تمويل، فائدة مفتوحة، ونسبة حسابات شراء/بيع.
    """
    errors = []
    for provider, fetch in (("binance", binance_fn), ("okx", okx_fn)):
        try:
            value = fetch()
            if value is not None:
                return value, provider, errors
            errors.append("%s %s: استجابة فارغة من %s" % (metric_ar, symbol, provider))
        except (data.DataError, KeyError, TypeError, ValueError) as exc:
            errors.append("%s %s (%s): %s" % (metric_ar, symbol, provider, str(exc)[:60]))
    return None, None, errors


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
           "symbols": {}, "fear_greed": None, "errors": [], "providers": {}}
    for symbol in FUTURES_SYMBOLS:
        entry = {}
        for key, metric_ar, binance_fn, okx_fn in (
            ("funding_rate", "تمويل", _funding_binance, _funding_okx),
            ("open_interest", "فائدة مفتوحة", _open_interest_binance, _open_interest_okx),
            ("long_short_ratio", "نسبة شراء/بيع", _long_short_binance, _long_short_okx),
        ):
            value, provider, errors = _binance_then_okx(
                metric_ar, symbol,
                lambda fn=binance_fn, sym=symbol: fn(sym),
                lambda fn=okx_fn, sym=symbol: fn(sym))
            out["errors"].extend(errors)
            if value is not None:
                entry[key] = value
                entry.setdefault("sources", {})[key] = provider
        if entry:
            out["symbols"][symbol] = entry
    for entry in out["symbols"].values():
        for provider in (entry.get("sources") or {}).values():
            out["providers"][provider] = out["providers"].get(provider, 0) + 1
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
            # كاش بلا رموز (عطل مصدر) ما يصلحش يمنع محاولة جديدة: ده اللي خلّى
            # التمركز يفضل أعمى ثلاث أيام والدورة تفضل "ناجحة".
            if age < CACHE_MINUTES * 60 and (cache.get("symbols") or {}):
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
    if not (doc.get("symbols") or {}):
        lines.append("بيانات التمركز لكل رمز غير متاحة اليوم (تمويل/فائدة مفتوحة/شراء-بيع).")
    providers = doc.get("providers") or {}
    if providers and "binance" not in providers:
        lines.append("مصدر بيانات التمركز: OKX (باينانس ترجع 451 من هذه المنطقة).")
    if doc.get("stale_note"):
        lines.append(doc["stale_note"])
    return lines
