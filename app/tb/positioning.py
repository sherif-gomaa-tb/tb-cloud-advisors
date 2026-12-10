"""بيانات التمركز والمشاعر: تمويل وفائدة مفتوحة ونسب شراء/بيع، ومؤشر الخوف والطمع.

مصادر عامة بلا مفاتيح ولا حسابات:

1) أرشيف Binance Vision العام (data.binance.vision) أولاً: ملفات يومية ثابتة، لا
   واجهة برمجة، فلا تُحجب جغرافياً. لكل رمز ملف metrics يومي (فائدة مفتوحة ونسبة
   حسابات كبار المتداولين كل 5 دقائق)، وملف premiumIndexKlines ساعي يُستخدم بديلاً
   للتمويل. الثمن: متأخر يومياً — ملف اليوم يُنشر بعد إغلاقه.

2) OKX العامة (/api/v5/...) بديلاً حياً: تمويل وفائدة مفتوحة ونسبة حسابات، وتُجرَّب
   لو غاب ملف الأرشيف أو كانت بياناته أقدم من السقف.

باينانس fapi (fapi.binance.com) أُخرجت من السلسلة في 10 ديسمبر 2026: تُرجع 451 من
سيرفرات GitHub الأمريكية برسالة "Service unavailable from a restricted location
according to 'b. Eligibility' in https://www.binance.com/en/terms". هذا حجب
جغرافي/ترخيصي دائم لهذا المشغّل، لا خطأ في الطلب ولا في الرمز، وكانت كل محاولة
تضيف تسعة أخطاء في كل جلب بلا فائدة.

كل قيمة تُحفظ مع وقت بياناتها نفسه (as_of) لا مع وقت الجلب. والحارس: أي قيمة أقدم
من 24 ساعة تُتجاهل في التقييم ويُسجَّل التجاهل صراحةً في سجل التشغيل وفي الحالة.
التمركز القديم الصامت هو العطل الأصلي، لا انقطاع المصدر.
"""

import csv
import io
import json
import os
import tempfile
import time
import zipfile
from datetime import datetime, timedelta, timezone

from . import config, data

CACHE_MINUTES = 30
FILE_NAME = "positioning.json"
FUTURES_SYMBOLS = ("BTCUSDT", "ETHUSDT", "SOLUSDT")

# حارس الصلاحية: قيمة أقدم من هذا السقف لا تدخل التقييم. 24 ساعة.
MAX_AGE_HOURS = 24

# أقصى عدد أيام للخلف في الأرشيف: ملف اليوم يُنشر بعد إغلاقه، فنبحث في الأيام السابقة.
ARCHIVE_DAYS_BACK = 3

IGNORED_LOG_MAX = 20

METRICS = ("funding_rate", "open_interest", "long_short_ratio")
METRIC_AR = {"funding_rate": "تمويل", "open_interest": "فائدة مفتوحة", "long_short_ratio": "نسبة شراء/بيع"}

# أعمدة ملف metrics اليومي: نسبة كبار المتداولين بالحسابات هي نفس مقياس باينانس
# topLongShortAccountRatio، وcount_long_short_ratio بديل عام لو غاب العمود الأول.
METRIC_COLUMNS = {
    "open_interest": ("sum_open_interest",),
    "long_short_ratio": ("count_toptrader_long_short_ratio", "count_long_short_ratio"),
}

# ترتيب المصادر لكل مقياس. الفائدة المفتوحة ونسبة الشراء/بيع من الأرشيف أولاً (وفق
# خطة المصادر المعتمدة)، وهما مقياسان بطيئان فلا يضرهما تأخر يوم.
# التمويل استثناء مقصود: معدل التمويل الحقيقي من OKX الحية أدق من مؤشر العلاوة
# الساعي (ليس نفس الرقم: التمويل = متوسط العلاوة + مكوّن الفائدة)، وعتبات المرشح
# (‎-0.05%‎ و‎+0.10%‎) تقارن بمعدل التمويل الفعلي. فالتمويل: OKX حي أولاً، ومؤشر
# العلاوة من الأرشيف بديلاً لو تعطلت OKX. خطة المصادر تسمح بالاثنين.
SOURCE_ORDER = {
    "funding_rate": ("okx", "binance_vision"),
    "open_interest": ("binance_vision", "okx"),
    "long_short_ratio": ("binance_vision", "okx"),
}


