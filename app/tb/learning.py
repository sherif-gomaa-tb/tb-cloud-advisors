"""التعلم: تحديث أوزان المستشارين من نتائج القرارات المغلقة.

هذا هو الجزء الوحيد الذي «يتعلم» فعلاً في هذه النسخة: قاعدة تحديث أُسّية بسيطة
على وزن كل مستشار حسب صحة رأيه في الصفقة المغلقة. لا يوجد تدريب نموذج ولا شبكة عصبية.
"""

import json
import math
from pathlib import Path

from . import config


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
