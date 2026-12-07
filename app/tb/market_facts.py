"""أرقام الخبراء الثلاثة للسوق المصري والعالمي (شريف، 7 ديسمبر 2026، رسالة 74558575).

كل رقم هنا محسوب من مصدر موجود ومعروف:
- السعر والتاريخ من لقطة السوق نفسها.
- الأساسيات (مكرر الربح، ربحية السهم، الإيرادات، العائد على حقوق الملكية،
  المديونية، القطاع، الحجم ومتوسط 10 أيام) من ماسح TradingView المصري.
- الدولار وعائد السند من ماسح TradingView العام.

الغائب يبقى None ويُكتب «غير متاح» في النص، ولا يُخترع رقم مكانه: الخبير يقول
محايد بصفر بدل أن يخمّن. هذا الملف لا يغيّر أي قاعدة تداول.
"""
from . import advisors, config

EGX_SYMBOLS = list(config.MARKETS["egx"]["symbols"])
GLOBAL_SYMBOLS = list(config.MARKETS["global"]["symbols"])

FUNDAMENTAL_KEYS = ("market_cap", "pe", "eps", "revenue", "roe", "debt_to_equity", "sector",
                    "volume", "avg_volume_10d")


def symbols():
    """كل رموز الخبراء الثلاثة: المصري ثم العالمي."""
    return list(EGX_SYMBOLS) + list(GLOBAL_SYMBOLS)


def _history(snapshot, symbol):
    entry = (snapshot or {}).get("symbols", {}).get(symbol) or {}
    closes = [point.get("close") for point in entry.get("history") or [] if point.get("close")]
    return entry, closes


def _weight(state, symbol):
    """وزن المركز الحالي من كتابه، من حقل notional لا من الرصيد ناقص النقد."""
    positions = (state or {}).get("positions") or []
    markets = (state or {}).get("markets") or {}
    mine = [p for p in positions if p.get("symbol") == symbol]
    if not mine:
        return 0.0, 0
    market = mine[0].get("market")
    equity = float((markets.get(market) or {}).get("equity") or 0.0)
    notional = sum(abs(float(p.get("notional") or 0.0)) for p in mine)
    return (notional / equity if equity > 0 else 0.0), len(mine)


def build(snapshot, state, fundamentals=None, macro=None):
    """حقائق كل رمز مصري/عالمي، ونص جاهز لكل خبير."""
    facts = {}
    for symbol in symbols():
        entry, closes = _history(snapshot, symbol)
        market = "egx" if symbol in EGX_SYMBOLS else "global"
        weight, count = _weight(state, symbol)
        price = entry.get("price")
        prev = entry.get("prev_close")
        try:
            change = (float(price) / float(prev)) - 1.0 if price and prev else None
        except (TypeError, ValueError, ZeroDivisionError):
            change = None
        row = {
            "symbol": symbol,
            "market": market,
            "price": price,
            "change_pct": change,
            "price_src": entry.get("price_src"),
            "price_date": entry.get("price_date"),
            "history_days": len(closes),
            "sma20": advisors.sma(closes, 20),
            "sma50": advisors.sma(closes, 50),
            "rsi14": advisors.rsi(closes),
            "atr_pct": advisors.atr_pct(closes),
            "chg_5d": advisors.pct_change(closes, 5),
            "chg_20d": advisors.pct_change(closes, 20),
            "position_weight": round(weight, 4),
            "position_count": count,
        }
        if market == "egx":
            found = (fundamentals or {}).get(symbol) or {}
            for key in FUNDAMENTAL_KEYS:
                row[key] = found.get(key)
            row["fundamentals_available"] = any(found.get(key) is not None
                                                for key in ("pe", "eps", "revenue", "roe"))
        facts[symbol] = row
    return {"symbols": facts, "macro": dict(macro or {}), "coverage": coverage(facts, macro)}


