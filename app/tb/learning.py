"""التعلم: تحديث أوزان المستشارين من نتائج القرارات المغلقة.

هذا هو الجزء الوحيد الذي «يتعلم» فعلاً في هذه النسخة: قاعدة تحديث أُسّية بسيطة
على وزن كل مستشار حسب صحة رأيه في الصفقة المغلقة. لا يوجد تدريب نموذج ولا شبكة عصبية.

19 ديسمبر 2026 (بطلب صريح من شريف عبر Main): مسار الإغلاق البشري يدخل التعلّم.
قبله كان close_now.py (زرار البيع) يقفل المركز ويحفظ الحالة وخلاص: الصفقة توصل
للـcandidate pool عبر state["closed"]، لكن لا تُحدّث إحصاء دقة المستشارين ولا
تُنتج دروساً ولا تشغّل بوابة الأوزان وقت الإغلاق. الآن أي إغلاق — نظامياً أو
بيد إنسان — يمر من after_close() واحدة.

والتعلّم من الإغلاق البشري يُقاس منفصلاً: مساران مستقلان في state["learning_lanes"]،
واحد للصفقات التي قفلها النظام وواحد للي قفلها إنسان، كل واحد يبدأ من 1.0 ويتحرك
بصفقاته وحده. الأوزان التشغيلية لا تتغير من المسارين مباشرة، فتقدر تقول بعد أسبوع
«لو تعلّمنا من الإغلاق البشري وحده، الأوزان كانت كذا، وأثرها على القرارات كان كذا».
"""

import json
import math
from pathlib import Path

from . import config

# مسارات التعلّم. التقسيم مشتق من السجل نفسه: الصفقات القديمة (قبل 19 ديسمبر 2026)
# تتعرّف بمسارها من exit_reason اللي كتبه close_now.py، فلا حاجة لإعادة كتابة
# السجل ولا لوسم بأثر رجعي.
LANE_SYSTEM = "system_exit"
LANE_MANUAL = "manual_exit"
MANUAL_EXIT_REASON = "إغلاق يدوي"
LANES = (LANE_SYSTEM, LANE_MANUAL)
LANE_NAMES_AR = {LANE_SYSTEM: "إغلاق النظام", LANE_MANUAL: "إغلاق بشري"}
LEDGER_MAX = 300


def load_weights(state):
    return dict(state.get("weights", {}))


def update_from_trade(state, trade):
    """تحديث الأوزان بعد إغلاق صفقة.

    لكل مستشار كان له رأي في هذا الرمز: إذا اتفق اتجاه رأيه مع اتجاه الصفقة
    (شراء) يُكافأ، وإلا يُعاقب، بمعامل يتناسب مع نتيجة الصفقة بمعامل R.
    """
    weights = state.setdefault("weights", {})
    stats = state.setdefault("advisor_stats", {})
    eta = config.LEARNING["eta"]
    r_value = max(-3.0, min(3.0, trade.get("r", 0.0)))
    reward = max(-1.0, min(1.0, r_value / 2.0))

    side_sign = -1 if trade.get("side") == "short" else 1
    for advisor, stance in (trade.get("opinions") or {}).items():
        stance_sign = 1 if stance > 0 else -1 if stance < 0 else 0
        if stance_sign == 0:
            continue
        aligned = 1 if stance_sign == side_sign else -1
        bucket = stats.setdefault(advisor, {"votes": 0, "correct": 0})
        bucket["votes"] += 1
        # 7 ديسمبر 2026: التصحيح يُقاس على اتجاه السعر المحقق، لا على ربح الصفقة.
        # المستشار الذي خالف اتجاه الصفقة وكان محقاً (السعر تحرك عكس الصفقة) يُحسب صحيحاً.
        pnl = trade.get("pnl", 0.0)
        if (aligned > 0 and pnl > 0) or (aligned < 0 and pnl < 0):
            bucket["correct"] += 1
        current = weights.get(advisor, 1.0)
        updated = current * math.exp(eta * aligned * reward)
        weights[advisor] = max(config.LEARNING["min_weight"],
                               min(config.LEARNING["max_weight"], updated))
    return weights


def apply_closed_trades(state, trades):
    for trade in trades:
        update_from_trade(state, trade)
    return state.get("weights", {})


def lane_of(trade):
    """مسار الصفقة: إغلاق بشري أم إغلاق نظام.

    الوسم الصريح manual_exit بيتكتب من الآن فقط. الصفقات الأقدم من 19 ديسمبر 2026
    مالهاش الوسم، وبتتعرف بمسارها من exit_reason = «إغلاق يدوي» اللي كتبه close_now.py
    وقتها — قراءة مش إعادة كتابة.
    """
    if (trade or {}).get("manual_exit"):
        return LANE_MANUAL
    if (trade or {}).get("exit_reason") == MANUAL_EXIT_REASON:
        return LANE_MANUAL
    return LANE_SYSTEM


