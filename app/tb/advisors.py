"""المستشارون العشرة.

كل مستشار هنا دالة حتمية (rules-based) تقرأ بيانات السوق وتصدر رأياً مكتوباً.
لا يوجد نموذج لغوي ولا شبكة عصبية في هذه النسخة؛ التفاصيل في README_AR.md.
"""

import json
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from . import config


# ---------------------------------------------------------------------------
# أدوات حسابية
# ---------------------------------------------------------------------------
def closes(snapshot, symbol):
    entry = snapshot.get("symbols", {}).get(symbol)
    if not entry:
        return []
    return [point["close"] for point in entry.get("history", [])]


def sma(values, n):
    if len(values) < n or n <= 0:
        return None
    return sum(values[-n:]) / n


def pct_change(values, n):
    if len(values) <= n or values[-n - 1] == 0:
        return None
    return (values[-1] / values[-n - 1]) - 1.0


def rsi(values, n=14):
    if len(values) <= n:
        return None
    gains, losses = 0.0, 0.0
    for i in range(-n, 0):
        change = values[i] - values[i - 1]
        if change >= 0:
            gains += change
        else:
            losses -= change
    if losses == 0:
        return 100.0
    rs = (gains / n) / (losses / n)
    return 100.0 - (100.0 / (1.0 + rs))


def atr_pct(values, n=14):
    if len(values) <= n:
        return None
    moves = [abs(values[i] - values[i - 1]) / values[i - 1] for i in range(-n, 0) if values[i - 1]]
    if not moves:
        return None
    return sum(moves) / len(moves)


def clamp(value, low, high):
    return max(low, min(high, value))


# ---------------------------------------------------------------------------
# هياكل البيانات
# ---------------------------------------------------------------------------
@dataclass
class Opinion:
    advisor: str
    symbol: str
    stance: float          # من -1 إلى 1
    confidence: float      # من 0 إلى 1
    reason: str
    # 19 ديسمبر 2026: لما التجميع بالعائلات يشتغل، الرأي يمثل عائلة كاملة.
    # members بيحفظ آراء الأعضاء الأصليين (للتسجيل والتعلّم وأسماء الاستراتيجيات).
    members: List["Opinion"] = field(default_factory=list)

    @property
    def active(self):
        return abs(self.stance) > 0.05 and self.confidence > 0.05


@dataclass
class RiskVerdict:
    approved: bool
    max_notional_pct: float
    stop_pct: float
    notes: List[str] = field(default_factory=list)


@dataclass
class DisciplineVerdict:
    allowed: bool
    notes: List[str] = field(default_factory=list)


def _abstain(advisor, reason, symbol="*"):
    return Opinion(advisor=advisor, symbol=symbol, stance=0.0, confidence=0.0, reason=reason)


def _missing(advisor, symbol):
    return _abstain(advisor, "لا توجد بيانات سعر متاحة لهذا الرمز اليوم", symbol)


# ---------------------------------------------------------------------------
# 1) البورصة المصرية
# ---------------------------------------------------------------------------
def advisor_egx(snapshot, state):
    """خبير البورصة المصرية: زخم الأسهم القيادية بالجنيه (عائد 20 و5 أيام)."""
    out = []
    for symbol in config.MARKETS["egx"]["symbols"]:
        values = closes(snapshot, symbol)
        if len(values) < 25:
            out.append(_missing("egx", symbol))
            continue
        r20 = pct_change(values, 20)
        r5 = pct_change(values, 5)
        if r20 is None or r5 is None:
            out.append(_missing("egx", symbol))
            continue
        stance = clamp(r20 * 12 + r5 * 6, -1.0, 1.0)
        confidence = clamp(abs(r20) * 8 + 0.25, 0.25, 0.85)
        trend = "صاعد" if r20 > 0 else "هابط"
        out.append(Opinion("egx", symbol, stance, confidence,
                           "الاتجاه %s: عائد عشرين يوماً %.1f%% وعائد خمسة أيام %.1f%%."
                           % (trend, r20 * 100, r5 * 100)))
    return out


# ---------------------------------------------------------------------------
# 2) الأسهم العالمية
# ---------------------------------------------------------------------------
def advisor_global(snapshot, state):
    out = []
    for symbol in config.MARKETS["global"]["symbols"]:
        values = closes(snapshot, symbol)
        if len(values) < 25:
            out.append(_missing("global", symbol))
            continue
        r20 = pct_change(values, 20)
        r5 = pct_change(values, 5)
        if r20 is None or r5 is None:
            out.append(_missing("global", symbol))
            continue
        stance = clamp(r20 * 10 + r5 * 5, -1.0, 1.0)
        confidence = clamp(abs(r20) * 8 + 0.2, 0.2, 0.8)
        out.append(Opinion("global", symbol, stance, confidence,
                           "عائد عشرين يوماً %.1f%% وعائد خمسة أيام %.1f%%."
                           % (r20 * 100, r5 * 100)))
    return out


