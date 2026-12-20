"""تقرير يومي بالعربية: Markdown للقراءة السريعة، وHTML للعرض في المتصفح."""

import html
from datetime import datetime

from . import arbitrage, config, knowledge, learning, learning_view, positioning, scoreboard, scoring, strategies, wallets


def _fmt(value, digits=2):
    if value is None:
        return "—"
    return ("{:,." + str(digits) + "f}").format(value)


ACTION_AR = {"BUY": "شراء", "SELL": "بيع (مركز قصير)", "HOLD": "انتظار"}
SIDE_AR = {"long": "طويل", "short": "قصير"}


def _action_ar(action):
    return ACTION_AR.get(action, action)


def _totals_text(by_currency):
    names = {"EGP": "جنيه", "USD": "دولار"}
    parts = ["%s %s" % (_fmt(value), names.get(code, code)) for code, value in sorted(by_currency.items())]
    return " + ".join(parts) if parts else "—"


def _pct(value):
    if value is None:
        return "—"
    return "%.1f%%" % (value * 100)


def _win_lines(summ):
    """سطور نسبة الفوز: ثلاثة أرقام مفصولة، ولا رقم مدموج وحده أبداً.

    19 ديسمبر 2026: الرقم المدموج (49%) كان يخفي أن النظام نفسه عند 25.4%،
    لأن الإغلاق البشري (97% على 33 صفقة) كان محسوباً معه في نفس النسبة.
    """
    def part(label, rate, wins, closed, pnl):
        return "%s: %s (%d/%d، صافي %s)" % (
            label, _pct(rate) if rate is not None else "—", wins, closed, _fmt(pnl))

    return ["- نسبة الفوز — " + " | ".join([
        part("النظام وحده", summ["win_rate_system"], summ["wins_system"],
             summ["closed_system"], summ["pnl_system"]),
        part("الإغلاق البشري وحده", summ["win_rate_human"], summ["wins_human"],
             summ["closed_human"], summ["pnl_human"]),
        part("الاثنان معاً", summ["win_rate"], summ["wins_system"] + summ["wins_human"],
             summ["closed_trades"], summ["pnl_system"] + summ["pnl_human"]),
    ])]


def _floor_lines(state):
    """الأرضية وسقف التعرض: رقم واحد لكل منهما، بأسماء صريحة.

    19 ديسمبر 2026: كان في ثلاثة تعاريف متعارضة للأرضية (8% من رأس المال،
    85% من أساس 6 ديسمبر، وسقف تعرض 40/100/85). هنا تُعرض مرة واحدة: أرضية
    الحقوق هي الأرضية، وقفل الحارس طبقة تانية تحتها بمسافة، وسقف التعرض واحد.
    """
    from . import guard
    floor_pct = config.DISCIPLINE["halt_drawdown_pct"]
    lines = ["## الأرضية وسقف التعرض (رقم واحد لكل منهما)", ""]
    lines.append("> أرضية الحقوق = %.0f%% تحت رأس مال كل كتاب، وهي وحدها التي توقف الدخول. "
                 "قفل الحارس طبقة تانية تحتها بمسافة، لا أرضية بديلة. سقف التعرض واحد لكل الكتب."
                 % (floor_pct * 100))
    lines.append("")
    lines.append("| الكتاب | رأس المال | أرضية الحقوق (%.0f%% تحت) | قفل الحارس (طبقة تانية) | المسافة بينهما |"
                 % (floor_pct * 100))
    lines.append("| --- | --- | --- | --- | --- |")
    for market, spec in sorted(config.MARKETS.items(), key=lambda kv: 0 if kv[0] == "crypto" else 1):
        capital = float(spec["capital"])
        floor = capital * (1 - floor_pct)
        latch = float(guard.LATCH_LEVEL.get(market) or 0.0)
        lines.append("| %s | %s %s | %s %s | %s %s | %s %s |" % (
            spec["name_ar"], _fmt(capital), spec["currency"],
            _fmt(floor), spec["currency"], _fmt(latch), spec["currency"],
            _fmt(floor - latch), spec["currency"]))
    lines.append("")
    cap = guard.EXPOSURE_CAP * 100
    override = (config.MARKET_LIMITS.get("egx") or {}).get("max_exposure_pct")
    cap_text = "سقف التعرض: %.0f%% من رأس مال كل كتاب" % cap
    if override is not None:
        cap_text += " (والمصري بحد أضيق مقصود %.0f%%)" % (override * 100)
    lines.append("- " + cap_text + ".")
    lines.append("")
    return lines


def _decision_rows(decisions, limit=25):
    """يختار صفوف جدول القرارات: المنفَّذة أولاً ثم أعلى الانتظار درجة، ويعيد (الصفوف، عدد المخفي)."""
    acted = [d for d in decisions if d.action in ("BUY", "SELL")]
    holds = sorted([d for d in decisions if d.action not in ("BUY", "SELL")],
                   key=lambda d: -abs(d.net_score))
    rows = _crypto_first(acted, lambda d: d.symbol) + holds[:max(0, limit - len(acted))]
    return rows, max(0, len(decisions) - len(rows))


def _crypto_first(items, symbol_of):
    crypto = set(config.MARKETS.get("crypto", {}).get("symbols", []))
    return sorted(items, key=lambda item: 0 if symbol_of(item) in crypto else 1)


