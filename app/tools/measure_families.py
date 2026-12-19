"""قياس التجميع بالعائلات قبل/بعد على نفس البيانات (19 ديسمبر 2026، المرحلة 4 (ج)).

يقرأ `state/live.json → closed[].opinions` — آراء الخبراء المسجلة وقت الدخول —
ويحسب لكل صفقة مرتين: مرة بالأصوات كما هي، ومرة بالعائلة صوت واحد. النتيجة:
عدد الإدخالات اللي كانت هتعدي، نسبة الاتفاق، الصفقات اللي كان قرارها هيتغير،
ومتوسط الدرجة.

حدود القياس (لازم تتقال مع الرقم):
- `closed[].opinions` بيحفظ الاتجاه (stance) فقط، مش الثقة. القياس بيفترض ثقة = 1
  للطرفين، فالأرقام المطلقة مش أرقام الإنتاج — المقارنة بين العمودين هي المقصودة.
- الأوزان المستخدمة هي أوزان الحالة الحالية، مش أوزان وقت كل صفقة.
- الصفقات دي كلها اتنفذت، فـ«قبل» كلها داخلة؛ الرقم المفيد هو «بعد».

التشغيل: python3 app/tools/measure_families.py [مسار الحالة]
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tb import advisors, config, families  # noqa: E402

THRESHOLD = config.DECISION["min_net_score"]
MIN_FAMILIES = config.DECISION["min_families"]


def score_from_stances(stances):
    """(الدرجة، عدد الأصوات) من قاموس {خبير: اتجاه}، بثقة 1 ووزن 1."""
    values = [float(v) for v in stances.values() if abs(float(v)) > 0.05]
    if not values:
        return 0.0, 0
    return sum(values) / len(values), len(values)


def score_families(stances):
    """(الدرجة، عدد العائلات) بعد ما العائلة تصير صوتاً واحداً."""
    by_family = {}
    for advisor, stance in stances.items():
        stance = float(stance)
        if abs(stance) <= 0.05:
            continue
        by_family.setdefault(families.family_of(advisor), []).append(stance)
    if not by_family:
        return 0.0, 0
    voices = [sum(values) / len(values) for values in by_family.values()]
    return sum(voices) / len(voices), len(by_family)


def agreement(stances, direction, by_family=False):
    values = {}
    for advisor, stance in stances.items():
        stance = float(stance)
        if abs(stance) <= 0.05:
            continue
        key = families.family_of(advisor) if by_family else advisor
        values.setdefault(key, []).append(stance)
    if not values:
        return 0.0
    voices = [sum(v) / len(v) for v in values.values()]
    sign = 1 if direction >= 0 else -1
    return sum(1 for voice in voices if (voice >= 0) == (sign > 0)) / len(voices)


def main():
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT.parent / "state" / "live.json"
    state = json.loads(Path(path).read_text(encoding="utf-8"))
    closed = state.get("closed") or []
    rows = [trade for trade in closed if trade.get("opinions")]
    if not rows:
        print("لا صفقات فيها آراء في %s" % path)
        return 1

    before_score = before_agree = after_score = after_agree = 0.0
    passed_before = passed_after = 0
    dropped, added, flipped, too_few_families = [], [], [], []
    family_counts = []

    for trade in rows:
        stances = trade["opinions"]
        s_before, votes = score_from_stances(stances)
        s_after, fam_count = score_families(stances)
        a_before = agreement(stances, s_before)
        a_after = agreement(stances, s_after, by_family=True)
        before_score += s_before
        after_score += s_after
        before_agree += a_before
        after_agree += a_after
        family_counts.append(fam_count)

        entry_before = abs(s_before) >= THRESHOLD and votes >= config.DECISION["min_votes"]
        entry_after = (abs(s_after) >= THRESHOLD and fam_count >= MIN_FAMILIES)
        passed_before += 1 if entry_before else 0
        passed_after += 1 if entry_after else 0
        if entry_before and not entry_after:
            dropped.append((trade.get("symbol"), round(s_before, 2), round(s_after, 2), fam_count))
        if entry_after and not entry_before:
            added.append((trade.get("symbol"), round(s_before, 2), round(s_after, 2)))
        if (s_before >= 0) != (s_after >= 0) and abs(s_after) >= THRESHOLD:
            flipped.append(trade.get("symbol"))
        if fam_count < MIN_FAMILIES:
            too_few_families.append(trade.get("symbol"))

    n = len(rows)
    print("## قياس التجميع بالعائلات (قبل/بعد) — %d صفقة مسجلة" % n)
    print("")
    print("| المقياس | قبل (أصوات) | بعد (عائلات) |")
    print("| --- | --- | --- |")
    print("| متوسط الدرجة | %.3f | %.3f |" % (before_score / n, after_score / n))
    print("| متوسط الاتفاق | %.1f%% | %.1f%% |" % (before_agree / n * 100, after_agree / n * 100))
    print("| صفقات تعدي العتبة %.2f | %d من %d | %d من %d |" % (
        THRESHOLD, passed_before, n, passed_after, n))
    print("| متوسط عدد الأصوات/العائلات | — | %.2f |" % (sum(family_counts) / n))
    print("")
    print("- صفقات كانت هتتمنع بسبب شرط العائلتين: %d" % len(too_few_families))
    print("- صفقات كان قرارها هيتغير (اتقبلت قبل واترفضت بعد): %d%s" % (
        len(dropped), (" — " + "، ".join("%s (%.2f→%.2f، %d عائلات)" % d for d in dropped[:10])) if dropped else ""))
    print("- صفقات كانت هتتقبل بعد واترفضت قبل: %d" % len(added))
    print("- صفقات اتجاهها اتقلب: %d%s" % (len(flipped), (" — " + "، ".join(flipped[:10])) if flipped else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