_ARCHIVE_CACHE = {}


def _vision_base():
    return os.environ.get("TB_BINANCE_VISION_BASE") or "https://data.binance.vision"


def _fng_base():
    return os.environ.get("TB_FNG_BASE") or "https://api.alternative.me"


def _okx_base():
    return os.environ.get("TB_OKX_BASE") or "https://www.okx.com"


def _okx_inst(symbol):
    base = symbol[:-4] if symbol.endswith("USDT") else symbol
    return "%s-USDT-SWAP" % base


def _okx_ccy(symbol):
    return symbol[:-4] if symbol.endswith("USDT") else symbol


# ---------------------------------------------------------------------------
# 1) OKX الحية (بديل)
# ---------------------------------------------------------------------------
def _funding_okx(symbol):
    row = data._http_json("%s/api/v5/public/funding-rate?instId=%s" % (_okx_base(), _okx_inst(symbol)), timeout=12)
    rows = (row or {}).get("data") or []
    if rows:
        return float(rows[0]["fundingRate"])
    return None


def _open_interest_okx(symbol):
    row = data._http_json("%s/api/v5/public/open-interest?instType=SWAP&instId=%s"
                          % (_okx_base(), _okx_inst(symbol)), timeout=12)
    rows = (row or {}).get("data") or []
    if rows:
        # oiCcy بالعملة نفسها، بنفس معنى openInterest في باينانس (مش عدد عقود)
        return float(rows[0].get("oiCcy") or rows[0]["oi"])
    return None


def _long_short_okx(symbol):
    row = data._http_json("%s/api/v5/rubik/stat/contracts/long-short-account-ratio?ccy=%s&period=1D"
                          % (_okx_base(), _okx_ccy(symbol)), timeout=12)
    rows = (row or {}).get("data") or []
    if rows:
        return float(rows[0][1])  # الأحدث أولاً
    return None


OKX_FETCH = {
    "funding_rate": _funding_okx,
    "open_interest": _open_interest_okx,
    "long_short_ratio": _long_short_okx,
}


def _okx_metric(metric, symbol):
    """(القيمة، وقت البيانات) من OKX الحية. وقتها هو وقت القراءة نفسها."""
    value = OKX_FETCH[metric](symbol)
    if value is None:
        return None, None
    return value, datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# 2) أرشيف Binance Vision اليومي (المصدر الأول)
# ---------------------------------------------------------------------------
def _utc(value):
    """يحوّل طابعاً نصياً أو رقماً بالملي ثانية إلى datetime بمنطقة UTC."""
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(float(value) / 1000.0, timezone.utc)
    text = str(value or "").strip()
    if not text:
        raise ValueError("طابع وقت فارغ")
    if text.isdigit():
        return datetime.fromtimestamp(float(text) / 1000.0, timezone.utc)
    text = text.replace("Z", "+00:00")
    if " " in text and "+" not in text:
        text = text.replace(" ", "T") + "+00:00"
    stamp = datetime.fromisoformat(text)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp


def _archive_path(symbol, kind, day):
    if kind == "metrics":
        return "data/futures/um/daily/metrics/%s/%s-metrics-%s.zip" % (symbol, symbol, day)
    return "data/futures/um/daily/premiumIndexKlines/%s/1h/%s-1h-%s.zip" % (symbol, symbol, day)