# ---------------------------------------------------------------------------
# 3) البيتكوين والعملات الكبيرة
# ---------------------------------------------------------------------------
def advisor_crypto_majors(snapshot, state):
    out = []
    for symbol in ["BTCUSDT", "ETHUSDT"]:
        values = closes(snapshot, symbol)
        if len(values) < 55:
            out.append(_missing("crypto_majors", symbol))
            continue
        r20 = pct_change(values, 20)
        trend = sma(values, 50)
        if r20 is None or trend is None:
            out.append(_missing("crypto_majors", symbol))
            continue
        above = values[-1] > trend
        stance = clamp(r20 * 8 + (0.35 if above else -0.35), -1.0, 1.0)
        confidence = clamp(abs(r20) * 6 + 0.3, 0.3, 0.85)
        out.append(Opinion("crypto_majors", symbol, stance, confidence,
                           "السعر %s المتوسط خمسين يوماً، وعائد عشرين يوماً %.1f%%."
                           % ("أعلى من" if above else "أقل من", r20 * 100)))
    return out


# ---------------------------------------------------------------------------
# 4) العملات البديلة والتمويل اللامركزي
# ---------------------------------------------------------------------------
def advisor_altcoins(snapshot, state):
    symbol = "SOLUSDT"
    values = closes(snapshot, symbol)
    if len(values) < 25:
        return [_missing("altcoins", symbol)]
    r14 = pct_change(values, 14)
    if r14 is None:
        return [_missing("altcoins", symbol)]
    if abs(r14) < 0.05:
        return [Opinion("altcoins", symbol, 0.0, 0.2,
                        "لا اتجاه واضح؛ عائد أربعة عشر يوماً %.1f%% فقط." % (r14 * 100))]
    stance = clamp(r14 * 5, -1.0, 1.0)
    confidence = clamp(abs(r14) * 4, 0.2, 0.6)
    return [Opinion("altcoins", symbol, stance, confidence,
                    "عائد أربعة عشر يوماً %.1f%% بمخاطر أعلى من العملات الكبيرة."
                    % (r14 * 100))]


# ---------------------------------------------------------------------------
# 5) التحليل الفني
# ---------------------------------------------------------------------------
def advisor_technical(snapshot, state):
    out = []
    for market in config.MARKETS.values():
        for symbol in market["symbols"]:
            values = closes(snapshot, symbol)
            if len(values) < 55:
                out.append(_missing("technical", symbol))
                continue
            fast = sma(values, 20)
            slow = sma(values, 50)
            strength = rsi(values, 14)
            if fast is None or slow is None or strength is None:
                out.append(_missing("technical", symbol))
                continue
            score = 0.0
            notes = []
            if fast > slow:
                score += 0.4
                notes.append("المتوسط العشرين أعلى من الخمسين")
            else:
                score -= 0.4
                notes.append("المتوسط العشرين أقل من الخمسين")
            if strength < 35:
                score += 0.4
                notes.append("مؤشر القوة %.0f في منطقة تشبع بيعي" % strength)
            elif strength > 70:
                score -= 0.3
                notes.append("مؤشر القوة %.0f في منطقة تشبع شرائي" % strength)
            stance = clamp(score, -1.0, 1.0)
            confidence = clamp(0.35 + abs(score) * 0.4, 0.3, 0.8)
            out.append(Opinion("technical", symbol, stance, confidence, "، ".join(notes) + "."))
    return out