def coverage(facts, macro=None):
    """ما توفّر فعلاً من بيانات، ليظهر في جودة اللجنة لا في التخمين."""
    egx = [row for row in facts.values() if row["market"] == "egx"]
    glob = [row for row in facts.values() if row["market"] == "global"]
    return {
        "egx_symbols": len(egx),
        "global_symbols": len(glob),
        "egx_with_fundamentals": sum(1 for row in egx if row.get("fundamentals_available")),
        "egx_without_fundamentals": [row["symbol"] for row in egx
                                     if not row.get("fundamentals_available")],
        "with_history": sum(1 for row in facts.values() if row["history_days"] >= 20),
        "macro_available": bool((macro or {}).get("dxy") or (macro or {}).get("us10y")),
    }


def _num(value, digits=2, suffix=""):
    if value is None:
        return "غير متاح"
    try:
        return ("%." + str(digits) + "f") % float(value) + suffix
    except (TypeError, ValueError):
        return "غير متاح"


def _big(value):
    """رقم كبير بالعربية: مليار أو مليون، و«غير متاح» عند الغياب."""
    if value is None:
        return "غير متاح"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "غير متاح"
    if abs(number) >= 1e9:
        return "%.1f مليار" % (number / 1e9)
    if abs(number) >= 1e6:
        return "%.1f مليون" % (number / 1e6)
    return "%.0f" % number


def _pct(value):
    if value is None:
        return "غير متاح"
    return "%+.2f%%" % (float(value) * 100.0)


def render(facts, symbol, advisor_id=None):
    """نص أرقام رمز واحد للخبير. لا يخترع شيئاً: كل سطر إما رقم محسوب أو «غير متاح»."""
    row = (facts or {}).get("symbols", {}).get(symbol)
    if not row:
        return None
    market_ar = "مصري" if row["market"] == "egx" else "عالمي"
    lines = ["الرمز: %s (%s) — السعر %s، تغير اليوم %s، مصدر السعر %s بتاريخ %s" % (
        symbol, market_ar, _num(row.get("price"), 2), _pct(row.get("change_pct")),
        row.get("price_src") or "غير متاح", row.get("price_date") or "غير متاح")]
    if row["history_days"] >= 20:
        lines.append("الفني: متوسط 20 %s، متوسط 50 %s، RSI14 %s، ATR%% %s، تغير 5 أيام %s، تغير 20 يوماً %s، أيام التاريخ %d" % (
            _num(row.get("sma20")), _num(row.get("sma50")), _num(row.get("rsi14"), 1),
            _num(row.get("atr_pct"), 2), _pct(row.get("chg_5d")), _pct(row.get("chg_20d")),
            row["history_days"]))
    else:
        lines.append("الفني: التاريخ المتاح %d يوماً فقط (أقل من 20) — المؤشرات غير متاحة." % row["history_days"])
    if row["market"] == "egx":
        lines.append("الأساسيات: مكرر الربح %s، ربحية السهم %s، الإيرادات %s، العائد على حقوق الملكية %s%%, دين/حقوق %s، القطاع %s، القيمة السوقية %s، حجم التداول %s، متوسط 10 أيام %s" % (
            _num(row.get("pe")), _num(row.get("eps")), _big(row.get("revenue")),
            _num(row.get("roe"), 1), _num(row.get("debt_to_equity")),
            row.get("sector") or "غير متاح", _big(row.get("market_cap")),
            _big(row.get("volume")), _big(row.get("avg_volume_10d"))))
        if not row.get("fundamentals_available"):
            lines.append("تنبيه: المصدر رجع فراغاً لأرقام هذا السهم. إن لم تجد ما يكفي، قل محايد بدرجة صفر ولا تخترع رقماً.")
    lines.append("المركز الحالي: %.1f%% من الكتاب (%d مركز)." % (
        row.get("position_weight", 0.0) * 100.0, row.get("position_count", 0)))
    if row["market"] == "global":
        macro = (facts or {}).get("macro") or {}
        dxy = macro.get("dxy") or {}
        ten = macro.get("us10y") or {}
        lines.append("الماكرو: الدولار %s (%s اليوم)، عائد السند الأمريكي 10 سنوات %s (%s اليوم)." % (
            _num(dxy.get("level"), 3), _pct(dxy.get("change_pct")),
            _num(ten.get("level"), 3), _pct(ten.get("change_pct"))))
        if not dxy and not ten:
            lines.append("الماكرو: غير متاح الآن — التزم بالحياد بدرجة صفر ولا تخترع رقماً.")
    return "\n".join(lines)