def _learning_lines(state, today):
    view = learning_view.build(state, today)
    out = ["## ماذا تعلّم المستشارون", "",
           "> " + view["note"], "",
           "- أيام سجل التعلّم المحفوظة: %d. %s" % (view["history_days"], learning_view.sample_text(view))]
    if not view["has_7d"]:
        out.append("- اتجاهات 7 و30 يوماً لم تظهر بعد: السجل بدأ مع هذه النسخة وما زال قصيراً.")
    out += ["", "| المستشار | آراء مقيّمة | أصاب | النسبة | آخر 7 أيام | آخر 30 يوماً | الوزن الآن | الوزن قبل 7 أيام |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |"]

    def win(w):
        if w is None:
            return "لا سجل كافٍ"
        return "%d من %d" % (w["hits"], w["n"]) if w["n"] else "لا آراء"
    for row in view["rows"]:
        out.append("| %s | %d | %d | %s | %s | %s | %.2f | %s |" % (
            row["name"], row["n"], row["hits"],
            _pct(row["rate"]) if row["rate"] is not None else "—",
            win(row["w7"]), win(row["w30"]), row["weight"],
            "%.2f" % row["weight_7d_ago"] if row["weight_7d_ago"] is not None else "لا سجل كافٍ"))
    out.append("")
    if view["weight_moves"]:
        out.append("- أكبر تغيّر في الأوزان خلال 7 أيام: " + "، ".join(
            "%s من %.2f إلى %.2f" % (m["name"], m["before"], m["now"]) for m in view["weight_moves"]))
    elif view["has_7d"]:
        out.append("- لم تتغير الأوزان خلال 7 أيام.")
    if view["new_lessons_since_last_snapshot"] is not None:
        out.append("- دروس جديدة منذ اللقطة السابقة: %d. الدروس النشطة الآن: %d." % (
            max(0, view["new_lessons_since_last_snapshot"]), view["active_lessons"]))
    out.append("")
    return out




def _exit_quality_lines(state, result):
    """جودة تنفيذ الخروج: منفَّذ على سعر حقيقي، مقدَّر، أو بلا سعر.

    19 ديسمبر 2026 (المرحلة 3): 45 صفقة وقف كلها بين -1.02R و-1.11R، لأن الوقف كان
    بيتنفذ على سعر الوقف بالظبط دايماً. الأرقام دي كانت متفائلة، والأرقام الجديدة
    هتبان أوحش — وده الصح. الثلاث حالات تُعرض منفصلة ولا تُخلط.
    """
    labels = [("confirmed", "منفَّذ على علامة مؤكدة"),
              ("estimated", "خروج مقدَّر (آخر علامة معروفة)"),
              ("unpriced", "خروج بلا سعر (مستثنى من R)"),
              (None, "قبل الإصلاح (تنفيذ على سعر الوقف — غير مُقاس)")]
    closed = state.get("closed") or []
    today_counts = (result or {}).get("exit_fills") or {}
    lines = ["## جودة تنفيذ الخروج (منفَّذ / مقدَّر / بلا سعر)", ""]
    lines.append("> الوقف يتنفذ على السعر اللي كسره فعلاً، لا على رقم الوقف. "
                 "الحالات الثلاث منفصلة ولا تُجمع في رقم واحد.")
    lines.append("")
    lines.append("| الحالة | إغلاقات اليوم | إجمالي السجل |")
    lines.append("| --- | --- | --- |")
    for key, label in labels:
        if key is None:   # صفقات قبل 19 ديسمبر 2026: مالهاش exit_fill، اتنفذت على سعر الوقف
            total = sum(1 for trade in closed if not trade.get("exit_fill"))
            lines.append("| %s | — | %d |" % (label, total))
            continue
        total = sum(1 for trade in closed if trade.get("exit_fill") == key)
        lines.append("| %s | %d | %d |" % (label, int(today_counts.get(key) or 0), total))
    lines.append("")
    unmeasured = state.get("unmeasured_stops") or {}
    if unmeasured:
        lines.append("- مراكز بوقف غير مُقاس الآن (الرمز غايب عن اللقطة ومفيش له سعر): %d — %s. "
                     "المركز ما يفضلش معلّق أكتر من دورة؛ الدورة التانية تقفله بلا سعر." % (
                         len(unmeasured), "، ".join(sorted(unmeasured))))
    else:
        lines.append("- مراكز بوقف غير مُقاس الآن: لا شيء.")
    excluded = [trade for trade in closed if trade.get("r_excluded")]
    if excluded:
        lines.append("- صفقات مستثناة من متوسط R (بلا سعر): %d." % len(excluded))
    lines.append("")
    return lines


def _manual_lane_lines(state, result):
    """التعلم من الإغلاق البشري: قياس منفصل، لا يمس الأوزان التشغيلية.

    19 ديسمبر 2026 (طلب صريح من شريف عبر Main): النظام يتعلم من الصفقات اللي
    كسبناها بإيدنا، وبسؤال له جواب: الأوزان اتغيرت كذا بصفقات بشرية، وأثرها على
    القرار كان كذا.
    """
    from . import learning
    lanes = state.get("learning_lanes") or {}
    lines = ["## التعلم من الإغلاق البشري (قياس منفصل)", ""]
    lines.append("> مساران مستقلان: أوزان من صفقات قفلها النظام، وأوزان من صفقات قفلها إنسان. "
                 "الأوزان التشغيلية تفضل من مسارها المعتاد، والمسار البشري قياس: بيقول لنا "
                 "إيه اللي كان هيتغير لو تعلمنا من الإغلاق البشري وحده.")
    lines.append("")
    manual = lanes.get(learning.LANE_MANUAL) or {}
    system = lanes.get(learning.LANE_SYSTEM) or {}
    if not manual and not system:
        lines.append("- المساران لسه فاضيين: مفيش صفقة مغلقة دخلت التعلّم بعد.")
        lines.append("")
        return lines
    lines.append("| المسار | صفقات دخلت التعلّم | صافي | آخر صفقة |")
    lines.append("| --- | --- | --- | --- |")
    for lane in learning.LANES:
        bucket = lanes.get(lane) or {}
        lines.append("| %s | %d | %s | %s |" % (
            learning.LANE_NAMES_AR[lane], int(bucket.get("trades") or 0),
            _fmt(bucket.get("pnl") or 0.0), bucket.get("last") or "—"))
    lines.append("")

    operational = state.get("weights") or {}
    manual_weights = manual.get("weights") or {}
    if manual_weights:
        rows = []
        for advisor, name in config.ADVISORS:
            now = float(operational.get(advisor, 1.0))
            lane_value = float(manual_weights.get(advisor, 1.0))
            rows.append((name, now, lane_value, lane_value - now))
        rows.sort(key=lambda row: -abs(row[3]))
        lines.append("| المستشار | الوزن التشغيلي | وزن مسار الإغلاق البشري | الفرق |")
        lines.append("| --- | --- | --- | --- |")
        for name, now, lane_value, diff in rows[:8]:
            lines.append("| %s | %.3f | %.3f | %+.3f |" % (name, now, lane_value, diff))
        lines.append("")
    effect = (result or {}).get("manual_lane_effect") or {}
    if effect:
        changed = effect.get("changed") or []
        lines.append("- أثر المسار البشري على قرارات هذه الدورة: %d رمز اتقاس، منهم %d كان "
                     "قرارهم هيتغير لو الأوزان جت من الإغلاق البشري وحده%s." % (
                         int(effect.get("scored") or 0), len(changed),
                         (" (" + "، ".join(changed[:8]) + ")") if changed else ""))
    recent = [row for row in (state.get("learning_ledger") or []) if row.get("lane") == learning.LANE_MANUAL][-5:]
    if recent:
        lines.append("- آخر صفقات بشرية دخلت التعلّم: " + "، ".join(
            "%s %s (%s)" % (row.get("date"), row.get("symbol"),
                            ("%+.2f" % row.get("pnl", 0.0))) for row in recent))
    lines.append("")
    return lines


