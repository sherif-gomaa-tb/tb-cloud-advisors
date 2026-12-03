"""بوابة اعتماد التحديثات المقترحة لأوزان المستشارين (ورقي فقط).

الأوزان الحية لا تتغير مباشرة بعد كل صفقة. تُحسب «أوزان مرشحة» من الصفقات المغلقة،
ثم تُقيَّم على صفقات محجوبة (الأحدث زمنياً) لم تُستخدم في بنائها. تُعتمد فقط إذا:
  1) عدد الصفقات المغلقة كافٍ، و
  2) نتيجة المرشحة على المحجوبة أفضل من الأوزان الحالية بهامش واضح.
وإلا تبقى الأوزان الحالية ويُسجَّل سبب الرفض.

حدود صريحة: هذه قاعدة حتمية بسيطة، وليست تعلماً بنموذج لغوي ولا تضمن ربحاً.
مقياس التقييم: متوسط (ناتج الصفقة بوحدة R × درجة اتفاق الآراء الموزونة). عينة صغيرة = رفض.
"""

import copy

from . import learning

GATE = {"min_closed": 20, "heldout_fraction": 0.3, "min_heldout": 6, "margin": 0.02}


def _conf(weights, trade):
    side_sign = -1 if trade.get("side") == "short" else 1
    total = 0.0
    signed = 0.0
    for advisor, stance in (trade.get("opinions") or {}).items():
        if stance == 0:
            continue
        w = weights.get(advisor, 1.0)
        total += w
        signed += w * (1 if stance > 0 else -1) * side_sign
    return signed / total if total else 0.0


def score(weights, trades):
    if not trades:
        return None
    return sum(t.get("r", 0.0) * _conf(weights, t) for t in trades) / len(trades)


def build_candidate(base_weights, train_trades):
    scratch = {"weights": dict(base_weights), "advisor_stats": {}}
    for trade in train_trades:
        learning.update_from_trade(scratch, trade)
    return scratch["weights"]


def consider(state, today):
    """يعيد سجل القرار. يعدّل state['weights'] فقط إذا اجتازت البوابة."""
    closed = state.get("closed", [])
    current = dict(state.get("weights", {}))
    record = {"date": today, "closed": len(closed), "adopted": False}
    if len(closed) < GATE["min_closed"]:
        record["reason"] = "عينة غير كافية: %d من %d صفقة مغلقة" % (len(closed), GATE["min_closed"])
    else:
        cut = int(len(closed) * (1 - GATE["heldout_fraction"]))
        train, held = closed[:cut], closed[cut:]
        if len(held) < GATE["min_heldout"]:
            record["reason"] = "صفقات محجوبة قليلة: %d" % len(held)
        else:
            candidate = build_candidate({}, train)
            cand_score = score(candidate, held)
            cur_score = score(current, held)
            record.update({"heldout": len(held), "candidate_score": round(cand_score, 4),
                           "current_score": round(cur_score, 4)})
            if cand_score >= cur_score + GATE["margin"]:
                full = build_candidate({}, closed)
                state["weights"] = full
                record["adopted"] = True
                record["reason"] = "اجتازت التقييم المحجوب"
            else:
                record["reason"] = "لم تتفوق على الأوزان الحالية بهامش كافٍ على الصفقات المحجوبة"
    log = state.setdefault("candidate_log", [])
    if closed_changed(state, len(closed)):
        log.append(record)
        del log[:-100]
    state["_last_closed_count"] = len(closed)
    return record


def closed_changed(state, n):
    return state.get("_last_closed_count", -1) != n
