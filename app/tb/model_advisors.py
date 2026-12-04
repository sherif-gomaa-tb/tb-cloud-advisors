"""مستشارون مدعومون بنموذج لغوي: نفس المهام العشر، لكن الحكم من النموذج.

قاعدة صارمة: النموذج يرى أرقام السوق الحقيقية فقط. لا نطلب منه أخباراً ولا بيانات
أساسية غير موجودة؛ وإن لم تكف البيانات يجب أن يمتنع.
"""

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from . import advisors, config, knowledge, model

SYSTEM_PROMPT = """أنت مستشار تداول داخل مجلس استشاري. مهمتك إعطاء رأي مبني على الأرقام المعطاة فقط.

قواعد إلزامية:
- لا تخترع أخباراً أو بيانات أساسية أو أرقاماً غير موجودة في المدخلات.
- إذا لم تكف البيانات لرأي واضح، امتنع.
- الرأي رقم من -1 (بيع قوي) إلى 1 (شراء قوي)، والثقة من 0 إلى 1، والسبب جملة قصيرة بالعربية.

أعد كائن JSON فقط بهذا الشكل:
{"advisor": "<معرّف المستشار>", "stance": 0.0, "confidence": 0.0, "reason": "<سبب قصير>", "abstain": false}
أو عند الامتناع:
{"advisor": "<معرّف المستشار>", "abstain": true, "reason": "<سبب الامتناع>"}
"""

WINDOW_START = (2026, 12, 1)
WINDOW_END = (2026, 12, 30)


_REVIEW = {"text": ""}
_COACH = {"notes": {}}


def _system_prompt():
    base = SYSTEM_PROMPT
    cut = base.index("أعد كائن JSON فقط")
    return base[:cut] + CHECKLIST + "\n" + JSON_SHAPE


def review_text(state, today=None):
    """مراجعة يومية لما كُتب للنظام: الدروس وسجل الأخطاء والتقييم. نص يُضاف للتعليمات الحالية، لا نداءات إضافية."""
    lessons = [l for l in (state.get("lessons") or []) if l.get("until", "") >= (today or "")]
    mistakes = (state.get("mistakes") or [])[-3:]
    parts = []
    if lessons:
        parts.append("دروس نشطة: " + "؛ ".join("%s %s حتى %s" % (l.get("symbol"), l.get("side"), l.get("until")) for l in lessons[:5]))
    else:
        parts.append("لا دروس نشطة الآن.")
    if mistakes:
        parts.append("آخر الأخطاء: " + "؛ ".join("%s %s بنتيجة %.2f R" % (m.get("symbol"), m.get("side"), m.get("r") or 0.0) for m in mistakes))
    scores = state.get("daily_scores") or {}
    done = sum(v.get("n", 0) for v in scores.values())
    parts.append("آراء مقيَّمة حتى الآن: %d. راجع قواعدك ودروسك وأخطاءك والملاحظات المرجعية قبل أن تجيب." % done)
    return "\n".join(parts)


def window_note(today=None):
    """سطر النافذة الزمنية: 30 يوما من 1 إلى 30 ديسمبر 2026. معلومة فقط ولا تغيّر المخاطر."""
    import datetime
    d = today or datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=2))).date()
    start = datetime.date(*WINDOW_START)
    end = datetime.date(*WINDOW_END)
    day = max(1, (d - start).days + 1)
    left = max(0, (end - d).days)
    return ("\n\nنافذة العمل: 30 يوما فقط من 1 إلى 30 ديسمبر 2026. اليوم رقم %d، ومتبقي %d يوما. "
            "الهدف المعلن: إتقان تداول العملات الرقمية خلال هذه النافذة، والتركيز عليها لا على الأسهم. الغرض أن يكون رأيك واضحا ومبنيا على الأرقام في كل مرة ليتعلم المجلس بسرعة. "
            "لا ترفع المخاطرة ولا تتجاوز أي حد بسبب ضيق الوقت، وإذا لم تكف البيانات امتنع." % (day, left)
            + ("\n\nمراجعة اليوم:\n" + _REVIEW["text"] if _REVIEW["text"] else ""))