def _shadow_lines(state, result):
    """مسار الظل: تجميع العائلات جانباً، والقرار الحقيقي كما هو.

    19 ديسمبر 2026، المرحلة 1 من الخيار (ج). الأرقام هنا من الدورات الحقيقية،
    لا من محاكاة. لو القرار الحقيقي اتغيّر تحت الظل، ده فشل في الكود لا نجاح.
    """
    from . import shadow
    record = (result or {}).get("shadow") or {}
    if not record.get("enabled"):
        return []
    lines = ["## مسار الظل (تجميع العائلات جانباً)", ""]
    if record.get("skipped"):
        lines.append("- %s" % record["skipped"])
        lines.append("")
        return lines
    if record.get("error"):
        lines.append("- **فشل مسار الظل في هذه الدورة ولم يوقف التداول:** %s" % record["error"])
        lines.append("")
        return lines
    counts = record.get("counts") or {}
    lines.append("> القرار الحقيقي لم يتغيّر: نفس الآراء، وتجميع العائلات محسوب بجواره فقط. "
                 "نداءات النموذج في مسار الظل: %d (فشل %d)." % (
                     int(record.get("calls") or 0), int(record.get("failed") or 0)))
    lines.append("")
    lines.append("- رموز قُيست: %d. قرار البوابة (الدرجة والاتفاق) كان سيتغير: %d%s." % (
        int(counts.get("scored") or 0), int(counts.get("would_change") or 0),
        (" (" + "، ".join(counts.get("changed_symbols") or []) + ")") if counts.get("changed_symbols") else ""))
    lines.append("- منها %d دخول جديد كان التجميع هيفتحه (المسار القديم كان هيوقف)، "
                 "و%d كان المسار القديم طالبه وأوقفه حارس — دي خارج حساب الجديد." % (
                     int(counts.get("new_entries") or 0), int(counts.get("blocked_elsewhere") or 0)))
    distribution = record.get("distribution") or {}
    if distribution.get("median") is not None:
        lines.append("- توزيع درجة الظل: أدنى %s، ربيع أول %s، وسيط %s، ربيع ثالث %s، أعلى %s، "
                     "متوسط المطلق %s." % (
                         _fmt(distribution.get("min"), 3), _fmt(distribution.get("p25"), 3),
                         _fmt(distribution.get("median"), 3), _fmt(distribution.get("p75"), 3),
                         _fmt(distribution.get("max"), 3), _fmt(distribution.get("mean_abs"), 3)))
    lines.append("")
    thresholds = record.get("thresholds") or {}
    if thresholds:
        lines.append("| العتبة | رموز تمر | منها قراره يتغير |")
        lines.append("| --- | --- | --- |")
        for key in sorted(thresholds, key=lambda item: -float(item)):
            bucket = thresholds[key] or {}
            lines.append("| %s | %d | %d |" % (key, int(bucket.get("pass") or 0),
                                               int(bucket.get("change") or 0)))
        lines.append("")
    total = shadow.totals(state)
    if total and total.get("cycles"):
        lines.append("- تراكمي على %d دورة: %d رمزاً قُيس، %d قراراً كان سيتغير (%s من الرموز)." % (
            total["cycles"], total["scored"], total["would_change"],
            ("%.0f%%" % (total["change_rate"] * 100)) if total.get("change_rate") is not None else "—"))
        lines.append("")
    return lines


def _mark_stamp(value):
    """وقت علامات الأسعار بشكل مقروء (UTC). لا شيء لو مش مسجل."""
    text = str(value or "").strip()
    if len(text) < 16:
        return None
    return text[:16].replace("T", " ")


def _value_now_lines(view):
    """سطر "القيمة الآن" من markets مع وقت العلامة، وسطر آخر نقطة في السجل اليومي.

    20 ديسمبر 2026: equity_history سجل يومي (نقطة لكل يوم). رقم "الآن" يُقرأ من
    رصيد الكتب في markets، وهو اللي الدورة والمراقب بيحدّثوه كل تِك.
    """
    live = view.get("current_by_currency") or {}
    stamp = _mark_stamp(view.get("as_of"))
    lines = []
    if live:
        parts = " + ".join("%s %s" % (_fmt(live[code]), name)
                           for code, name in (("EGP", "جنيه"), ("USD", "دولار")) if code in live)
        if view.get("current") is not None:
            lines.append("- القيمة الورقية الآن: %s جنيه مدمجة (%s، بسعر صرف مرجعي %.2f للدولار، للعرض فقط)."
                         % (_fmt(view["current"]), parts, view["usd_egp"]))
        else:
            lines.append("- القيمة الورقية الآن: %s." % parts)
        lines.append("- الرقم ده من رصيد الكتب في markets مع آخر علامة أسعار %s (UTC)، مش من آخر سطر في السجل اليومي."
                     % (stamp or "بلا وقت مسجل"))
    last = view.get("last_row") or {}
    if last.get("date"):
        daily = last.get("by_currency") or {}
        lines.append("- آخر نقطة في السجل اليومي (خط الأيام): %s، %s جنيه + %s دولار." % (
            last["date"], _fmt(daily.get("EGP")), _fmt(daily.get("USD"))))
    return lines