def _archive_rows(symbol, kind, now=None):
    """صفوف أحدث ملف متاح في الأرشيف، أو None لو لا ملف في آخر الأيام."""
    today = (now or datetime.now(timezone.utc)).date()
    for offset in range(1, ARCHIVE_DAYS_BACK + 1):
        day = (today - timedelta(days=offset)).isoformat()
        url = "%s/%s" % (_vision_base(), _archive_path(symbol, kind, day))
        try:
            blob = data._http_bytes(url, timeout=25)
        except data.DataError:
            continue          # 404: الملف لم يُنشر بعد، أو يوم بلا بيانات
        try:
            with zipfile.ZipFile(io.BytesIO(blob)) as bundle:
                text = bundle.read(bundle.namelist()[0]).decode("utf-8", "replace")
        except (zipfile.BadZipFile, IndexError, OSError):
            continue
        rows = list(csv.DictReader(io.StringIO(text)))
        if rows:
            return rows
    return None


def _archive_rows_cached(symbol, kind, now=None):
    """تحميل الملف مرة واحدة لكل (رمز، نوع) في الجلب الواحد: ثلاثة مقاييس، ملفان."""
    key = (symbol, kind)
    if key not in _ARCHIVE_CACHE:
        _ARCHIVE_CACHE[key] = _archive_rows(symbol, kind, now=now)
    return _ARCHIVE_CACHE[key]


def _archive_metric(metric, symbol):
    """(القيمة، وقت البيانات) من الأرشيف اليومي، أو (None, None) لو الملف غائب."""
    if metric == "funding_rate":
        rows = _archive_rows_cached(symbol, "premium")
        if not rows:
            return None, None
        # بديل مؤشر العلاوة: آخر إغلاق ساعي. ليس معدل التمويل المدفوع نفسه.
        best = max(rows, key=lambda row: int(row["open_time"]))
        return float(best["close"]), _utc(best.get("close_time") or best["open_time"])
    rows = _archive_rows_cached(symbol, "metrics")
    if not rows:
        return None, None
    # صفوف الملف غير مرتبة زمنياً، فالأحدث هو الأكبر في create_time لا الأخير في الملف.
    best = max(rows, key=lambda row: _utc(row["create_time"]))
    for column in METRIC_COLUMNS.get(metric) or ():
        raw = (best.get(column) or "").strip()
        if raw:
            return float(raw), _utc(best["create_time"])
    return None, None


# ---------------------------------------------------------------------------
# 3) سلسلة المصادر لكل مقياس: الأرشيف ثم OKX، مع سقف الصلاحية
# ---------------------------------------------------------------------------
def _fetch_metric(metric, symbol, now=None):
    """(القيمة، المصدر، وقت البيانات، الأخطاء). يتجاهل أي قيمة أقدم من السقف."""
    now = now or datetime.now(timezone.utc)
    errors = []
    for source in SOURCE_ORDER.get(metric, ("binance_vision", "okx")):
        fetch = _archive_metric if source == "binance_vision" else _okx_metric
        try:
            value, as_of = fetch(metric, symbol)
        except (data.DataError, KeyError, TypeError, ValueError, zipfile.BadZipFile) as exc:
            errors.append("%s %s (%s): %s" % (METRIC_AR[metric], symbol, source, str(exc)[:60]))
            continue
        if value is None:
            continue
        as_of = as_of or now
        age_hours = (now - as_of).total_seconds() / 3600.0
        if age_hours >= MAX_AGE_HOURS:
            errors.append("%s %s (%s): أقدم من %d ساعة (%s) فتُركت"
                          % (METRIC_AR[metric], symbol, source, MAX_AGE_HOURS,
                             as_of.isoformat(timespec="seconds")))
            continue
        return value, source, as_of, errors
    return None, None, None, errors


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


