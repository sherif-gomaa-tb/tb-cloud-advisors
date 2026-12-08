"""مستشارون مدعومون بنموذج لغوي: نفس المهام العشر، لكن الحكم من النموذج.

قاعدة صارمة: النموذج يرى أرقام السوق الحقيقية فقط. لا نطلب منه أخباراً ولا بيانات
أساسية غير موجودة؛ وإن لم تكف البيانات يجب أن يمتنع.
"""

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from . import advisors, config, knowledge, market_facts, model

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
# تشخيص مؤقت (8 ديسمبر 2026): عينة من الرد الخام لكل خبير، لمعرفة هل النموذج
# يمتنع صراحة أم يرسل درجة صفر. لا يدخل أي قرار.
_RAW = {}


def _record_raw(advisor_id, items):
    if advisor_id in _RAW:
        return
    rows = []
    for item in items[:2]:
        if not isinstance(item, dict):
            continue
        row = {}
        for key in ("symbol", "stance", "confidence", "abstain"):
            if key in item:
                row[key] = item.get(key)
        row["reason"] = str(item.get("reason") or "")[:60]
        rows.append(row)
    abstain = sum(1 for i in items if isinstance(i, dict) and i.get("abstain"))
    zero = 0
    for i in items:
        if not isinstance(i, dict) or i.get("abstain"):
            continue
        try:
            if float(i.get("stance") or 0) == 0.0:
                zero += 1
        except (TypeError, ValueError):
            pass
    _RAW[advisor_id] = {"n": len(items), "abstain": abstain, "zero": zero, "sample": rows}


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


# كل خبير يغطي رموزه فقط. v0.8.0: عشرة خبراء عملات رقمية بدل المستشارين السبعة القدامى.
# v0.8.2: كل خبير يغطي كل العملات الرقمية داخل مهمته (100 زوج)، والمكالمة تُقسَّم دفعات.
ALL_CRYPTO = list(config.MARKETS["crypto"]["symbols"])
# خبراء السوق المصري والعالمي (7 ديسمبر 2026، شريف 74558575): رموزهم ثابتة من
# إعدادات السوق، ولا يتأثرون بكون الرقمية الأسبوعي.
MARKET_ADVISORS = tuple(config.MODEL.get("market_advisors") or ())
EGX_GLOBAL_SYMBOLS = list(config.MARKETS["egx"]["symbols"]) + list(config.MARKETS["global"]["symbols"])


def _build_symbol_map(crypto):
    """خريطة رموز كل خبير من قائمة الرموز المعطاة."""
    majors = [symbol for symbol in crypto if symbol in ("BTCUSDT", "ETHUSDT")]
    alts = [symbol for symbol in crypto if symbol not in ("BTCUSDT", "ETHUSDT")]
    mapping = {
        "crypto_majors": list(majors),
        "altcoins": list(alts),
        "technical": list(crypto),
        "fundamental": list(crypto),
        "macro": [symbol for symbol in ("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT") if symbol in crypto],
        "trend": list(crypto),
        "meanrev": list(crypto),
        "volatility": list(crypto),
        "risk_expert": list(crypto),
        "skeptic": list(crypto),
    }
    for advisor_id in MARKET_ADVISORS:
        mapping[advisor_id] = list(EGX_GLOBAL_SYMBOLS)
    return mapping


CRYPTO = list(ALL_CRYPTO)
MAJORS = [symbol for symbol in CRYPTO if symbol in ("BTCUSDT", "ETHUSDT")]
ALTS = [symbol for symbol in CRYPTO if symbol not in ("BTCUSDT", "ETHUSDT")]
ADVISOR_SYMBOLS = _build_symbol_map(CRYPTO)


def set_universe(symbols):
    """كون الآراء لهذه الدورة (شريف، 7 ديسمبر 2026، رسالة 74519176).

    None أو قائمة فارغة أو لا رمز منها في كوننا: يرجع للكون الكامل. التصفية على
    كون البرنامج فقط، فلا يدخل رمز لا نتعامل به."""
    global CRYPTO, MAJORS, ALTS, ADVISOR_SYMBOLS
    chosen = [symbol for symbol in (symbols or []) if symbol in ALL_CRYPTO]
    CRYPTO = chosen or list(ALL_CRYPTO)
    MAJORS = [symbol for symbol in CRYPTO if symbol in ("BTCUSDT", "ETHUSDT")]
    ALTS = [symbol for symbol in CRYPTO if symbol not in ("BTCUSDT", "ETHUSDT")]
    ADVISOR_SYMBOLS = _build_symbol_map(CRYPTO)
    return ADVISOR_SYMBOLS