def _scoreboard_lines(state, today):
    board = state.get("scoreboard") or {}
    # 20 ديسمبر 2026: "الآن" من markets (اللي بتتحدث كل تِك)، والسجل اليومي للخط بس.
    view = scoreboard.build(state, today, board.get("usd_egp"),
                            live=scoreboard.live_totals(state))
    now_lines = _value_now_lines(view)
    lines = ["## لوحة النتائج (ورقية، مقارنة بهدف)", ""]
    if not view["has_rate"]:
        lines.append("سعر صرف الدولار المرجعي غير متاح اليوم، فالمقارنة بالهدف معروضة بالجنيه فقط وبلا دمج للمحفظتين.")
        lines.append("- رأس المال الورقي الابتدائي بالجنيه: %s جنيه." % _fmt(view["by_currency"]["EGP"]))
        lines.extend(now_lines)
        lines.append("")
        return lines
    lines.append("- بدأ العد: %s (منذ %d يوماً). رأس المال الورقي الابتدائي المدمج: %s جنيه (بسعر صرف مرجعي %.2f للدولار، للعرض فقط)." % (
        view["start_date"], view["elapsed_days"], _fmt(view["start"]), view["usd_egp"]))
    lines.extend(now_lines)
    if view["target_now"] is not None:
        relation = "أعلى من المسار المستهدف" if view["on_track"] else "دون المسار المستهدف"
        lines.append("- مسار هدف 10%% شهرياً عند هذا اليوم: %s جنيه. المحفظة %s." % (_fmt(view["target_now"]), relation))
    if view["drawdown"] is not None:
        warn = " تجاوز حد 10%% المتفق عليه — راجع المخاطرة." if view["drawdown_breach"] else ""
        lines.append("- أقصى هبوط من القمة حتى الآن: %.1f%%.%s" % (abs(view["drawdown"]) * 100, warn))
    if view["dream_lines"]:
        lines.append("")
        lines.append("أرقام مرجعية للعرض فقط (ليست خطة ولا توقعاً ولا وعداً):")
        for line in view["dream_lines"]:
            lines.append("- " + line)
    lines.append("")
    return lines


def _positioning_lines(snapshot):
    doc = snapshot.get("positioning")
    lines = ["## بيانات التمركز والمشاعر (مصادر عامة، بلا مفاتيح)", ""]
    if not doc:
        lines.append("لم تُجلب بيانات تمركز في هذه الدورة (بيانات عينة أو الميزة مغلقة).")
        lines.append("")
        return lines
    for line in positioning.summary_lines(doc):
        lines.append("- " + line)
    lines.append("")
    lines.append("هذه بيانات مشاعر وتمركز عامة للعرض والسياق فقط، وقد تتأخر أو تتوقف؛ لا تنفيذ مبنياً عليها وحدها.")
    lines.append("")
    return lines


def _arbitrage_lines():
    summary = arbitrage.recent_summary()
    lines = ["## مراقبة فروق المنصات (عرض فقط، لا تنفيذ أبداً)", ""]
    if not summary.get("scans"):
        lines.append(summary.get("note") or "لا يوجد سجل فروق بعد؛ تعمل المراقبة مع فحص الأسعار كل ربع ساعة.")
        lines.append("")
        return lines
    best = summary.get("best_gross") or {}
    net = summary.get("best_net") or {}
    lines.append("- فحوص آخر 24 ساعة: %d. أكبر فرق إجمالي: %s %.3f%% (شراء من %s وبيع في %s)." % (
        summary["scans"], best.get("coin", "—"), best.get("gross_pct", 0.0),
        best.get("buy_at", "—"), best.get("sell_at", "—")))
    lines.append("- أكبر فرق صافٍ بعد الرسوم والنقل: %.3f%%. %s" % (net.get("net_pct", 0.0), summary.get("fees_note", "")))
    if summary.get("positive_seen"):
        lines.append("- ظهر فرق موجب بعد الرسوم في آخر 24 ساعة. حتى لو ظهر، تنفيذه الحقيقي يحتاج حسابات ممولة وسرعة ونقلاً، وهذا البرنامج لا ينفذ أبداً.")
    else:
        lines.append("- لم يظهر أي فرق موجب بعد الرسوم في آخر 24 ساعة، وهذا هو المتوقع عادة: الفروق شبه معدومة بعد التكاليف.")
    lines.append("")
    return lines


def _wallet_lines():
    summary = wallets.summary()
    lines = ["## العناوين العامة المراقبة (قراءة فقط)", ""]
    if not summary.get("configured"):
        lines.append("لا توجد عناوين مهيأة. أضف عنوان بيتكوين عاماً من الإعدادات ليظهر رصيده هنا (قراءة فقط، بلا أي تحكم بالعنوان).")
        lines.append("")
        return lines
    lines.append("| العنوان | الرصيد (BTC) | التغير منذ الفحص السابق | عدد المعاملات |")
    lines.append("| --- | --- | --- | --- |")
    for row in summary.get("rows", []):
        short = row["address"][:8] + "…" + row["address"][-6:]
        change = row.get("change_sats")
        change_text = ("+%.8f" % (change / 1e8)) if change and change > 0 else ("%.8f" % (change / 1e8) if change is not None else "—")
        lines.append("| %s | %s | %s | %d |" % (short, wallets.fmt_btc(row.get("balance_sats")), change_text, row.get("tx_count") or 0))
    lines.append("")
    lines.append("قراءة من السلسلة العامة فقط. لا يستطيع البرنامج الإرسال من أي عنوان ولا التحكم به.")
    lines.append("")
    return lines