def fetch_live(now=None):
    """يجلب البيانات الحية. يرمي DataError عند فشل كلي، ويكمل بالفشل الجزئي."""
    _ARCHIVE_CACHE.clear()
    now = now or datetime.now(timezone.utc)
    out = {"fetched_at": now.isoformat(timespec="seconds"),
           "symbols": {}, "fear_greed": None, "errors": [], "providers": {},
           "max_age_hours": MAX_AGE_HOURS}
    for symbol in FUTURES_SYMBOLS:
        entry = {}
        for metric in METRICS:
            value, source, as_of, errors = _fetch_metric(metric, symbol, now=now)
            out["errors"].extend(errors)
            if value is None:
                continue
            entry[metric] = value
            entry.setdefault("sources", {})[metric] = source
            entry.setdefault("as_of", {})[metric] = as_of.isoformat(timespec="seconds")
        if entry:
            out["symbols"][symbol] = entry
    for entry in out["symbols"].values():
        for provider in (entry.get("sources") or {}).values():
            out["providers"][provider] = out["providers"].get(provider, 0) + 1
    stamps = [_utc(stamp) for entry in out["symbols"].values()
              for stamp in (entry.get("as_of") or {}).values()]
    if stamps:
        out["data_as_of"] = max(stamps).isoformat(timespec="seconds")
        out["oldest_data_as_of"] = min(stamps).isoformat(timespec="seconds")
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


# ---------------------------------------------------------------------------
# 4) حارس الصلاحية: بيانات أقدم من 24 ساعة لا تدخل التقييم
# ---------------------------------------------------------------------------
def _metric_stamps(doc):
    """(الرمز، المقياس، وقت البيانات) لكل قيمة موجودة. الغياب ليس خطأً هنا."""
    for symbol, entry in sorted(((doc or {}).get("symbols") or {}).items()):
        as_of = entry.get("as_of") or {}
        for metric in METRICS:
            if entry.get(metric) is None:
                continue
            raw = as_of.get(metric) or (doc or {}).get("fetched_at")
            try:
                stamp = _utc(raw)
            except (TypeError, ValueError):
                stamp = None
            yield symbol, metric, stamp


def freshness(doc, now=None, max_age_hours=MAX_AGE_HOURS):
    """حالة صلاحية كل قيمة: عمرها، وما يجب أن يتجاهله التقييم.

    stale = لا قيمة صالحة واحدة (التقييم يتجاهل التمركز كله).
    ignored = هناك ما تُجوهل: قيمة واحدة على الأقل أقدم من السقف أو بلا وقت بيانات.
    """
    now = now or datetime.now(timezone.utc)
    rows = []
    for symbol, metric, stamp in _metric_stamps(doc):
        age = None if stamp is None else (now - stamp).total_seconds() / 3600.0
        rows.append({
            "symbol": symbol,
            "metric": metric,
            "source": ((doc.get("symbols") or {}).get(symbol, {}).get("sources") or {}).get(metric),
            "as_of": stamp.isoformat(timespec="seconds") if stamp else None,
            "age_hours": None if age is None else round(age, 2),
            "fresh": age is not None and age < max_age_hours,
        })
    usable = [row for row in rows if row["fresh"]]
    stale = [row for row in rows if not row["fresh"]]
    return {
        "max_age_hours": max_age_hours,
        "fetched_at": (doc or {}).get("fetched_at"),
        "checked_at": now.isoformat(timespec="seconds"),
        "metrics": rows,
        "usable_metrics": len(usable),
        "stale_metrics": stale,
        "age_hours": round(max(row["age_hours"] for row in usable), 2) if usable else None,
        "stale": not usable,
        "ignored": bool(stale) or not usable,
    }


def metric_fresh(doc, symbol, metric, now=None, max_age_hours=MAX_AGE_HOURS):
    """هل قيمة هذا المقياس لهذا الرمز صالحة (أحدث من السقف)؟ الغياب ليس صلاحية."""
    entry = ((doc or {}).get("symbols") or {}).get(symbol) or {}
    if entry.get(metric) is None:
        return False
    raw = (entry.get("as_of") or {}).get(metric) or (doc or {}).get("fetched_at")
    try:
        stamp = _utc(raw)
    except (TypeError, ValueError):
        return False
    now = now or datetime.now(timezone.utc)
    return (now - stamp).total_seconds() < max_age_hours * 3600


