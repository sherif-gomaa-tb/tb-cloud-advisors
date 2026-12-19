"""عائلات الخبراء: العائلة صوت واحد، والاتفاق يُحسب على العائلات لا على الأصوات.

19 ديسمبر 2026، المرحلة 4 (ج) من تصميم استقلال الخبراء. السبب مقيس في التصميم:
`technical` و`volatility` في نفس الاتجاه 94.3%، و`technical` و`fundamental` 97.7%،
و54 من 86 رأي متطابق تماماً — أي أن «اتفاق المستشارين 100%» كان نفس الصوت متكرراً
لا تأكيداً مستقلاً.

التعريف بالمعلومة لا بالاسم: الخبراء الذين يقرأون نفس نوع البيانات عائلة واحدة.
- price_structure: الاتجاه والبنية الفنية من أسعار فقط. وفيهم `fundamental` لأن
  مهمته المنصوصة «هيكل السوق والسيولة … من الأرقام المعطاة فقط»، فهو فني بلافتة
  تانية (التصميم يقولها بنفسه)، ولا يوجد في النظام أساسيات كريبتو أصلاً.
- mean_reversion، volatility_risk، flows، macro_breadth، fundamentals، strategies.

الفلاج `config.FAMILY_AGGREGATION` افتراضي **مقفول**: التجميع يغيّر رياضيات القرار
والمقياس (العتبة 0.20 اتحسبت على المقياس القديم)، فتشغيله يحتاج معايرة وبوابة قياس.
"""

from . import advisors, config

FAMILIES = {
    "price_structure": ("technical", "trend", "crypto_majors", "altcoins", "fundamental",
                        "egx_global_technical"),
    "mean_reversion": ("meanrev", "strat_meanrev"),
    "volatility_risk": ("volatility", "risk_expert", "skeptic", "egx_global_risk"),
    "flows": ("strat_funding",),
    "macro_breadth": ("macro",),
    "fundamentals": ("egx_global_fundamental",),
    "strategies": ("strat_breakout", "strat_rotation"),
}

FAMILY_NAMES_AR = {
    "price_structure": "بنية السعر والاتجاه",
    "mean_reversion": "الارتداد",
    "volatility_risk": "التقلب والمخاطر",
    "flows": "التمويل والتدفقات",
    "macro_breadth": "الماكرو والاتساع",
    "fundamentals": "الأساسيات",
    "strategies": "استراتيجيات أخرى",
}

_FAMILY_OF = {}
for _family, _members in FAMILIES.items():
    for _member in _members:
        _FAMILY_OF[_member] = _family


def family_of(advisor_id):
    """عائلة الخبير. أي خبير غير مذكور يبقى عائلة مستقلة باسمه، فلا يُدمج صوته خطأً."""
    advisor_id = str(advisor_id or "")
    if advisor_id.startswith("family:"):
        return advisor_id.split(":", 1)[1]
    return _FAMILY_OF.get(advisor_id, advisor_id)


def family_name(family_id):
    return FAMILY_NAMES_AR.get(family_id, family_id)


def collapse(opinions, weights):
    """يحوّل آراء الخبراء إلى صوت واحد لكل عائلة لكل رمز.

    الطريقة: متوسط مرجّح بـ(الثقة × وزن الخبير). اخترت المتوسط لا «أقوى صوت» لأن
    أقوى صوت يعيد نفس المشكلة: عضو واحد متطرف يقود العائلة، والباقي يصير زينة.
    المتوسط يحفظ اتجاه الأغلبية داخل العائلة ويرفض أن يضاعف عدد أعضائها وزنها:
    ثقة العائلة = متوسط ثقة أعضائها، ووزنها = متوسط أوزانهم.

    يرجع (آراء العائلات، أوزان العائلات) بنفس شكل `opinions` و`weights` اللي
    `panel.score_symbol` بتفهمه، فالتجميع ما يلمسش بقية الحساب.
    """
    per_symbol = {}
    for advisor, items in (opinions or {}).items():
        weight = float((weights or {}).get(advisor, 1.0))
        family = family_of(advisor)
        for opinion in items or []:
            if opinion.symbol == "MARKET":
                continue
            cell = per_symbol.setdefault(opinion.symbol, {}).setdefault(
                family, {"net": 0.0, "mass": 0.0, "conf": 0.0, "weight": 0.0, "members": []})
            cell["net"] += opinion.stance * opinion.confidence * weight
            cell["mass"] += abs(opinion.confidence * weight)
            cell["conf"] += float(opinion.confidence)
            cell["weight"] += weight
            cell["members"].append(opinion)

    family_opinions = {}
    family_weights = {}
    for symbol, families in per_symbol.items():
        for family, cell in families.items():
            count = len(cell["members"]) or 1
            stance = cell["net"] / cell["mass"] if cell["mass"] else 0.0
            confidence = cell["conf"] / count
            weight = cell["weight"] / count
            key = "family:" + family
            family_weights[key] = weight
            family_opinions.setdefault(key, []).append(advisors.Opinion(
                key, symbol, stance, confidence,
                "%s: %d أعضاء (%s)" % (family_name(family), count,
                                       "، ".join(sorted(member.advisor for member in cell["members"]))),
                members=list(cell["members"])))
    return family_opinions, family_weights


def count(votes):
    """عدد العائلات المختلفة في مجموعة آراء (بعد التجميع أو قبله)."""
    families = set()
    for vote in votes or []:
        if not getattr(vote, "active", True):
            continue
        families.add(family_of(getattr(vote, "advisor", "")))
    return len(families)


def enabled():
    return bool(getattr(config, "FAMILY_AGGREGATION", False))
