"""عرض ما تعلّمه المستشارون: قياسات من بيانات محفوظة فقط.

لا يستدعي نموذجاً ولا يجلب بيانات. يقرأ حالة الورقي ويقارن اللقطة الحالية بلقطة قديمة.
السجل يبدأ من تاريخ تثبيت هذه النسخة، لذلك الاتجاهات تظهر بعد أن يتراكم سجل كافٍ."""
from datetime import date, timedelta

from . import config, scoring

HISTORY_KEEP = 120
NOTE_AR = ("هذه قياسات على عينة صغيرة من نتائج ورقية. لا تدريب لنموذج، ولا دليل على مهارة أو ربح. "
           "الأوزان تتغير فقط بعد أن تتجاوز بوابة التقييم المحجوب.")


def _names():
    return dict(config.ADVISORS)


def snapshot(state, today):
    """يحفظ لقطة اليوم (تراكمية) مرة واحدة لكل تاريخ."""
    history = state.setdefault("learning_history", [])
    scores = {}
    for advisor in scoring.VOTERS:
        row = state.get("daily_scores", {}).get(advisor, {"n": 0, "hits": 0})
        scores[advisor] = {"n": int(row.get("n", 0)), "hits": int(row.get("hits", 0))}
    entry = {
        "date": today,
        "scores": scores,
        "weights": {k: round(float(v), 4) for k, v in (state.get("weights") or {}).items()},
        "closed": len(state.get("closed", [])),
        "lessons": len(state.get("lessons", [])),
    }
    history[:] = [h for h in history if h.get("date") != today]
    history.append(entry)
    history.sort(key=lambda h: h["date"])
    del history[:-HISTORY_KEEP]
    return entry


def _baseline(history, today, days):
    try:
        cutoff = (date.fromisoformat(today) - timedelta(days=days)).isoformat()
    except ValueError:
        return None
    older = [h for h in history if h.get("date") <= cutoff]
    return older[-1] if older else None


def _window(now_row, base_entry, advisor):
    if base_entry is None:
        return None
    base = (base_entry.get("scores") or {}).get(advisor, {"n": 0, "hits": 0})
    n = now_row["n"] - int(base.get("n", 0))
    hits = now_row["hits"] - int(base.get("hits", 0))
    if n <= 0:
        return {"n": 0, "hits": 0, "rate": None}
    return {"n": n, "hits": hits, "rate": round(hits / n, 3)}


def build(state, today):
    history = [h for h in state.get("learning_history", []) if h.get("date") <= today]
    base7 = _baseline(history, today, 7)
    base30 = _baseline(history, today, 30)
    names = _names()
    weights = state.get("weights") or {}
    rows = []
    for advisor in scoring.VOTERS:
        raw = state.get("daily_scores", {}).get(advisor, {"n": 0, "hits": 0})
        now = {"n": int(raw.get("n", 0)), "hits": int(raw.get("hits", 0))}
        weight_now = round(float(weights.get(advisor, 1.0)), 3)
        weight_before = None
        if base7 is not None:
            weight_before = round(float((base7.get("weights") or {}).get(advisor, 1.0)), 3)
        rows.append({
            "advisor": advisor, "name": names.get(advisor, advisor),
            "n": now["n"], "hits": now["hits"],
            "rate": round(now["hits"] / now["n"], 3) if now["n"] else None,
            "w7": _window(now, base7, advisor), "w30": _window(now, base30, advisor),
            "weight": weight_now, "weight_7d_ago": weight_before,
        })
    prev = [h for h in history if h.get("date") < today]
    new_lessons = None
    if prev:
        new_lessons = len(state.get("lessons", [])) - int(prev[-1].get("lessons", 0))
    moves = [r for r in rows if r["weight_7d_ago"] is not None and abs(r["weight"] - r["weight_7d_ago"]) >= 0.005]
    moves.sort(key=lambda r: abs(r["weight"] - r["weight_7d_ago"]), reverse=True)
    return {
        "history_days": len(history),
        "has_7d": base7 is not None,
        "has_30d": base30 is not None,
        "closed_total": len(state.get("closed", [])),
        "active_lessons": len(state.get("lessons", [])),
        "new_lessons_since_last_snapshot": new_lessons,
        "rows": rows,
        "weight_moves": [{"name": r["name"], "now": r["weight"], "before": r["weight_7d_ago"]} for r in moves[:3]],
        "note": NOTE_AR,
    }


def sample_text(view):
    closed = view["closed_total"]
    if closed < 20:
        return "صفقات مغلقة حتى الآن: %d. عدد قليل جداً، لا يكفي لأي استنتاج." % closed
    return "صفقات مغلقة حتى الآن: %d. ما زالت عينة صغيرة." % closed
