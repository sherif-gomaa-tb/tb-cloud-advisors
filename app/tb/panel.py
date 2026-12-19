"""المجلس: تجميع آراء المستشارين وتحويلها إلى قرار واحد قابل للتنفيذ الورقي."""

from dataclasses import dataclass, field
from typing import Dict, List, Optional

from . import advisors, config, families, learning, strategies

CAUTION_MAX_CUT = 0.5


@dataclass
class Decision:
    market: str
    symbol: str
    action: str                 # BUY أو HOLD
    net_score: float
    agreement: float
    notional: float
    stop_pct: float
    reason: str
    votes: List[advisors.Opinion] = field(default_factory=list)
    blocked_by: List[str] = field(default_factory=list)
    strategy: List[str] = field(default_factory=list)
    # 19 ديسمبر 2026: قياس أثر مسار الإغلاق البشري على القرار. الدرجة اللي كان
    # القرار هياخدها لو الأوزان جت من الصفقات اللي قفلها إنسان وحده، وهل ده كان
    # بيغيّر قرار الدخول. قياس فقط: القرار نفسه بيتاخد بالأوزان التشغيلية.
    manual_lane_score: Optional[float] = None
    manual_lane_changed: bool = False
    # 19 ديسمبر 2026 (المرحلة 4 (ج)): آراء الخبراء الأفراد (مش صوت العائلة)،
    # وعدد العائلات المختلفة اللي صوّتت. family_count = None يعني التجميع مقفول.
    member_opinions: List[advisors.Opinion] = field(default_factory=list)
    family_count: Optional[int] = None


def _market_of(symbol):
    for market, spec in config.MARKETS.items():
        if symbol in spec["symbols"]:
            return market
    return None


def _apply_caution(state, symbol, notional, today):
    """حذر الخبيرين الاستشاريين: يقلّل حجم الصفقة فقط (حتى النصف)، لا يزيده ولا يمنع الصفقة ولا يمس الوقف أو الحدود."""
    info = state.get("caution") or {}
    if info.get("date") != today:
        return notional, ""
    rows = (info.get("by_symbol") or {}).get(symbol) or {}
    values = []
    for row in rows.values():
        try:
            values.append(max(0.0, min(1.0, float(row.get("caution", 0.0)))))
        except (TypeError, ValueError, AttributeError):
            continue
    if not values:
        return notional, ""
    cut = max(values) * CAUTION_MAX_CUT
    if cut <= 0.0:
        return notional, ""
    return notional * (1.0 - cut), " خفّض الخبراء الاستشاريون الحجم %.0f%% (حذر)." % (cut * 100)


EXTENSION_LOOKBACK = 20


def extension_pct(snapshot, symbol):
    """عائد آخر 20 يوماً من إغلاقات اللقطة نفسها، أو None لو التاريخ أقصر من اللازم."""
    entry = snapshot.get("symbols", {}).get(symbol) or {}
    closes = [point["close"] for point in entry.get("history", [])]
    if len(closes) < EXTENSION_LOOKBACK + 1:
        return None
    base = closes[-(EXTENSION_LOOKBACK + 1)]
    if not base:
        return None
    return closes[-1] / base - 1.0


def score_symbol(opinions, weights, aggregate=None):
    """درجة صافية لكل رمز: مجموع (الرأي × الثقة × وزن المستشار) مقسوماً على كتلة الأوزان.

    19 ديسمبر 2026 (مسار الظل): `aggregate` يحدد التجميع صراحةً بدل ما يقرأ الفلاج.
    مسار الظل بيحسب المسارين جنب بعض في نفس الدورة، فلازم يقدر يطلب كل واحد بعينه.
    None = اقرأ الفلاج (السلوك الافتراضي كما هو).
    """
    use_families = families.enabled() if aggregate is None else bool(aggregate)
    if use_families:
        opinions, family_weights = families.collapse(opinions, weights)
        weights = dict(weights, **family_weights)
    per_symbol: Dict[str, Dict[str, object]] = {}
    for advisor, items in opinions.items():
        weight = weights.get(advisor, 1.0)
        for opinion in items:
            if opinion.symbol == "MARKET":
                continue
            bucket = per_symbol.setdefault(opinion.symbol, {"net": 0.0, "mass": 0.0, "votes": []})
            bucket["net"] += opinion.stance * opinion.confidence * weight
            bucket["mass"] += abs(opinion.confidence * weight)
            bucket["votes"].append(opinion)
    scored = {}
    for symbol, bucket in per_symbol.items():
        mass = bucket["mass"]
        scored[symbol] = (bucket["net"] / mass if mass else 0.0, bucket["votes"])
    return scored


