"""سجل الأخطاء والدروس (ورقي فقط).

كل صفقة خاسرة تُسجَّل مع أسبابها الظاهرة من البيانات: ما الذي أغلقها، وأي مستشار
كان رأيه مع الصفقة. إذا تكررت الخسارة في نفس الرمز والاتجاه، يضع النظام «درساً»
يمنع فتح صفقة جديدة في نفس الرمز والاتجاه لعدة أيام.

حدود صريحة:
- الدروس تقيّد فقط (تمنع أو تُبطئ). لا تُوسّع المخاطر ولا الصلاحيات ولا تعدّل الكود.
- هذا ليس ضماناً بعدم تكرار الأخطاء ولا بالربح. هو آلية تقليل تكرار نمط خسارة قاس بنتائج مسجلة.
- كل شيء مبني على قواعد حتمية، وليس تعلماً من نموذج لغوي.
"""

LESSON_RULE = {"window": 5, "min_losses": 3, "cooldown_days": 10}


def _days_between(start, end):
    from datetime import date
    return (date.fromisoformat(end) - date.fromisoformat(start)).days


def record_closed(state, closed_trades, today):
    log = state.setdefault("mistakes", [])
    lessons = state.setdefault("lessons", [])
    for trade in closed_trades:
        if trade.get("pnl", 0.0) >= 0:
            continue
        side = trade.get("side", "long")
        wrong = sorted(a for a, s in (trade.get("opinions") or {}).items()
                       if (s > 0) == (side != "short") and s != 0)
        log.append({
            "date": today,
            "symbol": trade.get("symbol"),
            "side": side,
            "r": trade.get("r"),
            "exit_reason": trade.get("exit_reason"),
            "advisors_aligned_with_loss": wrong,
        })
    del log[:-200]
    _derive_lessons(state, today)


def _derive_lessons(state, today):
    recent = state.get("closed", [])
    lessons = state.setdefault("lessons", [])
    keys = {(t.get("symbol"), t.get("side", "long")) for t in recent}
    for symbol, side in keys:
        same = [t for t in recent if t.get("symbol") == symbol and t.get("side", "long") == side]
        window = same[-LESSON_RULE["window"]:]
        losses = sum(1 for t in window if t.get("pnl", 0.0) < 0)
        if len(window) >= LESSON_RULE["min_losses"] and losses >= LESSON_RULE["min_losses"]:
            if not any(l["symbol"] == symbol and l["side"] == side and l["until"] >= today for l in lessons):
                from datetime import date, timedelta
                until = (date.fromisoformat(today) + timedelta(days=LESSON_RULE["cooldown_days"])).isoformat()
                lessons.append({"symbol": symbol, "side": side, "created": today, "until": until,
                                "reason": f"{losses} خسائر من آخر {len(window)} صفقات في نفس الرمز والاتجاه"})
    del lessons[:-100]


def is_blocked(state, symbol, side, today):
    for lesson in state.get("lessons", []):
        if lesson["symbol"] == symbol and lesson["side"] == side and lesson["created"] <= today <= lesson["until"]:
            return lesson
    return None


def summary(state):
    closed = state.get("closed", [])
    wins = [t for t in closed if t.get("pnl", 0.0) > 0]
    rs = [t.get("r", 0.0) for t in closed]
    return {
        "closed_trades": len(closed),
        "win_rate": round(len(wins) / len(closed), 3) if closed else None,
        "avg_r": round(sum(rs) / len(rs), 3) if rs else None,
        "mistakes_logged": len(state.get("mistakes", [])),
        "active_lessons": len(state.get("lessons", [])),
    }