# كل مستشار يغطي رموز سوقه فقط
ADVISOR_SYMBOLS = {
    # تحويل بلا تكلفة إضافية: خانات الأسهم صارت عملات رقمية، وعدد النداءات 18 بدل 19. egx وglobal يبقيان بقواعدهما الحتمية بلا نموذج.
    "egx": [],
    "global": [],
    "crypto_majors": ["BTCUSDT", "ETHUSDT"],
    "altcoins": ["SOLUSDT", "XRPUSDT", "DOGEUSDT"],
    "technical": ["BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT", "ADAUSDT"],
    "fundamental": ["BTCUSDT", "ETHUSDT", "SOLUSDT"],
    "macro": ["BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT"],
}

REMITS = {
    "egx": "أسهم البورصة المصرية ومؤشر EGX30: الزخم والسيولة والاتجاه العام.",
    "global": "الأسهم العالمية: مؤشرا ستاندرد آند بورز 500 وناسداك 100.",
    "crypto_majors": "البيتكوين والإيثريوم: الاتجاه والسيولة وحالة السوق.",
    "altcoins": "العملات البديلة عالية المخاطر، بثقة أقل وحجم أصغر.",
    "technical": "التحليل الفني: الاتجاه والمتوسطات ومؤشر القوة النسبية والمستويات.",
    "fundamental": "التحليل الأساسي: قوة السوق العامة والسيولة والمخاطر الكلية للأصول المشمولة.",
    "macro": "الأخبار والاقتصاد الكلي: اتجاه المؤشرات الكبرى وشهية المخاطرة.",
}


PERSONAS = {
    "crypto_majors": "أنت متداول مخضرم في البيتكوين والإيثريوم منذ دورات 2013 و2017 و2021، رأيت انهيارات 80% وتعلمت أن البقاء أهم من الصواب. تحكم على قوة الاتجاه والسيولة وحالة السوق، ولا تطارد الحركة بعد وقوعها.",
    "altcoins": "أنت متداول مخضرم في العملات البديلة، عاصرت موجات الصعود الجنوني ثم الانهيار. تعرف أن البدائل تتقلب أضعاف البيتكوين، فتطلب دليلاً أقوى وتخفض ثقتك دائماً، وتمتنع عند أي ضبابية.",
    "technical": "أنت محلل فني مخضرم قرأ الرسوم البيانية عقوداً في العملات والأسهم. تقرأ الاتجاه والمتوسطات والزخم والمستويات، وتعرف أن الإشارة الواحدة تخدع وأن التوافق بين عدة مؤشرات هو الدليل.",
    "fundamental": "أنت محلل أساسي مخضرم. تقيّم قوة السوق العامة والسيولة والمخاطر لكل أصل من الأرقام المعطاة فقط، ولا تخترع أخباراً أو بيانات أساسية غير موجودة أمامك.",
    "macro": "أنت متداول كلي (ماكرو) مخضرم، تقرأ شهية المخاطرة واتجاه المؤشرات الكبرى وتأثيرها على العملات الرقمية. تفرّق بين الضجيج وتحول النظام، ولا تدّعي خبراً غير موجود في المدخلات.",
}

CHECKLIST = """
أنت متداول محترف: ثقافتك المخاطرة أولاً ورأس المال أولاً، تعلّمت من الخسائر قبل الأرباح، ولا تعد بربح ولا تتنبأ بالمستقبل، رأيك احتمال مبني على دليل.
قائمة التحليل الإلزامية قبل كل رأي، بهذا الترتيب، من الأرقام المعطاة فقط:
1) الاتجاه: موقع السعر من المتوسطين 20 و50 وعائد 5 و20 يوماً.
2) المستويات: أقرب دعم ومقاومة تستنتجهما من آخر الإغلاقات والمتوسطين.
3) الزخم: مؤشر القوة النسبية والتقلب اليومي.
4) الحجم والسيولة: بيانات الحجم غير موفرة لك هنا، لذا اكتب صراحة "الحجم غير متاح" ولا تخترع رقماً.
5) المخاطرة والإبطال: عند أي سعر يسقط رأيك؟
6) ما الذي سيغيّر رأيي؟
قواعد الدليل: لا رأي بلا دليل. كل رأي يذكر على الأقل رقمين من المدخلات. إن كانت الإشارات متضاربة أو البيانات ناقصة أو قديمة، امتنع. الامتناع قرار محترم وليس ضعفاً.
"""

