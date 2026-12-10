"""استراتيجيات ورقية إضافية: ارتداد للمتوسط، اختراق، تدوير زخم، مرشح التمويل، وشبكة افتراضية.

تعمل كآراء موسومة (وسم strat_*) تمر بنفس بوابات المجلس والمخاطر والانضباط،
فتُنفذ ورقياً فقط إذا اجتمع عليها المجلس، ويُسجل وسمها في الصفقة لمراجعتها
على حدة آخر الشهر. الشبكة دفتر افتراضي منفصل يعمل من أسعار المراقبة الربع ساعية.
كل شيء محاكاة ورقية، لا تنفيذ حقيقي.
"""

from . import advisors, config, positioning

STRATEGY_NAMES_AR = {
    "strat_meanrev": "ارتداد للمتوسط",
    "strat_breakout": "اختراق قمم",
    "strat_rotation": "تدوير الزخم",
    "strat_funding": "مرشح التمويل",
}

GRID_LEVELS = (0.01, 0.02, 0.03)   # مستويات الشبكة حول مرساة اليوم
GRID_LOT_USD = 10.0                # حجم اللوت الافتراضي بالدولار
GRID_MAX_LOTS = 6
GRID_FEE_PCT = 0.001               # رسوم افتراضية لكل طرف


def _closes(snapshot, symbol):
    entry = (snapshot.get("symbols") or {}).get(symbol) or {}
    return [row["close"] for row in (entry.get("history") or []) if row.get("close")]


def _symbols_with_data(snapshot):
    out = []
    for market, spec in config.MARKETS.items():
        for symbol in spec["symbols"]:
            if len(_closes(snapshot, symbol)) >= 25:
                out.append((market, symbol))
    return out


def _meanrev(snapshot, state):
    out = []
    for market, symbol in _symbols_with_data(snapshot):
        values = _closes(snapshot, symbol)
        base = advisors.sma(values, 20)
        vol = advisors.atr_pct(values, 14)
        if base is None or vol is None or base <= 0:
            out.append(advisors.Opinion("strat_meanrev", symbol, 0.0, 0.0,
                                        "لا بيانات كافية للارتداد."))
            continue
        gap = values[-1] / base - 1.0
        band = max(vol * 1.5, 0.01)
        if gap <= -band:
            out.append(advisors.Opinion("strat_meanrev", symbol, 0.5, 0.4,
                                        "السعر أدنى متوسطه العشرين بـ %.1f%%؛ مرشح ارتداد." % (gap * 100)))
        elif gap >= band:
            out.append(advisors.Opinion("strat_meanrev", symbol, -0.5, 0.35,
                                        "السعر أعلى متوسطه العشرين بـ %.1f%%؛ تمدد مفرط." % (gap * 100)))
        else:
            out.append(advisors.Opinion("strat_meanrev", symbol, 0.0, 0.0,
                                        "السعر داخل نطاقه المعتاد حول المتوسط."))
    return out


def _breakout(snapshot, state):
    out = []
    for market, symbol in _symbols_with_data(snapshot):
        values = _closes(snapshot, symbol)
        window = values[-21:-1]
        if len(window) < 20:
            out.append(advisors.Opinion("strat_breakout", symbol, 0.0, 0.0,
                                        "لا بيانات كافية للاختراق."))
            continue
        top = max(window)
        if values[-1] > top:
            out.append(advisors.Opinion("strat_breakout", symbol, 0.6, 0.45,
                                        "إغلاق أعلى من قمم عشرين يوماً السابقة."))
        else:
            out.append(advisors.Opinion("strat_breakout", symbol, 0.0, 0.0,
                                        "لا اختراق؛ السعر دون قمم عشرين يوماً."))
    return out


def _rotation(snapshot, state):
    out = []
    candidates = []
    for symbol in config.MARKETS["crypto"]["symbols"]:
        values = _closes(snapshot, symbol)
        change = advisors.pct_change(values, 14) if len(values) >= 25 else None
        if change is not None:
            candidates.append((symbol, change))
    if len(candidates) < 2:
        return [advisors.Opinion("strat_rotation", "MARKET", 0.0, 0.0,
                                 "لا بيانات كافية للتدوير.")]
    candidates.sort(key=lambda item: item[1], reverse=True)
    leader, change = candidates[0]
    out.append(advisors.Opinion("strat_rotation", leader, 0.4, 0.35,
                                "أقوى زخم بين العملات الرقمية: %+.1f%% في أربعة عشر يوماً." % (change * 100)))
    for symbol, _lag in candidates[1:]:
        out.append(advisors.Opinion("strat_rotation", symbol, 0.0, 0.0,
                                    "ليس قائد الزخم هذا الأسبوع."))
    return out