def ignore_line(doc, fresh=None):
    """سطر عربي صريح يشرح ما تجاهله التقييم، أو None لو لا شيء تُجوهل."""
    fresh = fresh or freshness(doc)
    if not fresh["ignored"]:
        return None
    if fresh["stale"]:
        return ("بيانات التمركز أقدم من %d ساعة (آخر بيانات %s)؛ تجاهلها التقييم ولم تُستخدم في أي درجة."
                % (fresh["max_age_hours"], (doc or {}).get("fetched_at") or "غير معروفة"))
    parts = ["%s %s (%s، عمرها %.1f ساعة)" % (METRIC_AR.get(row["metric"], row["metric"]), row["symbol"],
                                              row["as_of"] or "بلا وقت", row["age_hours"] or 0.0)
             for row in fresh["stale_metrics"]]
    return ("%d قيمة تمركز أقدم من %d ساعة تجاهلها التقييم: %s."
            % (len(fresh["stale_metrics"]), fresh["max_age_hours"], "؛ ".join(parts[:6])))


def log_ignored(state, doc, fresh=None, now=None):
    """يسجّل التجاهل في الحالة وفي سجل التشغيل (stdout يذهب إلى سجل GitHub Actions)."""
    fresh = fresh or freshness(doc, now=now)
    line = ignore_line(doc, fresh)
    if line is None:
        return None
    if isinstance(state, dict):
        log = state.get("positioning_ignored")
        if not isinstance(log, list):
            log = state["positioning_ignored"] = []
        log.append({
            "ts": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"),
            "fetched_at": (doc or {}).get("fetched_at"),
            "max_age_hours": fresh["max_age_hours"],
            "whole_feed_stale": fresh["stale"],
            "stale_metrics": [{"symbol": row["symbol"], "metric": row["metric"],
                               "source": row["source"], "as_of": row["as_of"],
                               "age_hours": row["age_hours"]}
                              for row in fresh["stale_metrics"]],
            "line": line,
        })
        del log[:-IGNORED_LOG_MAX]
    print("positioning_stale %s" % line)
    return line


FNG_AR = {"Extreme Fear": "خوف شديد", "Fear": "خوف", "Neutral": "محايد",
          "Greed": "طمع", "Extreme Greed": "طمع شديد"}

SOURCE_AR = {"binance_vision": "أرشيف Binance Vision اليومي", "okx": "OKX حية"}


def summary_lines(doc):
    """سطور عربية قصيرة للتقرير ولأسئلة المستشارين."""
    if not doc or doc.get("available") is False:
        return [(doc or {}).get("note") or "بيانات التمركز غير متاحة."]
    lines = []
    for symbol, entry in sorted((doc.get("symbols") or {}).items()):
        sources = entry.get("sources") or {}
        parts = []
        if entry.get("funding_rate") is not None:
            proxy = " (بديل مؤشر العلاوة)" if sources.get("funding_rate") == "binance_vision" else ""
            parts.append("تمويل %+.3f%%%s" % (entry["funding_rate"] * 100, proxy))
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
    if providers:
        lines.append("مصدر بيانات التمركز: %s." % "، ".join(
            SOURCE_AR.get(provider, provider) for provider in sorted(providers)))
    if doc.get("oldest_data_as_of"):
        lines.append("أقدم قيمة مستخدمة بتاريخ %s، وأحدثها %s." % (
            doc["oldest_data_as_of"], doc.get("data_as_of") or "—"))
    note = ignore_line(doc)
    if note:
        lines.append(note)
    if doc.get("stale_note"):
        lines.append(doc["stale_note"])
    return lines