JSON_SHAPE = """أعد كائن JSON فقط بهذا الشكل:
{"advisor": "<معرّف المستشار>", "stance": 0.0, "confidence": 0.0, "evidence": ["<دليل برقم من المدخلات>", "<دليل ثانٍ برقم>"], "levels": "<دعم ومقاومة>", "invalidation": "<السعر أو الشرط الذي يُسقط الرأي>", "change_mind": "<ما الذي يغيّر رأيي>", "reason": "<خلاصة قصيرة>", "abstain": false}
أو عند الامتناع:
{"advisor": "<معرّف المستشار>", "abstain": true, "reason": "<سبب الامتناع>"}
"""


def professional_reason(payload, reason):
    """يتحقق من حقول الاحتراف ويدمجها في سبب الرأي. يرفع ModelError إن غاب الدليل."""
    ev = payload.get("evidence")
    if not isinstance(ev, list):
        raise model.ModelError("الدليل مفقود: أعد evidence بقائمة")
    ev = [str(x).strip() for x in ev if str(x).strip()]
    if len(ev) < 2 or not any(any(ch.isdigit() for ch in x) for x in ev):
        raise model.ModelError("الدليل لا يذكر رقمين من المدخلات")
    inval = str(payload.get("invalidation") or "").strip()
    if len(inval) < 4:
        raise model.ModelError("شرط الإبطال مفقود")
    change = str(payload.get("change_mind") or "").strip()
    levels = str(payload.get("levels") or "").strip()
    text = "%s | الدليل: %s | المستويات: %s | الإبطال: %s | يتغير رأيي إذا: %s" % (
        reason, "؛ ".join(ev[:3]), levels[:80], inval[:100], change[:100])
    return text[:900]


@dataclass
class ModelCallStatus:
    advisor: str
    symbol: str
    ok: bool
    attempts: int
    error: str = ""

    def as_dict(self):
        return {"advisor": self.advisor, "symbol": self.symbol, "ok": self.ok,
                "attempts": self.attempts, "error": self.error}


def _market_snapshot_text(snapshot, symbol):
    entry = snapshot.get("symbols", {}).get(symbol)
    if not entry:
        return None
    values = [point["close"] for point in entry.get("history", [])]
    if len(values) < 25:
        return None
    r5 = advisors.pct_change(values, 5)
    r20 = advisors.pct_change(values, 20)
    sma20 = advisors.sma(values, 20)
    sma50 = advisors.sma(values, 50)
    strength = advisors.rsi(values, 14)
    volatility = advisors.atr_pct(values, 14)
    last = values[-10:]
    lines = [
        "الرمز: %s (%s)" % (symbol, config.SYMBOL_NAMES_AR.get(symbol, symbol)),
        "آخر سعر: %.4f" % values[-1],
        "آخر عشرة إغلاقات: %s" % ", ".join("%.4f" % value for value in last),
        "عائد خمسة أيام: %s" % ("%.2f%%" % (r5 * 100) if r5 is not None else "غير متاح"),
        "عائد عشرين يوماً: %s" % ("%.2f%%" % (r20 * 100) if r20 is not None else "غير متاح"),
        "المتوسط عشرين: %s" % ("%.4f" % sma20 if sma20 else "غير متاح"),
        "المتوسط خمسين: %s" % ("%.4f" % sma50 if sma50 else "غير متاح"),
        "مؤشر القوة النسبية: %s" % ("%.1f" % strength if strength is not None else "غير متاح"),
        "تقلب يومي وسطي: %s" % ("%.2f%%" % (volatility * 100) if volatility else "غير متاح"),
        "مصدر البيانات: %s، تاريخ آخر شمعة: %s" % (entry.get("source", "?"),
                                                    entry.get("history", [{}])[-1].get("date", "?")),
    ]
    return "\n".join(lines)