# خبيران ينصحان بالحذر فقط (لا صوت لهما في الدرجة الصافية): يقلّلان حجم الصفقة ولا يزيدانه ولا يمنعانها.
CAUTION_ADVISORS = ("risk_expert", "skeptic")
CAUTION_MAX_CUT = 0.5   # أقصى تخفيض لحجم الصفقة من الحذر

REMITS = {
    "crypto_majors": "البيتكوين والإيثريوم: الاتجاه والسيولة وحالة السوق.",
    "altcoins": "العملات البديلة عالية المخاطر، بثقة أقل وحجم أصغر.",
    "technical": "التحليل الفني: الاتجاه والمتوسطات ومؤشر القوة النسبية والمستويات.",
    "fundamental": "هيكل السوق والسيولة: قوة الحركة العامة وسلامة الاتجاه من الأرقام المعطاة فقط (لا أخبار ولا بيانات سلسلة الكتل).",
    "macro": "الماكرو وشهية المخاطرة: اتجاه العملات الكبرى معاً وتأثيره على باقي السوق.",
    "trend": "متابعة الاتجاه: ادخل مع الاتجاه القائم فقط واحترم المتوسطات، وامتنع في السوق العرضي.",
    "meanrev": "عكس الاتجاه والارتداد: ابحث عن إفراط في الحركة (قوة نسبية متطرفة أو بُعد عن المتوسط) واحذر مواجهة اتجاه قوي.",
    "volatility": "التذبذب وحجم الصفقة: قيّم هل التذبذب الحالي عالٍ أو منخفض مقارنة بالمعتاد وما يعنيه لجودة الدخول.",
    "risk_expert": "مدير مخاطر: لا تعطِ اتجاهاً. أعطِ درجة حذر من 0 إلى 1 لكل رمز (0 لا حذر، 1 حذر أقصى) بحسب التقلب والتمدد والمستويات.",
    "skeptic": "المشكك: لا تعطِ اتجاهاً. ابحث عن أسباب خطأ الإجماع والمطاردة، واقرأ دروسنا وأخطاءنا، وأعطِ درجة حذر من 0 إلى 1 لكل رمز.",
    "egx_global_technical": "التحليل الفني للسوق المصري والعالمي: الاتجاه والمتوسطات والقوة النسبية والتذبذب وحجم التداول، من الأرقام المعطاة فقط.",
    "egx_global_fundamental": "الأساسيات للأسهم المصرية (مكرر الربح، ربحية السهم، الإيرادات، العائد على حقوق الملكية، المديونية، القطاع) والماكرو للسوق العالمي (اتجاه المؤشر، الدولار، عائد السند). لو رقم غير متاح تقول محايد بصفر ولا تخترع.",
    "egx_global_risk": "مخاطر السوقين: التقلب والسيولة وتركيز المركز في الكتاب. كلامك استشاري: الحدود والأحجام في الكود ولا تتجاوزها.",
}


