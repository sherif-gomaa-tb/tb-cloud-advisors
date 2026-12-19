"""مسار الظل: تجميع العائلات يُحسب بجوار القرار الحقيقي، والقرار الحقيقي لا يُلمس.

19 ديسمبر 2026، المرحلة 1 من اختيار Main للخيار (ج). قبل ما `FAMILY_AGGREGATION`
يُفتح لايف، محتاجين أرقام من الدورات الحقيقية لا من محاكاة: توزيع الدرجة الجديدة،
وكم رمزاً يمر عند كل عتبة، وكم قراراً كان هيتغير.

القواعد الصريحة من Main:
- صفر تغيير في التداول. لو `action` أو `notional` اتغيّروا، ده فشل مش نجاح.
- فشل مسار الظل ما يوقفش الدورة أبداً.
- يُسجَّل عدد نداءات الظل وفشلها. المرحلة 1 صفر نداءات: نفس الآراء، تجميع مختلف.

التخزين (بتصحيح Main): لكل رمز `old_score` و`new_score` و`would_action` فقط،
مش كل الحقول. التوزيع والجدول يكفيهم في `state["shadow_daily"]`.
"""

from . import advisors, config, families, panel

THRESHOLDS = (0.20, 0.15, 0.12, 0.10, 0.08, 0.06)
DAILY_KEEP = 60          # آخر 60 صف دورة (يومان في اليوم ≈ 30 يوماً)


def enabled():
    return bool(getattr(config, "SHADOW_PATH", False))


def _percentile(values, fraction):
    """النسبة المئوية بأقرب ترتيب (nearest-rank) على قائمة مرتّبة."""
    if not values:
        return None
    index = int(round(fraction * (len(values) - 1)))
    return values[max(0, min(len(values) - 1, index))]


def _distribution(values):
    if not values:
        return {"min": None, "p25": None, "median": None, "p75": None, "max": None, "mean_abs": None}
    ordered = sorted(values)
    return {
        "min": round(ordered[0], 3),
        "p25": round(_percentile(ordered, 0.25), 3),
        "median": round(_percentile(ordered, 0.50), 3),
        "p75": round(_percentile(ordered, 0.75), 3),
        "max": round(ordered[-1], 3),
        "mean_abs": round(sum(abs(value) for value in ordered) / len(ordered), 3),
    }


def _would_action(snapshot, symbol, net, agreement, active_count):
    """القرار الذي كانت القاعدة ستأخذه من الدرجة والاتفاق.

    يمر بنفس بوابات `panel.decide` التي يعتمد عليها التجميع: عدد الآراء، العتبة،
    الاتفاق، وحارس التمدد (لقطته لا تتأثر بالتجميع). حدود المخاطرة والانضباط
    وساعات السوق مستبعدة عن قصد: لا تعتمد على التجميع، ومقارنتها هنا كانت
    ستُنسب إليها تغييرات ليست منها.
    """
    decision_cfg = config.DECISION
    if active_count < decision_cfg["min_votes"]:
        return "HOLD"
    wants_long = net >= decision_cfg["min_net_score"]
    wants_short = decision_cfg["allow_short"] and net <= -decision_cfg["min_net_score"]
    if agreement < decision_cfg["min_agreement"] or not (wants_long or wants_short):
        return "HOLD"
    cap = decision_cfg.get("max_extension_pct")
    extension = panel.extension_pct(snapshot, symbol)
    if cap and extension is not None:
        if (wants_long and extension >= cap) or (wants_short and extension <= -cap):
            return "HOLD"
    return "BUY" if wants_long else "SELL"