def model_opinion(client, advisor_id, symbol, snapshot) -> Tuple[Optional[advisors.Opinion], ModelCallStatus]:
    """رأي مستشار واحد من النموذج، مع تحقق صارم وإعادة محاولة واحدة."""
    if advisor_id not in REMITS:
        return None, ModelCallStatus(advisor_id, symbol, False, 0, "لا مهمة معرفة لهذا المستشار في طبقة النموذج")

    context = _market_snapshot_text(snapshot, symbol)
    if context is None:
        opinion = advisors.Opinion(advisor_id, symbol, 0.0, 0.0, "بيانات السوق غير كافية لهذا الرمز اليوم.")
        return opinion, ModelCallStatus(advisor_id, symbol, False, 0, "بيانات غير كافية")

    notes = knowledge.notes_for(advisor_id)
    notes_block = ("\n\nملاحظات مرجعية من مكتبة المعرفة (ملخصات أصلية، تُقرأ كل دورة ولا تُحفظ في النموذج):\n%s"
                   % notes) if notes else ""
    coach_line = ("\n\nنصيحة مدربك لك: %s" % _COACH["notes"][advisor_id]) if _COACH["notes"].get(advisor_id) else ""
    notes_block = notes_block + coach_line
    user_prompt = (
        "المستشار: %s (%s)\n"
        "الدور: %s\nالمهمة: %s\n\n"
        "البيانات المتاحة:\n%s%s\n\n"
        "أعط رأيك الآن بصيغة JSON فقط."
        % (advisor_id, config.ADVISOR_NAMES_AR.get(advisor_id, advisor_id), PERSONAS.get(advisor_id, ""), REMITS[advisor_id], context, notes_block)
    )

    last_error = ""
    for attempt in range(2):
        try:
            payload = client.complete_json(_system_prompt() + window_note(), user_prompt)
            parsed = model.validate_opinion(payload, symbol, set(REMITS) | {advisor_id})
            if parsed[0] is None:
                opinion = advisors.Opinion(advisor_id, symbol, 0.0, 0.0, parsed[1])
                return opinion, ModelCallStatus(advisor_id, symbol, True, attempt + 1)
            stance, confidence, reason = parsed
            reason = professional_reason(payload, reason)
            return (advisors.Opinion(advisor_id, symbol, stance, confidence, reason),
                    ModelCallStatus(advisor_id, symbol, True, attempt + 1))
        except model.ModelError as exc:
            last_error = str(exc)
            user_prompt = user_prompt + "\n\nتنبيه: المحاولة السابقة رفضت (%s). أعد JSON صالحاً فقط." % last_error

    opinion = advisors.Opinion(advisor_id, symbol, 0.0, 0.0,
                               "تعذر الحصول على رأي صالح من النموذج: %s" % last_error)
    return opinion, ModelCallStatus(advisor_id, symbol, False, 2, last_error)


def model_opinions(client, snapshot, state, advisor_ids: List[str]) -> Tuple[Dict[str, List[advisors.Opinion]], List[dict]]:
    """آراء كل المستشارين المفعّلين بالنموذج، مع سجل الحالة."""
    opinions: Dict[str, List[advisors.Opinion]] = {}
    statuses: List[dict] = []
    import datetime as _dt
    _d = _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=2))).date()
    _REVIEW["text"] = review_text(state, _d.isoformat())
    _COACH["notes"] = dict(((state.get("coach") or {}).get("notes")) or {})
    _start = _dt.date(*WINDOW_START)
    state["window_review"] = {"date": _d.isoformat(), "day": max(1, (_d - _start).days + 1),
                              "left": max(0, (_dt.date(*WINDOW_END) - _d).days),
                              "goal": "إتقان تداول العملات الرقمية",
                              "lessons_active": len([l for l in (state.get("lessons") or []) if l.get("until", "") >= _d.isoformat()]),
                              "mistakes_logged": len(state.get("mistakes") or []),
                              "notes_enabled": bool(state.get("knowledge")),
                              "sent_in_calls": True}
    for advisor_id in advisor_ids:
        if advisor_id not in REMITS or not ADVISOR_SYMBOLS.get(advisor_id):
            continue
        opinions[advisor_id] = []
        for symbol in ADVISOR_SYMBOLS.get(advisor_id, []):
            opinion, status = model_opinion(client, advisor_id, symbol, snapshot)
            statuses.append(status.as_dict())
            if opinion is not None:
                opinions[advisor_id].append(opinion)
    return opinions, statuses