def _funding(snapshot, state):
    """مرشح التمويل: يقرأ التمويل من بيانات التمركز، ويسقط أي قيمة أقدم من 24 ساعة.

    10 ديسمبر 2026: الحارس هنا في مسار التقييم نفسه، لا في التقرير وحده. قيمة
    تمويل عمرها ثلاثة أيام لا تدخل أي درجة؛ يُكتب سبب التجاهل في الرأي نفسه
    فيظهر في التقرير وفي سجل القرار، ويُسجَّل مرة كل دورة في state/positioning_ignored.
    """
    doc = snapshot.get("positioning") or {}
    symbols = doc.get("symbols") or {}
    out = []
    for symbol in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        if not _closes(snapshot, symbol):
            continue
        entry = symbols.get(symbol) or {}
        rate = entry.get("funding_rate")
        if rate is not None and not positioning.metric_fresh(doc, symbol, "funding_rate"):
            as_of = (entry.get("as_of") or {}).get("funding_rate") or doc.get("fetched_at") or "غير معروف"
            out.append(advisors.Opinion("strat_funding", symbol, 0.0, 0.0,
                                        "تمويل %s بتاريخ %s أقدم من %d ساعة؛ تجاهله التقييم." % (
                                            symbol, as_of, positioning.MAX_AGE_HOURS)))
            continue
        if rate is None:
            out.append(advisors.Opinion("strat_funding", symbol, 0.0, 0.0,
                                        "لا بيانات تمويل متاحة."))
            continue
        if rate <= -0.0005:
            out.append(advisors.Opinion("strat_funding", symbol, 0.4, 0.3,
                                        "تمويل سالب بوضوح (%.3f%%): البيع مدفوع الأجر، ميل انعكاسي شرائي." % (rate * 100)))
        elif rate >= 0.001:
            out.append(advisors.Opinion("strat_funding", symbol, -0.4, 0.3,
                                        "تمويل مرتفع (%.3f%%): الشراء مدفوع الأجر ومزدحم، حذر." % (rate * 100)))
        else:
            out.append(advisors.Opinion("strat_funding", symbol, 0.0, 0.0,
                                        "تمويل ضمن النطاق الطبيعي (%.3f%%)." % (rate * 100)))
    return out


def strategy_opinions(snapshot, state):
    return {
        "strat_meanrev": _meanrev(snapshot, state),
        "strat_breakout": _breakout(snapshot, state),
        "strat_rotation": _rotation(snapshot, state),
        "strat_funding": _funding(snapshot, state),
    }


def tags_for(votes, action):
    """وسوم الاستراتيجيات الفاعلة المؤيدة لاتجاه القرار."""
    sign = 1 if action == "BUY" else -1
    tags = []
    for vote in votes:
        if vote.advisor.startswith("strat_") and vote.active and vote.stance * sign > 0:
            tags.append(vote.advisor)
    return tags


# ---------------------------------------------------------------------------
# الشبكة الافتراضية على أسعار المراقبة الربع ساعية (دفتر منفصل تماماً)
# ---------------------------------------------------------------------------
def grid_update(state, prices, now):
    """يحدّث الشبكة الافتراضية على BTCUSDT من أسعار المراقبة. يرجع قائمة أحداث جديدة."""
    price = prices.get("BTCUSDT")
    if not price:
        return []
    grid = state.setdefault("grid", {"anchor": None, "date": None, "lots": [], "realized_usd": 0.0, "events": 0})
    day = now.date().isoformat()
    if grid.get("date") != day or not grid.get("anchor"):
        grid["date"] = day
        grid["anchor"] = price
        grid["lots"] = []
    anchor = grid["anchor"]
    last = grid.get("last_price")
    events = []
    if last:
        for level in GRID_LEVELS:
            lower = anchor * (1 - level)
            upper = anchor * (1 + level)
            if last > lower >= price and len(grid["lots"]) < GRID_MAX_LOTS:
                qty = GRID_LOT_USD / lower
                grid["lots"].append({"level": -level, "price": lower, "qty": qty})
                grid["events"] += 1
                events.append("شراء شبكي افتراضي عند %.2f (مستوى -%.0f%%)" % (lower, level * 100))
            for lot in list(grid["lots"]):
                target = anchor * (1 - lot["level"] - 0.01)
                if last < target <= price:
                    pnl = lot["qty"] * (target - lot["price"]) - 2 * GRID_FEE_PCT * GRID_LOT_USD
                    grid["realized_usd"] += pnl
                    grid["lots"].remove(lot)
                    grid["events"] += 1
                    events.append("بيع شبكي افتراضي عند %.2f، نتيجة %+.2f$" % (target, pnl))
    grid["last_price"] = price
    return events


def dca_baseline(snapshot, days=30, per_day_usd=10.0):
    """مقارنة مرجعية: لو اشتريت بمبلغ ثابت يومياً طوال الفترة المتاحة في اللقطة."""
    values = _closes(snapshot, "BTCUSDT")
    if len(values) < days + 1:
        return None
    window = values[-days:]
    units = sum(per_day_usd / price for price in window if price > 0)
    invested = per_day_usd * days
    value_now = units * values[-1]
    return {
        "days": days,
        "per_day": per_day_usd,
        "invested": invested,
        "value_now": value_now,
        "return_pct": (value_now / invested - 1.0) if invested else None,
    }


def review(state):
    """مراجعة شهرية لكل نوع: الصفقات المغلقة حسب الوسم + الشبكة الافتراضية."""
    buckets = {}
    for trade in state.get("closed", []):
        tags = trade.get("strategy") or ["panel"]
        for tag in tags:
            name = STRATEGY_NAMES_AR.get(tag, "قرار المجلس" if tag == "panel" else tag)
            bucket = buckets.setdefault(name, {"n": 0, "wins": 0, "pnl": 0.0})
            bucket["n"] += 1
            bucket["pnl"] += trade.get("pnl", 0.0)
            if trade.get("pnl", 0.0) > 0:
                bucket["wins"] += 1
    grid = state.get("grid") or {}
    return {
        "by_strategy": buckets,
        "grid": {"realized_usd": round(grid.get("realized_usd", 0.0), 2),
                 "open_lots": len(grid.get("lots") or []),
                 "events": grid.get("events", 0)},
    }