def _levels(snapshot, state, symbol, action):
    """سعر الدخول والوقف والهدف لصفقة ظل، بنفس قواعد الصفقة الحقيقية.

    19 ديسمبر 2026 (طلب Main): «لكل قرار ظل كان هيدخل، سجّل سعر الدخول والوقف
    والهدف» — عشان نقدر نحسب نتيجة كل صفقة ظل بعد كذا يوم ونعرف إن العتبة
    الجديدة بتدخّل صفقات أحسن ولا أوحش. ده أهم من جدول العتبات على المدى الطويل.

    نفس مصدر الوقف الذي تستخدمه الصفقة الحقيقية (`advisors.risk_verdict`: تقلب
    14 يوماً × 2، محصور 1.5%–8%)، ونفس الانزلاق والهدف من `broker.open_position`.
    الحساب هنا قراءة فقط: لا يفتح مركزاً ولا يمسّ سيولة ولا حارساً.
    """
    entry = (snapshot.get("symbols", {}).get(symbol) or {}).get("price")
    if not entry:
        return {}
    market = panel._market_of(symbol) or ""
    book = (state.get("markets") or {}).get(market) or {}
    verdict = advisors.risk_verdict(snapshot, state, market, symbol,
                                    float(book.get("equity") or 0.0),
                                    float(book.get("cash") or 0.0))
    stop_pct = verdict.stop_pct
    slip = config.FEES["slippage_pct"]
    reward = config.RISK["reward_multiple"]
    if action == "SELL":
        entry_price = entry * (1 - slip)
        stop = entry_price * (1 + stop_pct)
        target = entry_price * (1 - stop_pct * reward)
        side = "short"
    else:
        entry_price = entry * (1 + slip)
        stop = entry_price * (1 - stop_pct)
        target = entry_price * (1 + stop_pct * reward)
        side = "long"
    return {"side": side, "entry": round(entry_price, 4),
            "stop": round(stop, 4), "target": round(target, 4)}


def entries(state):
    """كل صفقات الظل اللي كانت هتدخل، بتاريخها — للتحقق من نتيجتها لاحقاً.

    تُقرأ من سجلات الأيام المحفوظة. الصفقة الحقيقية ما بتتأثرش بأي منها.
    """
    rows = []
    for key in ("days", "midday_days", "intraday_days"):
        for day in state.get(key) or []:
            for row in ((day.get("shadow") or {}).get("symbols") or []):
                if row.get("would_action") in ("BUY", "SELL") and row.get("entry"):
                    rows.append({"date": day.get("date"), "cycle": day.get("cycle"),
                                 "symbol": row["symbol"], "side": row.get("side"),
                                 "entry": row.get("entry"), "stop": row.get("stop"),
                                 "target": row.get("target"),
                                 "score": row.get("new_score"),
                                 "action": row["would_action"]})
    return rows


def evaluate(opinions, decisions, state, snapshot, today, cycle):
    """يحسب مسار الظل للدورة. لا يغيّر قراراً ولا حالة تشغيلية."""
    record = {"enabled": True, "calls": 0, "failed": 0, "symbols": []}
    if families.enabled():
        # التجميع مفعّل أصلاً: القرار الحقيقي هو مسار العائلات، فما فيش ظل نضيفه.
        record["skipped"] = "التجميع بالعائلات مفعّل في القرار الحقيقي؛ لا مسار ظل."
        return record

    weights = panel.operational_weights(state)
    old_scored = panel.score_symbol(opinions, weights, aggregate=False)
    new_scored = panel.score_symbol(opinions, weights, aggregate=True)

    actual = {decision.symbol: decision.action for decision in decisions}
    rows = []
    old_scores, new_scores = [], []
    actual_actions, would_actions, old_gate_actions = {}, {}, {}
    threshold_counts = {("%.2f" % threshold): {"pass": 0, "change": 0} for threshold in THRESHOLDS}
    changed, new_entries, blocked_elsewhere = [], [], []
    for symbol in sorted(old_scored):
        if symbol not in snapshot.get("symbols", {}):
            continue
        old_net, old_votes = old_scored[symbol]
        new_net, new_votes = new_scored.get(symbol, (0.0, []))
        old_adjusted, old_agreement, _note = advisors.reviewer_adjust(
            old_net, [vote for vote in old_votes if vote.active])
        new_adjusted, new_agreement, _note2 = advisors.reviewer_adjust(
            new_net, [vote for vote in new_votes if vote.active])
        old_active = len([vote for vote in old_votes if vote.active])
        new_active = len([vote for vote in new_votes if vote.active])
        # قرارا البوابة (الدرجة والاتفاق) على المسارين: الفرق بينهما هو أثر التجميع
        # وحده. المقارنة بالقرار الحقيقي كانت تخلط أثر التجميع بأثر حدود المخاطرة
        # والانضباط وساعات السوق، وهي ما بتتأثرش بالتجميع أصلاً.
        old_gate = _would_action(snapshot, symbol, old_adjusted, old_agreement, old_active)
        would = _would_action(snapshot, symbol, new_adjusted, new_agreement, new_active)
        action = actual.get(symbol, "HOLD")
        row = {"symbol": symbol, "old_score": round(old_adjusted, 3),
               "new_score": round(new_adjusted, 3), "would_action": would}
        if would in ("BUY", "SELL"):
            row.update(_levels(snapshot, state, symbol, would))
        rows.append(row)
        old_scores.append(old_adjusted)
        new_scores.append(new_adjusted)
        actual_actions[action] = actual_actions.get(action, 0) + 1
        old_gate_actions[old_gate] = old_gate_actions.get(old_gate, 0) + 1
        would_actions[would] = would_actions.get(would, 0) + 1
        if would != old_gate:
            changed.append(symbol)
        if would in ("BUY", "SELL") and action not in ("BUY", "SELL"):
            if old_gate in ("BUY", "SELL"):
                # المسار القديم أرادها والحقيقي أوقفها بحارس: ليست من أثر التجميع
                blocked_elsewhere.append(symbol)
            else:
                new_entries.append(symbol)
        for threshold in THRESHOLDS:
            if abs(new_adjusted) >= threshold:
                threshold_counts["%.2f" % threshold]["pass"] += 1
                if would != old_gate:
                    threshold_counts["%.2f" % threshold]["change"] += 1

    record["symbols"] = rows
    record["counts"] = {
        "scored": len(rows),
        "would_change": len(changed),
        "changed_symbols": changed[:25],
        "actual_actions": actual_actions,
        "old_gate_actions": old_gate_actions,
        "would_actions": would_actions,
        "new_entries": len(new_entries),
        "new_entry_symbols": new_entries[:25],
        "blocked_elsewhere": len(blocked_elsewhere),
    }
    record["thresholds"] = threshold_counts
    record["distribution"] = _distribution(new_scores)
    record["old_distribution"] = _distribution(old_scores)
    return record