def operational_weights(state):
    """الأوزان التشغيلية: أوزان الحالة بعد معامل المدرب (نطاق 0.5 إلى 1.5).

    مستخرجة في دالة واحدة (19 ديسمبر 2026) عشان مسار الظل يستخدم نفس الأوزان
    بالحرف؛ أي نسخة تانية كانت هتفتح باب فرق صامت بين المسارين.
    """
    weights = dict(state.get("weights", {}))
    try:  # معامل المدرب: نطاق 0.5 إلى 1.5، لا يمس أي حد مخاطرة
        for _adv, _m in ((state.get("coach") or {}).get("mult") or {}).items():
            weights[_adv] = weights.get(_adv, 1.0) * max(0.5, min(1.5, float(_m)))
    except (TypeError, ValueError):
        pass
    return weights


def decide(snapshot, state, opinions, today):
    """قرارات اليوم لكل رمز، بعد المراجع ثم المخاطر ثم الانضباط."""
    weights = operational_weights(state)
    # 19 ديسمبر 2026 (المرحلة 4 (ج)): مع التجميع بالعائلات، العائلة صوت واحد.
    # الأوزان بتتقرأ لكل عضو زي ما هي، ووزن العائلة = متوسط أوزان أعضائها.
    # التجميع بقى جوه `score_symbol` عبر `aggregate`، فمسار الظل بيستخدم نفس الدالة.
    scored = score_symbol(opinions, weights, aggregate=families.enabled())
    decisions: List[Decision] = []
    planned: Dict[str, float] = {}   # تعرض الصفقات المقرّة في هذه الدورة لكل سوق

    # 19 ديسمبر 2026: أولوية التوزيع بالدرجة الأعلى لا بالأبجدية. المساحة والسقوف
    # تُستهلك بالترتيب، فكان الاسم الأبجدي أولاً يأخذها ويُحرم الأعلى درجة. الترتيب
    # الآن بقوة الدرجة (مطلقها، فالبيع القوي مثل الشراء القوي)، والرمز يفصل عند التساوي
    # ليبقى الترتيب ثابتاً بين الدورات.
    ordered = sorted(scored.items(), key=lambda item: (-abs(item[1][0]), item[0]))
    for symbol, (net, votes) in ordered:
        market = _market_of(symbol)
        if not market:
            continue
        if symbol not in snapshot.get("symbols", {}):
            continue  # لا قرارات على رموز بلا بيانات اليوم؛ المستشارون امتنعوا عنها أصلاً

        active = [vote for vote in votes if vote.active]
        # الآراء الأصلية محفوظة جانباً: التخزين والتعلّم وأسماء الاستراتيجيات وصوت
        # trend القائد كلهم بيفضلوا يشوفوا الخبراء الأفراد، مش صوت العائلة.
        members = [member for vote in votes for member in (vote.members or [])] or list(votes)
        adjusted, agreement, review_note = advisors.reviewer_adjust(net, active)
        equity = state["markets"][market]["equity"]
        cash = state["markets"][market]["cash"]

        if len(active) < config.DECISION["min_votes"]:
            decisions.append(Decision(market, symbol, "HOLD", adjusted, agreement, 0.0, 0.0,
                                      "لا قرار: عدد الآراء الفاعلة %d أقل من الحد الأدنى %d."
                                      % (len(active), config.DECISION["min_votes"]), votes))
            continue

        wants_long = adjusted >= config.DECISION["min_net_score"]
        wants_short = config.DECISION["allow_short"] and adjusted <= -config.DECISION["min_net_score"]
        if agreement < config.DECISION["min_agreement"] or not (wants_long or wants_short):
            decisions.append(Decision(market, symbol, "HOLD", adjusted, agreement, 0.0, 0.0,
                                      "لا قرار: الدرجة الصافية %.2f ونسبة الاتفاق %.0f%%. %s"
                                      % (adjusted, agreement * 100, review_note), votes))
            continue

        # 8 ديسمبر 2026: حارس التمدد — لا دخول مع اتجاه ممدود (بيع بعد هبوط حاد أو شراء
        # بعد صعود حاد). العتبة نفسها على الجهتين، ولا يمنع الدخول عكس الحركة (الارتداد).
        # التغيير الوحيد هو منع الدخول؛ الوقف والحجم وقواعد الخروج لا تمر من هنا.
        cap = config.DECISION.get("max_extension_pct")
        extension = extension_pct(snapshot, symbol)
        chasing = False
        if cap and extension is not None:
            chasing = (wants_long and extension >= cap) or (wants_short and extension <= -cap)
        if chasing:
            decisions.append(Decision(market, symbol, "HOLD", adjusted, agreement, 0.0, 0.0,
                                      "لا قرار: الحركة ممدودة (عائد 20 يوماً %.1f%%)؛ لا دخول مع اتجاه ممدود."
                                      % (extension * 100), votes, blocked_by=["extension"]))
            continue

        risk = advisors.risk_verdict(snapshot, state, market, symbol, equity, cash,
                                     extra_exposure=planned.get(market, 0.0))
        if not risk.approved:
            decisions.append(Decision(market, symbol, "HOLD", adjusted, agreement, 0.0, risk.stop_pct,
                                      "رفضت إدارة المخاطر: " + " ".join(risk.notes), votes,
                                      blocked_by=["risk"]))
            continue

        discipline = advisors.discipline_verdict(state, symbol, today, market)
        if not discipline.allowed:
            decisions.append(Decision(market, symbol, "HOLD", adjusted, agreement, 0.0, risk.stop_pct,
                                      "منع الانضباط: " + " ".join(discipline.notes), votes,
                                      blocked_by=["discipline"]))
            continue

        notional = equity * risk.max_notional_pct
        notional, caution_note = _apply_caution(state, symbol, notional, today)
        action = "BUY" if wants_long else "SELL"
        reason = "درجة صافية %.2f مع %s %s%s" % (adjusted, review_note, " ".join(risk.notes), caution_note)
        tags = strategies.tags_for([vote for vote in members if vote.active], action) or ["panel"]
        planned[market] = planned.get(market, 0.0) + notional
        decision = Decision(market, symbol, action, adjusted, agreement, notional,
                            risk.stop_pct, reason, votes, strategy=tags)
        decision.member_opinions = members
        decision.family_count = families.count(votes) if families.enabled() else None
        decisions.append(decision)
    # كل قرار بيحمل آراء الأفراد وعدد العائلات، حتى قرارات الانتظار: البوابة
    # والتقارير بيقروا الحقلين دول، ومش مضمون إن القرار عدّى من فرع الدخول.
    for decision in decisions:
        if not decision.member_opinions:
            decision.member_opinions = [member for vote in decision.votes
                                        for member in (vote.members or [])] or list(decision.votes)
        if decision.family_count is None and families.enabled():
            decision.family_count = families.count(decision.votes)
    _attach_manual_lane(decisions, opinions, state)
    return decisions


