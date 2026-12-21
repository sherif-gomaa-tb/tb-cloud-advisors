"""لوحة النتائج: مقارنة الأداء الورقي بهدف شهري، وتتبع أقصى هبوط.

كل الأرقام ورقية بالكامل. الهدف (10% شهرياً) طموح جداً تاريخياً، ولوحتنا
تعرضه للمقارنة فقط ولا تعد بتحقيقه. خط "المليون دولار" وخط "50% شهرياً"
للعرض فقط حتى تكون الأرقام التي يراها المستخدم في مكانها الصحيح:
خيال مرجعي، لا خطة.
"""

from datetime import date

from . import config

SCOREBOARD = {
    "target_monthly_pct": 0.10,   # هدف المستخدم المعتمد: 10% شهرياً
    "max_drawdown_pct": 0.10,     # حد أقصى مقبول للهبوط قبل التنبيه
    "dream_monthly_pct": 0.50,    # خط عرض فقط: 50% شهرياً
    "dream_target_usd": 1000000.0,  # خط عرض فقط: مليون دولار
}


def _parse(day):
    try:
        return date.fromisoformat(str(day)[:10])
    except (ValueError, TypeError):
        return None


def _combined(by_currency, usd_egp):
    egp = float(by_currency.get("EGP", 0.0))
    usd = float(by_currency.get("USD", 0.0))
    if usd_egp:
        return egp + usd * usd_egp
    return None


def _start_capital(usd_egp):
    egp = 0.0
    usd = 0.0
    for spec in config.MARKETS.values():
        if spec["currency"] == "EGP":
            egp += spec["capital"]
        else:
            usd += spec["capital"]
    if usd_egp:
        return egp + usd * usd_egp, egp, usd
    return None, egp, usd


def live_totals(state):
    """حقوق كل عملة من markets، وهي اللي الدورة والمراقب بيحدّثوها كل تِك.

    20 ديسمبر 2026: equity_history سجل يومي (نقطة لكل يوم)، مش رقم اللحظة.
    "الآن" يُقرأ من markets، وده اللي بيستخدمه التقرير."""
    totals = {}
    for market, spec in config.MARKETS.items():
        book = (state.get("markets") or {}).get(market) or {}
        try:
            value = float(book.get("equity"))
        except (TypeError, ValueError):
            continue
        totals[spec["currency"]] = totals.get(spec["currency"], 0.0) + value
    return totals


def build(state, today, usd_egp=None, live=None):
    """يعيد قاموساً جاهزاً للعرض في التقرير. usd_egp سعر صرف مرجعي للعرض فقط.

    live: حقوق كل عملة الآن (scoreboard.live_totals). لما تُبعت، "القيمة الآن"
    تُقرأ من markets مع وقت العلامات، وequity_history يفضل للسجل اليومي والذروة
    وحدها. من غيرها السلوك القديم كما هو (آخر سطر في السجل).
    """
    board = state.setdefault("scoreboard", {})
    start_date = board.get("start_date")
    if not start_date:
        start_date = today
        board["start_date"] = today

    history = state.get("equity_history") or []
    start_combined, start_egp, start_usd = _start_capital(usd_egp)
    start_point = {"date": start_date, "by_currency": {"EGP": start_egp, "USD": start_usd}}
    points = [start_point] + [row for row in history if row.get("by_currency")]

    current = None
    peak = None
    for row in points:
        value = _combined(row["by_currency"], usd_egp)
        if value is None:
            continue
        current = value
        peak = value if peak is None else max(peak, value)

    # 20 ديسمبر 2026: "الآن" من markets مش من آخر سطر في السجل اليومي، فالرقم
    # على التقرير يبقى اللحظة الحقيقية مش إمبارح لحد ما دورة المساء تكتب سطر اليوم.
    live_combined = _combined(live, usd_egp) if live else None
    last = history[-1] if history and isinstance(history[-1], dict) else None
    if live_combined is not None:
        current = live_combined
        peak = live_combined if peak is None else max(peak, live_combined)

    elapsed = 0
    start_day = _parse(start_date)
    today_day = _parse(today)
    if start_day and today_day:
        elapsed = max(0, (today_day - start_day).days)

    target = None
    on_track = None
    if start_combined and current is not None:
        target = start_combined * ((1 + SCOREBOARD["target_monthly_pct"]) ** (elapsed / 30.0))
        on_track = current >= target if elapsed > 0 else None

    drawdown = None
    drawdown_breach = False
    if peak and current is not None and peak > 0:
        drawdown = min(0.0, current / peak - 1.0)
        drawdown_breach = abs(drawdown) > SCOREBOARD["max_drawdown_pct"]

    dream_lines = []
    if start_combined:
        # سنة كاملة بمعدل الهدف: (1.1)^12 ≈ 3.14 أضعاف
        year_multiple = (1 + SCOREBOARD["target_monthly_pct"]) ** 12
        dream_lines.append("لو تحقق هدف 10%% شهرياً مركبة سنة كاملة: %.1f أضعاف رأس المال (حساب رياضي، لا توقع)." % year_multiple)
        dream_lines.append("لو تحقق 50%% شهرياً (وهو أعلى من أي سجل استثماري موثق طويل): %.0f ضعفاً في سنة — رقم للعرض فقط وليس خطة."
                           % ((1 + SCOREBOARD["dream_monthly_pct"]) ** 12))
        if SCOREBOARD["dream_target_usd"]:
            months = 0
            value = start_combined
            goal = SCOREBOARD["dream_target_usd"] * (usd_egp or 1.0)
            while value < goal and months < 1200:
                value *= 1 + SCOREBOARD["target_monthly_pct"]
                months += 1
            dream_lines.append("هدف المليون دولار بمعدل 10%% شهرياً مركبة: نحو %d شهراً (%.1f سنوات) من رأس المال الورقي الحالي — للعرض فقط."
                               % (months, months / 12.0))

    return {
        "start_date": start_date,
        "elapsed_days": elapsed,
        "has_rate": bool(usd_egp),
        "usd_egp": usd_egp,
        "current": current,
        # 20 ديسمبر 2026: من فين جه رقم "الآن"، ووقت العلامات اللي اتقرأ بيها.
        "current_source": "markets" if live_combined is not None else "equity_history",
        "current_by_currency": dict(live) if live else None,
        "as_of": (state.get("marks") or {}).get("as_of"),
        "last_row": ({"date": last.get("date"),
                      "by_currency": last.get("by_currency")}
                     if last else None),
        "start": start_combined,
        "by_currency": {"EGP": start_egp, "USD": start_usd},
        "target_now": target,
        "target_pct": SCOREBOARD["target_monthly_pct"],
        "on_track": on_track,
        "drawdown": drawdown,
        "drawdown_limit": SCOREBOARD["max_drawdown_pct"],
        "drawdown_breach": drawdown_breach,
        "dream_lines": dream_lines,
    }
