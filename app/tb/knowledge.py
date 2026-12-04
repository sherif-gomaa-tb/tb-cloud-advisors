"""مكتبة ملاحظات المعرفة: ملخصات أصلية قصيرة عن مفاهيم التحليل الفني وإدارة المخاطر.

لا يوجد نص من كتب أو مصادر محمية؛ كل ملاحظة من كتابتنا مع سطر مصدر واضح.
تُرفق الملاحظات المناسبة بسؤال كل مستشار ذكاء اصطناعي في الدورة اليومية،
ويمكن إغلاقها بالكامل بمتغير البيئة TB_KNOWLEDGE=off أو من إعدادات البرنامج.
لا يتعلم النموذج من هذه الملاحظات بشكل دائم؛ تُقرأ من جديد في كل دورة.
"""

import os
from pathlib import Path

KNOWLEDGE_DIR = Path(__file__).resolve().parent.parent / "knowledge"

# لكل مستشار من أصحاب الآراء بالنموذج: ملاحظة إلى ثلاث ملاحظات مناسبة لمهمته
# (المكتبة كلها متاحة لشاشة المحادثة، وما لا يُرفق بسؤال مستشار يبقى مرجعاً في التقرير)
ADVISOR_NOTES = {
    "technical": ["candlestick-patterns.md", "chart-patterns.md", "dow-theory.md"],
    "crypto_majors": ["crypto-specific.md", "volatility-atr.md", "wyckoff.md"],
    "altcoins": ["crypto-specific.md", "position-sizing.md", "small-samples.md"],
    "fundamental": ["volume.md", "crypto-specific.md", "portfolio-basics.md"],
    "macro": ["trend.md", "divergence.md", "behavioral-biases.md"],
    "trend": ["trend.md", "moving-averages.md", "dow-theory.md"],
    "meanrev": ["rsi.md", "divergence.md", "support-resistance.md"],
    "volatility": ["volatility-atr.md", "position-sizing.md", "kelly-lite.md"],
    "risk_expert": ["risk-management.md", "risk-of-ruin.md", "expected-value.md"],
    "skeptic": ["behavioral-biases.md", "variance-streaks.md", "small-samples.md"],
}

# حد أقصى لحجم الملاحظات المرفقة بكل سؤال، حتى تبقى الطلبات صغيرة ضمن الطبقة المجانية
MAX_CHARS = 2600


def enabled():
    return os.environ.get("TB_KNOWLEDGE", "on").strip().lower() not in ("off", "0", "false")


def notes_for(advisor_id):
    """نص الملاحظات المناسبة لمستشار معيّن، أو سلسلة فارغة عند الإغلاق أو عدم وجود ملاحظات."""
    if not enabled():
        return ""
    names = ADVISOR_NOTES.get(advisor_id) or []
    parts = []
    total = 0
    for name in names:
        path = KNOWLEDGE_DIR / name
        try:
            text = path.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if not text:
            continue
        if total + len(text) > MAX_CHARS:
            break
        parts.append(text)
        total += len(text)
    return "\n\n".join(parts)


def library_status():
    """حالة المكتبة للعرض في الواجهة والتقرير: الأسماء الموجودة فعلاً وعددها."""
    found = []
    if KNOWLEDGE_DIR.is_dir():
        found = sorted(p.name for p in KNOWLEDGE_DIR.glob("*.md"))
    return {"enabled": enabled(), "count": len(found), "files": found}