def _attach_manual_lane(decisions, opinions, state):
    """يحسب لكل قرار درجته في مسار الإغلاق البشري، وهل كان هيتغير.

    ده اللي بيخلي السؤال «الأوزان اتغيرت كذا بسبب الصفقات البشرية، وأثرها على
    القرار كان كذا» له جواب برقم، من غير ما المسار البشري يمس القرار التشغيلي.
    """
    weights = learning.manual_lane_weights(state)
    if not weights:
        return
    # بلا تجميع بالعائلات: المسار البشري قياس على الآراء كما هي، وده سلوكه قبل
    # مسار الظل — ما نغيّرش معنى مقياس قائم وانت وإحنا بنضيف مقياساً جديداً.
    scored = score_symbol(opinions, weights, aggregate=False)
    threshold = config.DECISION["min_net_score"]
    for decision in decisions:
        entry = scored.get(decision.symbol)
        if not entry:
            continue
        active = [vote for vote in entry[1] if vote.active]
        lane_adjusted, _agreement, _note = advisors.reviewer_adjust(entry[0], active)
        decision.manual_lane_score = round(lane_adjusted, 3)
        decision.manual_lane_changed = bool(
            (decision.net_score >= threshold) != (lane_adjusted >= threshold)
            or (decision.net_score <= -threshold) != (lane_adjusted <= -threshold))