def _strategy_lines(state, snapshot):
    review = strategies.review(state)
    lines = ["## مراجعة الاستراتيجيات الورقية (شهرية التراكم)", ""]
    if review["by_strategy"]:
        lines.append("| النوع | صفقات مغلقة | رابحة | الصافي الورقي |")
        lines.append("| --- | --- | --- | --- |")
        for name, bucket in sorted(review["by_strategy"].items()):
            lines.append("| %s | %d | %d | %s |" % (name, bucket["n"], bucket["wins"], _fmt(bucket["pnl"])))
        lines.append("")
        lines.append("كل صفقة تحمل وسم الاستراتيجية التي أيّدتها؛ صفقة بلا استراتيجية مؤيدة تُحسب «قرار المجلس». العينة الصغيرة لا تثبت تفوق أي نوع.")
    else:
        lines.append("لا صفقات مغلقة موسومة بعد؛ تتراكم المراجعة مع أول صفقة تُغلق.")
    grid = review["grid"]
    if grid["events"]:
        lines.append("")
        lines.append("- الشبكة الافتراضية (دفتر منفصل على أسعار المراقبة): %d حدثاً، %d لوتاً مفتوحاً، صافٍ محقق %s دولاراً." % (
            grid["events"], grid["open_lots"], _fmt(grid["realized_usd"])))
    baseline = strategies.dca_baseline(snapshot)
    if baseline:
        lines.append("- مقارنة مرجعية: شراء بيتكوين بـ%.0f دولاراً يومياً آخر %d يوماً كان سيصبح %s دولاراً مقابل %s منفقة (%+.1f%%). مرجع للمقارنة فقط، ليس توصية." % (
            baseline["per_day"], baseline["days"], _fmt(baseline["value_now"]),
            _fmt(baseline["invested"]), (baseline["return_pct"] or 0) * 100))
    lines.append("")
    return lines


def _closed_today_line(result, state):
    """سطر إغلاقات اليوم: إغلاقات الدورة + إغلاقات المراقبة اللحظية بين الدورات.

    كان السطر يعدّ إغلاقات الدورة وحدها، فيقرأ القارئ «صفر إغلاقات» في يوم
    أُغلق فيه أربعة عشر مركزاً بوقف الخسارة بين دورتين."""
    intraday_today = [entry for entry in (state.get("intraday_closed") or [])
                      if entry.get("date") == result["date"]]
    total = len(result.get("closed") or []) + len(intraday_today)
    suffix = (" (منها %d أُغلقت بين الدورات)" % len(intraday_today)) if intraday_today else ""
    return "- مراكز مغلقة اليوم: %d%s" % (total, suffix)