def update_stats_only(state, closed_trades):
    """إحصاء دقة المستشارين فقط، بلا مساس بالأوزان التشغيلية."""
    scratch = {"weights": {}, "advisor_stats": state.setdefault("advisor_stats", {})}
    apply_closed_trades(scratch, closed_trades)


def update_lanes(state, closed_trades, today=""):
    """يحرّك أوزان كل مسار بصفقاته وحدها، ويكتب سطراً في سجل التعلّم لكل صفقة.

    الأوزان التشغيلية (state["weights"]) لا تُمس هنا. هذا قياس، لا تنفيذ.
    """
    lanes = state.setdefault("learning_lanes", {})
    ledger = state.setdefault("learning_ledger", [])
    # معرّفات الصفقات اللي عدّت على المسارين، حتى لا تُحسب صفقة مرتين لو وصلت
    # من مسارين (إغلاق لحظي أُعيد تطبيقه، أو بناء أولي للمسارين ثم نفس الصفقة).
    seen = state.setdefault("learning_seen_ids", [])
    seen_set = set(seen)
    counts = {LANE_SYSTEM: 0, LANE_MANUAL: 0}
    for trade in closed_trades or []:
        trade_id = trade.get("id")
        if trade_id is not None and trade_id in seen_set:
            continue
        lane = lane_of(trade)
        counts[lane] += 1
        bucket = lanes.setdefault(lane, {"weights": {}, "trades": 0, "pnl": 0.0})
        scratch = {"weights": dict(bucket.get("weights") or {}), "advisor_stats": {}}
        before = dict(scratch["weights"])
        update_from_trade(scratch, trade)
        bucket["weights"] = scratch["weights"]
        bucket["trades"] = int(bucket.get("trades") or 0) + 1
        bucket["pnl"] = round(float(bucket.get("pnl") or 0.0) + float(trade.get("pnl") or 0.0), 2)
        bucket["last"] = today or trade.get("closed")
        deltas = {}
        for advisor, value in scratch["weights"].items():
            delta = value - float(before.get(advisor, 1.0))
            if abs(delta) >= 0.0005:
                deltas[advisor] = round(delta, 4)
        ledger.append({"date": today or trade.get("closed"), "id": trade_id,
                       "symbol": trade.get("symbol"), "lane": lane,
                       "pnl": round(float(trade.get("pnl") or 0.0), 2),
                       "weight_deltas": deltas})
        if trade_id is not None:
            seen.append(trade_id)
            seen_set.add(trade_id)
    del ledger[:-LEDGER_MAX]
    del seen[:-2000]
    return counts


def manual_lane_weights(state):
    """أوزان مسار الإغلاق البشري وحده، أو {} لو المسار لسه فاضي."""
    bucket = ((state or {}).get("learning_lanes") or {}).get(LANE_MANUAL) or {}
    weights = dict(bucket.get("weights") or {})
    return weights if weights else {}


def ensure_lanes(state, today=""):
    """بناء المسارين مرة واحدة من السجل الموجود، بلا أي كتابة على الصفقات.

    الصفقات الـ33 القديمة تدخل مسار الإغلاق البشري من غير وسم بأثر رجعي: تصنيفها
    مقروء من exit_reason. المسار يتعبّى مرة واحدة، وبعدها يتحرك بصفقات جديدة فقط.
    """
    if (state or {}).get("learning_lanes"):
        return state.get("learning_lanes")
    update_lanes(state, state.get("closed") or [], today)
    return state.get("learning_lanes") or {}


def after_close(state, closed_trades, today=""):
    """المسار الوحيد بعد أي إغلاق، بشرياً أو نظامياً.

    كان في مسارين: دورة المحرك بتعمل الأربعة، وclose_now.py بيحفظ الحالة وخلاص.
    الاتنين بينادوا الدالة دي الآن، فمافيش إغلاق يفلت من التعلّم.
    """
    from . import candidates, lessons

    trades = [trade for trade in (closed_trades or []) if trade]
    if not trades:
        return {LANE_SYSTEM: 0, LANE_MANUAL: 0}
    ensure_lanes(state, today)
    update_stats_only(state, trades)
    counts = update_lanes(state, trades, today)
    candidates.consider(state, today)
    lessons.record_closed(state, trades, today)
    return counts


def save_weights(state, path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(state.get("weights", {}), handle, ensure_ascii=False, indent=2)


def accuracy_table(state):
    rows = []
    for advisor, name in config.ADVISORS:
        bucket = state.get("advisor_stats", {}).get(advisor, {"votes": 0, "correct": 0})
        votes = bucket.get("votes", 0)
        correct = bucket.get("correct", 0)
        rows.append({
            "advisor": advisor,
            "name": name,
            "weight": round(state.get("weights", {}).get(advisor, 1.0), 3),
            "votes": votes,
            "correct": correct,
            "accuracy": round(correct / votes, 3) if votes else None,
        })
    return rows