PERSONAS = {
    "crypto_majors": "أنت متداول مخضرم في البيتكوين والإيثريوم منذ دورات 2013 و2017 و2021، رأيت انهيارات 80% وتعلمت أن البقاء أهم من الصواب. تحكم على قوة الاتجاه والسيولة وحالة السوق، ولا تطارد الحركة بعد وقوعها.",
    "altcoins": "أنت متداول مخضرم في العملات البديلة، عاصرت موجات الصعود الجنوني ثم الانهيار. تعرف أن البدائل تتقلب أضعاف البيتكوين، فتطلب دليلاً أقوى وتخفض ثقتك دائماً، وتمتنع عند أي ضبابية.",
    "technical": "أنت محلل فني مخضرم قرأ الرسوم البيانية عقوداً في العملات والأسهم. تقرأ الاتجاه والمتوسطات والزخم والمستويات، وتعرف أن الإشارة الواحدة تخدع وأن التوافق بين عدة مؤشرات هو الدليل.",
    "fundamental": "أنت خبير مخضرم في هيكل السوق والسيولة. تقرأ سلامة الحركة وقوتها من الأرقام المعطاة فقط، ولا تخترع أخباراً أو بيانات سلسلة كتل أو حجم غير موجودة أمامك.",
    "macro": "أنت متداول كلي (ماكرو) مخضرم، تقرأ شهية المخاطرة من حركة العملات الكبرى معاً وتأثيرها على السوق. تفرّق بين الضجيج وتحول النظام، ولا تدّعي خبراً غير موجود في المدخلات.",
    "trend": "أنت متداول مخضرم من مدرسة متابعة الاتجاه، عشت سنوات خسائر صغيرة متكررة قبل الربح الكبير. تدخل فقط مع اتجاه واضح فوق المتوسطين، وتخرج عند كسره، وتمتنع في السوق العرضي.",
    "meanrev": "أنت متداول مخضرم من مدرسة الارتداد وعكس الإفراط. تبحث عن القوة النسبية المتطرفة والبُعد عن المتوسط، وتعلم أن مواجهة اتجاه قوي هي أسرع طريق للخسارة، فتخفض ثقتك عندها.",
    "volatility": "أنت خبير مخضرم في التذبذب وحجم الصفقة. تقيس تقلب كل رمز وهل هو متمدد أو هادئ، وتعرف أن الدخول في تذبذب مفرط يضرب الوقف قبل أن تصح الفكرة.",
    "risk_expert": "أنت مدير مخاطر مخضرم نجا من أكثر من انهيار. رأس المال أولاً. لا تتوقع اتجاهاً. تعطي درجة حذر لكل رمز، وكلامك استشاري: حدود النظام وقف الخسارة والأحجام تبقى بالكود ولا تتجاوزها ولا تخففها.",
    "skeptic": "أنت المشكك المخضرم في المجلس: وظيفتك أن تجد لماذا قد يكون الإجماع خاطئاً. تقرأ دروسنا وأخطاءنا الأخيرة وتنبّه إلى المطاردة والثقة الزائدة. لا تعطي اتجاهاً، تعطي درجة حذر فقط، وكلامك استشاري.",
    "egx_global_technical": "أنت محلل فني مخضرم في البورصة المصرية والأسواق العالمية. تقرأ الاتجاه والمتوسطات والزخم والتذبذب وحجم التداول، وتعلم أن السهم المصري قليل السيولة يخدع أكثر مما يخدع السهم الأمريكي.",
    "egx_global_fundamental": "أنت محلل أساسي وماكرو مخضرم: تقرأ مكرر الربح وربحية السهم والإيرادات والعائد على حقوق الملكية والمديونية للأسهم المصرية، وتقرأ اتجاه المؤشر والدولار وعائد السند للسوق العالمي. لا تخترع رقماً غير موجود أمامك.",
    "egx_global_risk": "أنت مدير مخاطر مخضرم في سوقين مختلفين: المصري قليل السيولة واسع الحركة، والعالمي سريع الارتباط بالماكرو. تقيس التقلب والسيولة وتركيز المركز، وكلامك استشاري فقط.",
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
قواعد الدليل: لا رأي بلا دليل. كل رأي يذكر على الأقل رقمين من المدخلات. إذا كانت البيانات ناقصة أو غير متاحة، امتنع. أما إذا كانت الأرقام موجودة والإشارات متضاربة، فلا تمتنع: غلّب الإشارة الأثقل (الاتجاه على 20 يوماً أولاً، ثم موقع السعر من المتوسطين 20 و50) وأعطِ درجة أصغر بين -0.4 و0.4 بثقة أقل، واذكر في السبب ما الذي جعلك تغلبها. الامتناع محجوز للبيانات الناقصة فقط.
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


BATCH_SHAPE_DIRECTIONAL = """أعد كائن JSON فقط بهذا الشكل، عنصر واحد لكل رمز طُلب منك:
{"advisor": "<معرّف>", "opinions": [{"symbol": "<الرمز>", "stance": 0.0, "confidence": 0.0, "evidence": ["<دليل برقم>", "<دليل ثانٍ برقم>"], "levels": "<دعم ومقاومة>", "invalidation": "<شرط الإبطال>", "change_mind": "<ما يغيّر رأيي>", "reason": "<خلاصة قصيرة>", "abstain": false}]}
وعند الامتناع عن رمز: {"symbol": "<الرمز>", "abstain": true, "reason": "<سبب>"}
"""

BATCH_SHAPE_CAUTION = """أعد كائن JSON فقط بهذا الشكل، عنصر واحد لكل رمز طُلب منك:
{"advisor": "<معرّف>", "cautions": [{"symbol": "<الرمز>", "caution": 0.0, "evidence": ["<دليل برقم>", "<دليل ثانٍ برقم>"], "reason": "<خلاصة قصيرة>"}]}
caution رقم من 0 إلى 1. لا اتجاه ولا شراء ولا بيع.
"""


def _batch_system_prompt(advisor_id):
    shape = BATCH_SHAPE_CAUTION if advisor_id in CAUTION_ADVISORS else BATCH_SHAPE_DIRECTIONAL
    base = SYSTEM_PROMPT
    cut = base.index("أعد كائن JSON فقط")
    return base[:cut] + CHECKLIST + "\n" + shape


def _positions_text(state):
    items = (state or {}).get("positions") or []
    if not items:
        return "لا مراكز مفتوحة الآن."
    return "المراكز المفتوحة: " + "؛ ".join("%s %s" % (p.get("symbol"), p.get("side")) for p in items[:12])


def _batch_error_item(advisor_id, symbol, message):
    return advisors.Opinion(advisor_id, symbol, 0.0, 0.0, message)


def model_expert_batch(client, advisor_id, snapshot, state=None, facts=None):
    """آراء خبير واحد على كل رموزه، مقسّمة دفعات بحجم config.MODEL['batch_symbols'].
    يرجع (آراء، حذر لكل رمز، حالات). كل دفعة لها محاولة ثانية واحدة فقط إن فشل ردها."""
    symbols = ADVISOR_SYMBOLS.get(advisor_id) or []
    if advisor_id not in REMITS or not symbols:
        return [], {}, []
    size = max(5, int(config.MODEL.get("batch_symbols") or 25))
    opinions, caution, statuses = [], {}, []
    for start in range(0, len(symbols), size):
        chunk_opinions, chunk_caution, chunk_statuses = _batch_chunk(
            client, advisor_id, snapshot, state, symbols[start:start + size], facts)
        opinions.extend(chunk_opinions)
        caution.update(chunk_caution)
        statuses.extend(chunk_statuses)
    return opinions, caution, statuses


def _chunk_blocks(advisor_id, symbols, snapshot, facts):
    """نص بيانات كل رمز. الرموز التي لا بيانات لها تُستبعد."""
    blocks, usable = [], []
    for symbol in symbols:
        # خبراء المصري والعالمي يقرأون أرقام market_facts (سعر، مؤشرات، أساسيات،
        # ماكرو، تركيز المركز)، لا نص لقطة الرقمية.
        if advisor_id in MARKET_ADVISORS:
            text = market_facts.render(facts, symbol, advisor_id)
        else:
            text = _market_snapshot_text(snapshot, symbol)
        if text is None:
            continue
        blocks.append(text)
        usable.append(symbol)
    return blocks, usable


def _ask_chunk(client, advisor_id, state, usable, blocks, reminder=""):
    """مكالمة واحدة لدفعة رموز، ترجع عناصر الرد الخام.

    8 ديسمبر 2026: فُصل بناء الطلب عن قراءة الرد، حتى تُستخدم نفس الصيغة في
    المكالمة التكميلية التي تسأل عن الرموز الغائبة فقط."""
    notes = knowledge.notes_for(advisor_id)
    notes_block = ("\n\nملاحظات مرجعية من مكتبة المعرفة (ملخصات أصلية، تُقرأ كل دورة ولا تُحفظ في النموذج):\n%s" % notes) if notes else ""
    if _COACH["notes"].get(advisor_id):
        notes_block += "\n\nنصيحة مدربك لك: %s" % _COACH["notes"][advisor_id]
    extra = ("\n\n" + _positions_text(state)) if advisor_id in CAUTION_ADVISORS else ""
    user_prompt = (
        "الخبير: %s (%s)\nالدور: %s\nالمهمة: %s\nالرموز المطلوبة بالضبط: %s\n\n"
        "البيانات المتاحة:\n%s%s%s\n\nأعط رأيك الآن بصيغة JSON فقط."
        % (advisor_id, config.ADVISOR_NAMES_AR.get(advisor_id, advisor_id), PERSONAS.get(advisor_id, ""),
           REMITS[advisor_id], ", ".join(usable), "\n-----\n".join(blocks), notes_block, extra))
    if reminder:
        user_prompt = user_prompt + "\n\n" + reminder
    payload = client.complete_json(_batch_system_prompt(advisor_id) + window_note(), user_prompt)
    if not isinstance(payload, dict):
        raise model.ModelError("الرد ليس كائناً")
    key = "cautions" if advisor_id in CAUTION_ADVISORS else "opinions"
    items = payload.get(key)
    if not isinstance(items, list) or not items:
        raise model.ModelError("القائمة %s مفقودة" % key)
    return items


def _parse_items(advisor_id, usable, items, attempt):
    """يتحقق من كل عنصر في الرد رمزاً رمزاً. يرجع (آراء، حالات، حذر)."""
    _record_raw(advisor_id, items)
    got, got_status, caut = {}, [], {}
    for item in items:
        if not isinstance(item, dict):
            continue
        symbol = str(item.get("symbol") or "").strip()
        if symbol not in usable or symbol in got or symbol in caut:
            continue
        try:
            if advisor_id in CAUTION_ADVISORS:
                value = model._as_float(item.get("caution"), "caution")
                if not 0.0 <= value <= 1.0:
                    raise model.ModelError("درجة الحذر خارج المدى")
                ev = item.get("evidence")
                probe = {"evidence": ev, "invalidation": "حذر استشاري"}
                professional_reason(probe, "x")
                reason = str(item.get("reason") or "").strip()[:300]
                caut[symbol] = {"caution": round(value, 3), "reason": reason}
                got[symbol] = advisors.Opinion(advisor_id, symbol, 0.0, 0.0, "حذر %.2f: %s" % (value, reason))
                got_status.append(ModelCallStatus(advisor_id, symbol, True, attempt))
            else:
                item.setdefault("advisor", advisor_id)
                parsed = model.validate_opinion(item, symbol, set(REMITS) | {advisor_id})
                if parsed[0] is None:
                    got[symbol] = advisors.Opinion(advisor_id, symbol, 0.0, 0.0, parsed[1])
                else:
                    stance, confidence, reason = parsed
                    reason = professional_reason(item, reason)
                    got[symbol] = advisors.Opinion(advisor_id, symbol, stance, confidence, reason)
                got_status.append(ModelCallStatus(advisor_id, symbol, True, attempt))
        except model.ModelError as exc:
            got[symbol] = _batch_error_item(advisor_id, symbol, "رُفض رأي هذا الرمز: %s" % exc)
            got_status.append(ModelCallStatus(advisor_id, symbol, False, attempt, str(exc)))
    return got, got_status, caut


def _retry_missing(client, advisor_id, state, missing, blocks_by_symbol, got, got_status, caut):
    """مكالمة تكميلية واحدة للرموز التي غاب رأيها أو رُفض.

    8 ديسمبر 2026: كانت الرموز الغائبة من الرد (أو التي رُفض رأيها) تُسجَّل فاشلة
    وتُنقص اللوحة، والخبير قد يصير صامتاً في الدورة كلها. الآن يُسأل عنها مرة
    واحدة في مكالمة أصغر، وما لا يعود يبقى فاشلاً بسببه الأصلي."""
    usable = [symbol for symbol in missing if symbol in blocks_by_symbol]
    if not usable:
        return got, got_status, caut
    blocks = [blocks_by_symbol[symbol] for symbol in usable]
    reasons = {}
    for row in got_status:
        if not row.ok and row.symbol in usable:
            reasons.setdefault(row.symbol, row.error)
    note = "؛ ".join("%s (%s)" % (symbol, reasons.get(symbol) or "لم يصل رأي") for symbol in usable[:12])
    reminder = ("تنبيه: المحاولة السابقة لم تُرجع رأياً صالحاً لهذه الرموز: %s. "
                "أعد الآن رأياً لكل رمز منها بالضبط، بصيغة JSON صحيحة، ولا شيء غيرها." % note)
    try:
        items = _ask_chunk(client, advisor_id, state, usable, blocks, reminder)
        new_got, new_status, new_caut = _parse_items(advisor_id, usable, items, 2)
    except model.ModelError:
        return got, got_status, caut
    replaced = {row.symbol for row in new_status if row.ok}
    if not replaced:
        return got, got_status, caut
    got_status = [row for row in got_status if not (row.symbol in replaced and not row.ok)]
    for row in new_status:
        if row.symbol in replaced and row.ok:
            got[row.symbol] = new_got[row.symbol]
            got_status.append(row)
            if row.symbol in new_caut:
                caut[row.symbol] = new_caut[row.symbol]
    return got, got_status, caut


def _batch_chunk(client, advisor_id, snapshot, state, symbols, facts=None):
    """مكالمة واحدة تغطي دفعة رموز. تُرجع (آراء، حذر، حالات)."""
    blocks, usable = _chunk_blocks(advisor_id, symbols, snapshot, facts)
    opinions, caution, statuses = [], {}, []
    for symbol in symbols:
        if symbol not in usable:
            opinions.append(advisors.Opinion(advisor_id, symbol, 0.0, 0.0, "بيانات السوق غير كافية لهذا الرمز اليوم."))
            statuses.append(ModelCallStatus(advisor_id, symbol, False, 0, "بيانات غير كافية").as_dict())
    if not usable:
        return opinions, caution, statuses

    blocks_by_symbol = dict(zip(usable, blocks))
    reminder = ""
    last_error = ""
    for attempt in range(2):
        try:
            items = _ask_chunk(client, advisor_id, state, usable, blocks, reminder)
            got, got_status, caut = _parse_items(advisor_id, usable, items, attempt + 1)
            valid = [row for row in got_status if row.ok]
            if not valid:
                raise model.ModelError("لا رأي صالحاً في الرد")
            missing = [symbol for symbol in usable
                       if not any(row.ok and row.symbol == symbol for row in got_status)]
            if missing:
                got, got_status, caut = _retry_missing(
                    client, advisor_id, state, missing, blocks_by_symbol, got, got_status, caut)
            for symbol in usable:
                if symbol not in got:
                    got[symbol] = _batch_error_item(advisor_id, symbol, "لم يرد الخبير برأي على هذا الرمز.")
                    got_status.append(ModelCallStatus(advisor_id, symbol, False, attempt + 1, "غاب الرمز من الرد"))
            opinions.extend(got[symbol] for symbol in usable)
            statuses.extend(row.as_dict() for row in got_status)
            return opinions, caut, statuses
        except model.ModelError as exc:
            last_error = str(exc)
            if isinstance(exc, model.RateLimitError):
                break
            reminder = "تنبيه: المحاولة السابقة رفضت (%s). أعد JSON صالحاً فقط." % last_error
    for symbol in usable:
        opinions.append(advisors.Opinion(advisor_id, symbol, 0.0, 0.0, "تعذر الحصول على رأي صالح من النموذج: %s" % last_error))
        statuses.append(ModelCallStatus(advisor_id, symbol, False, 2, last_error).as_dict())
    return opinions, {}, statuses


def model_opinions(client, snapshot, state, advisor_ids: List[str], facts=None) -> Tuple[Dict[str, List[advisors.Opinion]], List[dict]]:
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
    cautions: Dict[str, Dict[str, dict]] = {}
    for advisor_id in advisor_ids:
        if advisor_id not in REMITS or not ADVISOR_SYMBOLS.get(advisor_id):
            continue
        items, caut, sts = model_expert_batch(client, advisor_id, snapshot, state, facts)
        statuses.extend(sts)
        if advisor_id in CAUTION_ADVISORS:
            for symbol, row in caut.items():
                cautions.setdefault(symbol, {})[advisor_id] = row
            continue  # لا صوت في الدرجة الصافية
        opinions[advisor_id] = items
    state["caution"] = {"date": _d.isoformat(), "by_symbol": cautions}
    return opinions, statuses