# ---------------------------------------------------------------------------
# 6) التحليل الأساسي (يحتاج ملف بيانات يضعه المستخدم)
# ---------------------------------------------------------------------------
def advisor_fundamental(snapshot, state):
    path = config.DATA_DIR / "fundamentals.json"
    if not path.exists():
        return [_abstain("fundamental",
                         "لا يوجد ملف بيانات أساسية (data/fundamentals.json)، فالمستشار ممتنع اليوم.")]
    try:
        with path.open(encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return [_abstain("fundamental", "ملف البيانات الأساسية غير صالح، فالمستشار ممتنع اليوم.")]

    out = []
    for market in config.MARKETS.values():
        for symbol in market["symbols"]:
            row = data.get(symbol)
            if not row:
                out.append(_abstain("fundamental", "لا توجد بيانات أساسية لهذا الرمز في الملف.", symbol))
                continue
            pe = row.get("pe")
            pe_avg = row.get("pe_avg")
            growth = row.get("growth", 0.0)
            if pe is None or pe_avg in (None, 0):
                out.append(_abstain("fundamental", "بيانات التقييم ناقصة لهذا الرمز.", symbol))
                continue
            cheap = (pe_avg - pe) / pe_avg
            stance = clamp(cheap * 1.5 + growth * 2.0, -1.0, 1.0)
            confidence = clamp(0.3 + abs(cheap), 0.3, 0.7)
            out.append(Opinion("fundamental", symbol, stance, confidence,
                               "مضاعف الربحية %.1f مقابل متوسط %.1f، والنمو %.1f%%."
                               % (pe, pe_avg, growth * 100)))
    return out


# ---------------------------------------------------------------------------
# 7) الأخبار والاقتصاد الكلي (يحتاج ملف مدخلات يضعه المستخدم)
# ---------------------------------------------------------------------------
def advisor_macro(snapshot, state):
    """قراءة اقتصادية كلية: من ملف macro.json إن وُجد، وإلا من اتساع السوق المحسوب من الأسعار."""
    regime = None
    note = ""
    path = config.DATA_DIR / "macro.json"
    if path.exists():
        try:
            with path.open(encoding="utf-8") as handle:
                payload = json.load(handle)
            regime = str(payload.get("regime", "neutral"))
            note = "النظام الاقتصادي المسجل في ملف المدخلات: %s" % {
                "risk_on": "ميل للمخاطرة",
                "neutral": "محايد",
                "risk_off": "تجنب المخاطرة",
            }.get(regime, regime)
        except (OSError, ValueError):
            regime = None

    if regime is None:
        above = 0
        counted = 0
        for market in config.MARKETS.values():
            for symbol in market["symbols"]:
                values = closes(snapshot, symbol)
                trend = sma(values, 50)
                if trend is None:
                    continue
                counted += 1
                if values[-1] > trend:
                    above += 1
        if counted == 0:
            return [_abstain("macro", "لا توجد بيانات كافية لحساب ميل المخاطرة، فالمستشار ممتنع اليوم.")]
        breadth = above / counted
        regime = "risk_on" if breadth >= 0.6 else "risk_off" if breadth <= 0.4 else "neutral"
        note = "ميل المخاطرة من اتساع السوق: %d من %d رموز أعلى من متوسطها الخمسين (%.0f%%)" % (
            above, counted, breadth * 100)

    stance_map = {"risk_on": 0.35, "neutral": 0.0, "risk_off": -0.35}
    stance = stance_map.get(regime, 0.0)
    confidence = 0.35 if stance else 0.15
    out = []
    for market in config.MARKETS.values():
        for symbol in market["symbols"]:
            if not closes(snapshot, symbol):
                out.append(_missing("macro", symbol))
                continue
            out.append(Opinion("macro", symbol, stance, confidence, note + "."))
    return out


# ---------------------------------------------------------------------------
# 8) إدارة المخاطر (ضابط لا صاحب اتجاه)
# ---------------------------------------------------------------------------
def risk_verdict(snapshot, state, market, symbol, market_equity, cash, extra_exposure=0.0):
    notes = []
    stop_pct = config.RISK["default_stop_pct"]
    values = closes(snapshot, symbol)
    volatility = atr_pct(values, 14) if values else None
    if volatility:
        stop_pct = clamp(volatility * 2.0, 0.015, 0.08)
        notes.append("وقف الخسارة %.1f%% مبني على تقلب آخر أربعة عشر يوماً." % (stop_pct * 100))
    else:
        notes.append("وقف الخسارة %.1f%% افتراضي لعدم كفاية البيانات." % (stop_pct * 100))

    held = sum(p.get("notional", 0.0) for p in state.get("positions", []) if p["market"] == market)
    reserved = float(extra_exposure or 0.0)   # قرارات أُقرّت في نفس الدورة ولم تُنفّذ بعد
    exposure = held + reserved
    cap_pct = (config.MARKET_LIMITS.get(market) or {}).get(
        "max_exposure_pct", config.RISK["max_exposure_pct"])
    exposure_after_cap = market_equity * cap_pct
    room = max(0.0, exposure_after_cap - exposure)
    if room <= 0:
        # 19 ديسمبر 2026: الرسالة القديمة كانت تقول «التعرض الإجمالي وصل الحد الأقصى»
        # والتعرض الحقيقي 11.9% من سقف 40%، لأن المساحة كانت محجوزة لقرارات أُقرّت
        # في نفس الدورة وتأجلت (سوق مقفول) فلم تُنفّذ. الرسالة الآن تقول السبب الحقيقي.
        book = config.MARKETS.get(market, {}).get("name_ar", market)
        if reserved > 0:
            return RiskVerdict(False, 0.0, stop_pct, notes + [
                "لا مساحة تعرض في %s: المنفّذ %.1f%% من سقف %.0f%%, و%.1f%% محجوزة لقرارات "
                "أُقرّت في هذه الدورة ولم تُنفّذ بعد." % (
                    book, held / market_equity * 100 if market_equity else 0.0, cap_pct * 100,
                    reserved / market_equity * 100 if market_equity else 0.0)])
        return RiskVerdict(False, 0.0, stop_pct, notes + [
            "لا مساحة تعرض في %s: التعرض المنفّذ %.1f%% بلغ سقف %.0f%%." % (
                book, held / market_equity * 100 if market_equity else 0.0, cap_pct * 100)])

    # سقف المخاطرة لكل صفقة: خاص بالسوق إن وُجد في MARKET_LIMITS، وإلا الافتراضي العام.
    risk_pct = (config.MARKET_LIMITS.get(market) or {}).get(
        "risk_per_trade_pct", config.RISK["risk_per_trade_pct"])
    notional = min(
        market_equity * risk_pct / stop_pct,
        market_equity * config.RISK["max_position_pct"],
        cash,
        room,
    )
    if notional < market_equity * 0.005:
        return RiskVerdict(False, 0.0, stop_pct, notes + ["المبلغ المتاح أصغر من الحد الأدنى المجدي."])
    notes.append("حجم الصفقة %.0f من عملة السوق بعد حدود المخاطر." % notional)
    return RiskVerdict(True, notional / market_equity, stop_pct, notes)


# ---------------------------------------------------------------------------
# 9) الانضباط والنفسية (ضابط)
# ---------------------------------------------------------------------------
def discipline_verdict(state, symbol, today, market=None):
    notes = []
    losses = state.get("counters", {}).get("losses", {}).get(symbol)
    if losses and losses.get("count", 0) >= config.DISCIPLINE["max_consecutive_losses"]:
        last = losses.get("last", "")
        if _days_between(last, today) < config.DISCIPLINE["cool_off_days"]:
            return DisciplineVerdict(False, ["خسارتان متتاليتان على %s؛ فترة تهدئة إلزامية." % symbol])

    opened_today = [p for p in state.get("positions", []) if p.get("opened") == today]
    if len(opened_today) >= config.DISCIPLINE["max_new_positions_per_day"]:
        return DisciplineVerdict(False, ["تم بلوغ الحد اليومي لعدد الصفقات الجديدة."])

    markets = [market] if market else list(config.MARKETS)
    for name in markets:
        start = state.get("start_capital", {}).get(name)
        current = state.get("markets", {}).get(name, {}).get("equity")
        if start and current and current < start * (1 - config.DISCIPLINE["halt_drawdown_pct"]):
            floor = start * (1 - config.DISCIPLINE["halt_drawdown_pct"])
            return DisciplineVerdict(False, [
                "%s بلغ أرضية الحقوق (%.0f%% تحت رأس المال): الرصيد %.2f والأرضية %.2f؛ "
                "إيقاف الصفقات الجديدة فيه." % (
                    config.MARKETS[name]["name_ar"], config.DISCIPLINE["halt_drawdown_pct"] * 100,
                    current, floor)])
    notes.append("لا موانع سلوكية اليوم.")
    return DisciplineVerdict(True, notes)


def _days_between(date_a, date_b):
    from datetime import date

    def parse(value):
        try:
            year, month, day = [int(part) for part in value.split("-")[:3]]
            return date(year, month, day)
        except (ValueError, AttributeError):
            return None

    a, b = parse(date_a), parse(date_b)
    if not a or not b:
        return 999
    return abs((b - a).days)


# ---------------------------------------------------------------------------
# 10) المراجع
# ---------------------------------------------------------------------------
def reviewer_adjust(net_score, votes):
    """يقلل الثقة عند انقسام المستشارين أو عند قلة عدد الآراء، ويسجل سبب القرار."""
    if not votes:
        return 0.0, 0.0, "لا آراء كافية."
    sign = 1 if net_score >= 0 else -1
    agreeing = sum(1 for vote in votes if (vote.stance >= 0) == (sign > 0))
    agreement = agreeing / len(votes)
    multiplier = clamp(0.6 + agreement * 0.8, 0.6, 1.3)
    thin = len(votes) < 3
    if thin:
        multiplier = min(multiplier, 0.9)
    adjusted = clamp(net_score * multiplier, -1.0, 1.0)
    note = "اتفاق المستشارين %.0f%% (عدد الآراء %d)، ومعامل الثقة %.2f%s." % (
        agreement * 100, len(votes), multiplier,
        "، ومخفّض لقلة الآراء" if thin else "")
    return adjusted, agreement, note


def collect_opinions(snapshot, state):
    opinions: Dict[str, List[Opinion]] = {}
    for advisor, function in (
        ("egx", advisor_egx),
        ("global", advisor_global),
        ("crypto_majors", advisor_crypto_majors),
        ("altcoins", advisor_altcoins),
        ("technical", advisor_technical),
        ("fundamental", advisor_fundamental),
        ("macro", advisor_macro),
    ):
        opinions[advisor] = function(snapshot, state)
    return opinions