def build_markdown(result):
    state = result["state"]
    snapshot = result["snapshot"]
    decisions = result["decisions"]
    lines = []
    if result.get("cycle") == "midday":
        lines.append("# تقرير دورة منتصف اليوم (العملات الرقمية والبورصة المصرية) — %s" % result["date"])
    else:
        lines.append("# تقرير مجلس المستشارين — %s" % result["date"])
    lines.append("")
    source = "بيانات حية من الإنترنت" if snapshot.get("source") == "live" else "بيانات عينة محلية (وضع تجريبي، ليست أسعاراً حقيقية)"
    mode = result.get("mode", "live")
    mode_text = "تشغيل حي على بيانات حقيقية" if mode == "live" else "تشغيل تجريبي على بيانات عينة"
    lines.append("الوضع: %s. مصدر البيانات: %s. وقت اللقطة: %s." % (mode_text, source, snapshot.get("as_of", "—")))
    lines.append("")
    lines.append("> كل ما في هذا التقرير محاكاة ورقية. لا يوجد تنفيذ حقيقي ولا اتصال بأي منصة تداول.")
    lines.append("")

    buys = [d for d in decisions if d.action == "BUY"]
    sells = [d for d in decisions if d.action == "SELL"]
    lines.append("## ملخص اليوم")
    lines.append("")
    lines.append("- قرارات شراء: %d" % len(buys))
    lines.append("- قرارات بيع (مراكز قصيرة): %d" % len(sells))
    lines.append("- صفقات ورقية منفذة: %d" % len(result["executed"]))
    lines.append(_closed_today_line(result, state))
    lines.append("- إجمالي المحفظة الورقية: %s" % _totals_text(result.get("equity_by_currency") or {}))
    lines.append("")

    lines.append("## قرارات المجلس")
    lines.append("")
    lines.append("| الرمز | القرار | الدرجة الصافية | الحجم المقترح | وقف الخسارة | السبب |")
    lines.append("| --- | --- | --- | --- | --- | --- |")
    # v0.8.2: مع 100 عملة لا يُطبع جدول كامل. الصفقات أولاً، ثم أعلى الانتظار درجةً، والباقي يُعدّ فقط.
    shown, hidden = _decision_rows(decisions, limit=25)
    for decision in shown:
        lines.append("| %s | %s | %.2f | %s | %s | %s |" % (
            decision.symbol,
            _action_ar(decision.action),
            decision.net_score,
            _fmt(decision.notional) if decision.notional else "—",
            _pct(decision.stop_pct) if decision.stop_pct else "—",
            decision.reason.replace("|", "/"),
        ))
    if hidden:
        lines.append("")
        lines.append("> جدول القرارات مختصر: أُخفيت %d قرارات انتظار بدرجات أقل (كل الرموز فُحصت: %d)."
                     % (hidden, len(decisions)))
    lines.append("")

    lines.append("## حالة طبقة النموذج")
    lines.append("")
    status = result.get("model_status") or {}
    if status.get("configured"):
        lines.append("- النموذج مهيأ ومستخدم في هذا التشغيل.")
        ok = [row for row in status.get("advisors", []) if row.get("ok")]
        failed = [row for row in status.get("advisors", []) if not row.get("ok")]
        lines.append("- آراء ناجحة من النموذج: %d، ومحاولات فاشلة: %d." % (len(ok), len(failed)))
        lines.append("- عدد استدعاءات النموذج: %d." % status.get("calls", 0))
        quality = status.get("quality") or {}
        if quality:
            lines.append("- جودة اللجنة: %d من %d خانة رأي فشلت (%.1f%%)، منها %d من المزود و%d بلا بيانات كافية؛ %d من %d خبيراً بلا رأي صالح؛ أقل عدد آراء على رمز %d (الوسيط %d)."
                         % (quality.get("failed", 0), quality.get("slots", 0), quality.get("failed_pct", 0.0),
                            quality.get("failed_provider", 0), quality.get("failed_no_data", 0),
                            len(quality.get("advisors_silent") or []), quality.get("advisors", 0),
                            quality.get("min_opinions", 0), quality.get("median_opinions", 0)))
            if quality.get("reduced_panel"):
                lines.append("- لجنة ناقصة في هذه الدورة (%s). بوابة جودة اللجنة تمنع فتح أي صفقة جديدة (قاعدة المالك، 7 ديسمبر 2026)."
                             % ("، ".join(quality.get("advisors_silent") or []) or "أقل من كامل العدد"))
        controller_status = status.get("controller") or {}
        if controller_status.get("used"):
            lines.append("- القرار النهائي من مدير النموذج بعد اجتياز التحقق.")
        else:
            lines.append("- مدير النموذج لم يُستخدم: %s. القرار من القواعد الحتمية."
                         % (controller_status.get("error") or "غير مفعّل"))
        for row in failed[:5]:
            lines.append("- فشل %s على %s: %s" % (row.get("advisor"), row.get("symbol"), row.get("error")))
        rejected = (controller_status.get("rejected") or [])
        for row in rejected[:5]:
            lines.append("- قرار مرفوض: %s (%s)" % (row.get("item"), row.get("error")))
    else:
        lines.append("- النموذج غير مهيأ في هذا التشغيل (%s)." % (status.get("note") or "لا مفتاح ولا اسم نموذج"))
        lines.append("- كل الآراء والقرارات في هذا التقرير من قواعد حتمية، وليست من نموذج لغوي.")
    lines.append("")

    gate = result.get("entry_gate") or {}
    if gate.get("applied"):
        silent_count = int(gate.get("silent_count") or 0)
        panel_size = int(gate.get("panel_size") or 10)
        max_silent = int(gate.get("max_silent_advisors") or 3)
        failed_pct = float(gate.get("failed_pct") or 0.0)
        max_failed = float(gate.get("max_failed_pct") or 20.0)
        panel_state = "منعت كل دخول جديد" if gate.get("panel_blocked") else "مرّت"
        lines.append("- بوابة جودة اللجنة: %s — خبير غايب %d من %d (الحد %d)، وخانات فاشلة %.1f%% (الحد %.0f%%)%s."
                     % (panel_state, silent_count, panel_size, max_silent, failed_pct, max_failed,
                        ("؛ الخبراء الغائبون: " + "، ".join(gate.get("silent_advisors") or []))
                        if silent_count else ""))
        if gate.get("blocked_count"):
            for item in (gate.get("blocked") or [])[:8]:
                lines.append("- منع %s [%s]: آراء الخبراء %d من إجمالي %d."
                             % (item.get("symbol"), item.get("code"), item.get("votes") or 0,
                                item.get("votes_all") or 0))
        if "failed_slots_gt_20" in (gate.get("quality_flags") or []):
            lines.append("- تنبيه جودة: نسبة الخانات الفاشلة %.1f%% فوق الحد %.0f%% (ما بتمنعش لوحدها)."
                         % (failed_pct, max_failed))
        streak = int(gate.get("degraded_streak") or 0)
        streak_limit = int(gate.get("degraded_streak_threshold") or 3)
        if streak >= streak_limit:
            lines.append("- تنبيه: اللجنة منقوصة %d دورات متتالية (الحد %d خبراء غائبين) — البوابة تمنع كل دخول جديد، ومحتاجة مراجعة." % (streak, max_silent))
    lines.append("")

    inactive = []
    for advisor, items in result.get("opinions", {}).items():
        if any(opinion.active for opinion in items):
            continue
        reason = items[0].reason if items else "لا بيانات."
        inactive.append((config.ADVISOR_NAMES_AR.get(advisor, advisor), reason))
    if inactive:
        lines.append("## من لم يشارك اليوم")
        lines.append("")
        for name, reason in inactive:
            lines.append("- %s: %s" % (name, reason))
        lines.append("")

    if result["executed"]:
        lines.append("## الصفقات الورقية المنفذة")
        lines.append("")
        lines.append("| الرمز | الاتجاه | الكمية | سعر الدخول | وقف الخسارة | الهدف |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for position in result["executed"]:
            lines.append("| %s | %s | %s | %s | %s | %s |" % (
                position["symbol"], SIDE_AR.get(position.get("side", "long"), ""),
                _fmt(position["qty"], 6), _fmt(position["entry"], 4),
                _fmt(position["stop"], 4), _fmt(position["target"], 4)))
        lines.append("")

    if result["closed"]:
        lines.append("## مراكز مغلقة اليوم")
        lines.append("")
        lines.append("| الرمز | الدخول | الخروج | الربح/الخسارة | معامل R | السبب |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for trade in result["closed"]:
            lines.append("| %s | %s | %s | %s | %.2f | %s |" % (
                trade["symbol"], _fmt(trade["entry"], 4), _fmt(trade["exit"], 4),
                _fmt(trade["pnl"]), trade["r"], trade["exit_reason"]))
        lines.append("")

    lines.append("## المراكز المفتوحة")
    lines.append("")
    if state["positions"]:
        lines.append("| الرمز | الاتجاه | الكمية | الدخول | الوقف | الهدف | تاريخ الفتح |")
        lines.append("| --- | --- | --- | --- | --- | --- | --- |")
        for position in state["positions"]:
            lines.append("| %s | %s | %s | %s | %s | %s | %s |" % (
                position["symbol"], SIDE_AR.get(position.get("side", "long"), ""),
                _fmt(position["qty"], 6), _fmt(position["entry"], 4),
                _fmt(position["stop"], 4), _fmt(position["target"], 4), position["opened"]))
    else:
        lines.append("لا توجد مراكز مفتوحة.")
    lines.append("")

    lines.append("## المحفظة")
    lines.append("")
    lines.append("| السوق | النقد | قيمة المراكز | الإجمالي |")
    lines.append("| --- | --- | --- | --- |")
    for market, spec in sorted(config.MARKETS.items(), key=lambda kv: 0 if kv[0] == "crypto" else 1):
        cash = state["markets"][market]["cash"]
        equity = state["markets"][market]["equity"]
        lines.append("| %s | %s %s | %s %s | %s %s |" % (
            spec["name_ar"], _fmt(cash), spec["currency"],
            _fmt(equity - cash), spec["currency"],
            _fmt(equity), spec["currency"]))
    lines.append("")

    lines.extend(_floor_lines(state))
    lines.extend(_exit_quality_lines(state, result))

    lines.extend(_scoreboard_lines(state, result["date"]))
    lines.extend(_positioning_lines(snapshot))
    lines.extend(_arbitrage_lines())
    lines.extend(_wallet_lines())
    lines.extend(_strategy_lines(state, snapshot))

    lines.append("## تقييم يومي لكل مستشار (قياس فقط)")
    lines.append("")
    lines.append("> كل رأي فاعل يُقارن بحركة السعر حتى الدورة التالية. هذا قياس على بيانات قصيرة، لا يغيّر القرارات ولا الأوزان، ولا يثبت مهارة ولا ربحاً.")
    lines.append("")
    lines.append("| المستشار | آراء مُقيَّمة | أصاب | النسبة |")
    lines.append("| --- | --- | --- | --- |")
    for row in scoring.table(state):
        if not row["voter"]:
            lines.append("| %s | ضابط، لا يصوّت | — | — |" % row["name"])
        else:
            lines.append("| %s | %d | %d | %s |" % (row["name"], row["n"], row["hits"],
                                                   _pct(row["rate"]) if row["rate"] is not None else "—"))
    lines.append("")

    lines.extend(_learning_lines(state, result["date"]))
    lines.extend(_manual_lane_lines(state, result))
    lines.extend(_shadow_lines(state, result))

    lib = knowledge.library_status()
    lines.append("## مكتبة المعرفة (ملاحظات التحليل الفني)")
    lines.append("")
    if lib["enabled"] and lib["count"]:
        since = (state.get("knowledge") or {}).get("enabled_since", result["date"])
        lines.append("مفعّلة: %d ملاحظة أصلية قصيرة من كتابتنا (لا نصوص كتب)، تُرفق بأسئلة المستشارين السبعة أصحاب الآراء بالنموذج منذ %s. لا يتعلم النموذج منها بشكل دائم؛ تُقرأ من جديد كل دورة." % (lib["count"], since))
        lines.append("")
        lines.append("القياس الصادق: جدول دقة المستشارين أدناه هو الذي سيُظهر خلال الأسابيع القادمة هل تحسّنت الدقة بعد إضافة الملاحظات أم لا. إن لم يظهر فرق، سنقول ذلك بوضوح ويمكن إغلاق المكتبة من الإعدادات.")
    else:
        lines.append("مغلقة: المستشارون يعملون بدون ملاحظات مرجعية (تُفعّل من الإعدادات).")
    lines.append("")

    intraday = [e for e in (state.get("intraday_closed") or []) if e.get("date") == result["date"]]
    if intraday:
        lines.append("## إغلاقات المراقبة اللحظية اليوم (عملات رقمية، ورقي)")
        lines.append("")
        lines.append("أُغلقت بين الدورات عند وقف الخسارة أو الهدف الحاليين، وبنفس الرسوم والانزلاق. تُحتسب في التعلّم كأي صفقة مغلقة.")
        lines.append("")
        for entry in intraday:
            lines.append("- %s: %s، النتيجة %s (%s R)" % (entry["symbol"], entry["reason"], _fmt(entry["pnl"]), _fmt(entry["r"])))
        lines.append("")

    lines.append("## أداء المستشارين وأوزانهم")
    lines.append("")
    lines.append("إدارة المخاطر والانضباط والمراجع ضوابط لا تصوّت على الاتجاه، لذلك لا يظهر لها عدد آراء.")
    lines.append("")
    lines.append("| المستشار | الوزن | عدد الآراء | الآراء الصحيحة | الدقة |")
    lines.append("| --- | --- | --- | --- | --- |")
    for row in learning.accuracy_table(state):
        lines.append("| %s | %.2f | %d | %d | %s |" % (
            row["name"], row["weight"], row["votes"], row["correct"],
            _pct(row["accuracy"]) if row["accuracy"] is not None else "—"))
    lines.append("")

    windows = result.get("windows") or {}
    if windows:
        lines.append("## ساعات السوق اليوم")
        lines.append("")
        for market, label in windows.items():
            lines.append("- %s: %s" % (config.MARKETS.get(market, {}).get("name_ar", market), label))
        deferred = result.get("deferred") or []
        if deferred:
            lines.append("")
            lines.append("إشارات جاهزة لكن خارج ساعات السوق: %d (لم تُنفّذ، تُترك للجلسة القادمة)." % len(deferred))
        lines.append("")

    missing = snapshot.get("errors", [])
    if missing:
        lines.append("## بيانات ناقصة اليوم")
        lines.append("")
        for item in missing:
            lines.append("- %s: %s" % (item["symbol"], item["error"]))
        lines.append("")
        lines.append("المستشار المسؤول عن أي رمز ناقص امتنع عن التوصية بدلاً من التخمين.")
        lines.append("")

    from . import lessons as _l, provenance as _p
    summ = _l.summary(state)
    lines.append("## سجل الأخطاء والدروس (قواعد حتمية، ليس تعلماً بنموذج)")
    lines.append("")
    lines.append("- صفقات مغلقة: %d | متوسط R: %s | أخطاء مسجلة: %d | دروس نشطة: %d" % (
        summ["closed_trades"],
        summ["avg_r"] if summ["avg_r"] is not None else "—",
        summ["mistakes_logged"], summ["active_lessons"]))
    lines.extend(_win_lines(summ))
    for lesson in state.get("lessons", [])[-5:]:
        lines.append("- درس: منع %s (%s) حتى %s. السبب: %s" % (lesson["symbol"], lesson["side"], lesson["until"], lesson["reason"]))
    gate = (state.get("candidate_log") or [None])[-1]
    if gate:
        lines.append("- بوابة تحديث الأوزان (تقييم على صفقات محجوبة): %s" % gate.get("reason", ""))
    lines.append("- الدروس تقيّد فقط ولا تضمن عدم تكرار الخطأ ولا الربح.")
    lines.append("")
    prov = _p.build(state, result.get("mode", "live") if isinstance(result, dict) else "live")
    lines.append("## بصمة إعادة الإنتاج")
    lines.append("")
    lines.append("- النسخة %s | نوع البيانات: %s | بصمة بيانات العينة: %s | بصمة الإعدادات: %s" % (
        prov["version"], prov["data_kind"], prov["sample_data_sha256"], prov["config_sha256"]))
    lines.append("")

    lines.append("---")
    lines.append("أُنشئ هذا التقرير آلياً بواسطة النسخة %s من نظام رجل الأعمال والمستشارين." % config.VERSION)
    return "\n".join(lines)


HTML_STYLE = """
:root { color-scheme: dark; }
body { font-family: system-ui, -apple-system, "Segoe UI", Tahoma, sans-serif; background: #0e1217;
       color: #e8edf3; margin: 0; padding: 24px; direction: rtl; line-height: 1.7; }
main { max-width: 960px; margin: 0 auto; background: #171d25; border: 1px solid #2a3441; padding: 28px 32px; border-radius: 16px; }
h1 { font-size: 26px; margin: 0 0 8px; color: #f3f7fb; }
h2 { font-size: 19px; margin: 28px 0 10px; color: #f3f7fb; border-right: 4px solid #2fb58a; padding-right: 10px; }
p.meta { color: #9aa7b6; margin: 0 0 16px; }
table { width: 100%; border-collapse: collapse; margin: 8px 0 16px; font-size: 14px; }
th, td { text-align: right; padding: 8px 10px; border-bottom: 1px solid #2a3441; vertical-align: top; }
th { color: #9aa7b6; font-weight: 600; }
.note { background: #1d2530; border-radius: 10px; padding: 12px 14px; color: #9aa7b6; font-size: 14px; }
footer { color: #9aa7b6; font-size: 13px; margin-top: 24px; }
"""


def build_html(result):
    markdown = build_markdown(result)
    body = []
    table_open = False
    for line in markdown.splitlines():
        if table_open and not line.startswith("| "):
            body.append("</table>")
            table_open = False
        if line.startswith("# "):
            body.append("<h1>%s</h1>" % html.escape(line[2:]))
        elif line.startswith("## "):
            if table_open:
                body.append("</table>")
                table_open = False
            body.append("<h2>%s</h2>" % html.escape(line[3:]))
        elif line.startswith("> "):
            body.append('<p class="note">%s</p>' % html.escape(line[2:]))
        elif line.startswith("| "):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if set("".join(cells)) <= set("- "):
                continue
            if not table_open:
                body.append("<table>")
                table_open = True
                body.append("<tr>" + "".join("<th>%s</th>" % html.escape(c) for c in cells) + "</tr>")
            else:
                body.append("<tr>" + "".join("<td>%s</td>" % html.escape(c) for c in cells) + "</tr>")
        elif line.startswith("- "):
            body.append("<p>• %s</p>" % html.escape(line[2:]))
        elif line.strip() == "---":
            if table_open:
                body.append("</table>")
                table_open = False
        elif line.strip():
            body.append("<p>%s</p>" % html.escape(line))
    if table_open:
        body.append("</table>")
    return (
        "<!doctype html><html lang=\"ar\" dir=\"rtl\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        "<title>تقرير مجلس المستشارين — %s</title><style>%s</style></head>"
        "<body><main>%s<footer>محاكاة ورقية فقط. لا تنفيذ حقيقي ولا اتصال بمنصة تداول.</footer></main></body></html>"
        % (html.escape(result["date"]), HTML_STYLE, "\n".join(body))
    )


def write_reports(result, mode="live", cycle="full"):
    directory = config.REPORT_DIR / mode
    directory.mkdir(parents=True, exist_ok=True)
    stamp = result["date"] if cycle == "full" else "%s-midday" % result["date"]
    markdown_path = directory / ("%s.md" % stamp)
    html_path = directory / ("%s.html" % stamp)
    with markdown_path.open("w", encoding="utf-8") as handle:
        handle.write(build_markdown(result))
    with html_path.open("w", encoding="utf-8") as handle:
        handle.write(build_html(result))
    return markdown_path, html_path


def latest_report_path(mode="live", suffix="md"):
    directory = config.REPORT_DIR / mode
    if not directory.exists():
        return None
    files = sorted(directory.glob("*.%s" % suffix))
    return files[-1] if files else None


def latest_report_text(mode="live"):
    path = latest_report_path(mode, "md")
    if path is None:
        return None
    return path.read_text(encoding="utf-8")