def daily_row(record, today, cycle):
    """صف مختصر لـ`shadow_daily`: التوزيع والجدول، بلا رموز."""
    if not record or record.get("skipped"):
        return {"date": today, "cycle": cycle, "skipped": record.get("skipped") if record else "لا سجل"}
    counts = record.get("counts") or {}
    return {
        "date": today,
        "cycle": cycle,
        "calls": int(record.get("calls") or 0),
        "failed": int(record.get("failed") or 0),
        "scored": int(counts.get("scored") or 0),
        "would_change": int(counts.get("would_change") or 0),
        "actual_actions": counts.get("actual_actions") or {},
        "would_actions": counts.get("would_actions") or {},
        "distribution": record.get("distribution"),
        "old_distribution": record.get("old_distribution"),
        "thresholds": record.get("thresholds"),
    }


def remember(state, row):
    """يضيف صف الدورة إلى `shadow_daily` ويقصّ الأقدم."""
    rows = state.setdefault("shadow_daily", [])
    rows.append(row)
    if len(rows) > DAILY_KEEP:
        del rows[:len(rows) - DAILY_KEEP]
    return rows


def totals(state):
    """مجموع الصفوف المحفوظة: توزيع مشترك وعدد التغييرات."""
    rows = [row for row in (state.get("shadow_daily") or []) if not row.get("skipped")]
    if not rows:
        return None
    total = {"cycles": len(rows), "scored": 0, "would_change": 0, "calls": 0, "failed": 0,
             "thresholds": {("%.2f" % threshold): {"pass": 0, "change": 0} for threshold in THRESHOLDS},
             "medians": []}
    for row in rows:
        total["scored"] += int(row.get("scored") or 0)
        total["would_change"] += int(row.get("would_change") or 0)
        total["calls"] += int(row.get("calls") or 0)
        total["failed"] += int(row.get("failed") or 0)
        for key, value in (row.get("thresholds") or {}).items():
            bucket = total["thresholds"].setdefault(key, {"pass": 0, "change": 0})
            bucket["pass"] += int((value or {}).get("pass") or 0)
            bucket["change"] += int((value or {}).get("change") or 0)
        median = ((row.get("distribution") or {}).get("median"))
        if median is not None:
            total["medians"].append(float(median))
    medians = sorted(total["medians"])
    total["median_of_medians"] = round(_percentile(medians, 0.5), 3) if medians else None
    total["change_rate"] = (round(total["would_change"] / total["scored"], 3)
                            if total["scored"] else None)
    return total
