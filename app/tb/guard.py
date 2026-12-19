"""حارس الكتب: قفل إيقاف مقفول، سقف تعرض واحد، سقف اتجاه واحد، حجم واعٍ بالاتجاه، سجل منع.

مواصفة المدير التنفيذي (6 ديسمبر 2026، عبر Main) بعد تعديلها الأخير:
- لا سقف لعدد الأسماء. سقف التعرض هو الذي يقوم بعمل سقف الأسماء.
- الكتاب الذي هو على السقف أو أكثر يحتفظ بتنويعه: الدخول الجديد يُحجم بحيث يبقى
  التعرض عند السقف أو أقل، وبحد أدنى 5% لكل اسم.
- التكبير اتجاهي: يُكبَّر الاسم فقط إذا كانت الدرجة تتفق مع الجهة التي هو عليها.
  SELL على مركز قصير = اتفاق. BUY على مركز قصير = خروج.
- الإيقاف مقفول (latch) ولا ترفعه الدورة.
- سقف الاتجاه الواحد (6 ديسمبر 2026، بموافقة شريف عبر Main): في كتاب العملات الرقمية
  فقط، لا يُسمح بدخول جديد يدفع جهة واحدة فوق 60% من notional الكتاب المنشور.
  يمنع الدخول فقط ولا يغلق ولا يقلّص أي مركز مفتوح، وكل منع يُسجَّل بنسبتي الجهتين.

19 ديسمبر 2026: طبقتان مختلفتان كانتا تُسمَّيان «الأرضية»، فتُفصلان الآن بأسمائهما:
  * أرضية الحقوق (config.DISCIPLINE.halt_drawdown_pct = 8% تحت رأس المال) هي الأرضية
    الوحيدة التي توقف الدخول، وهي التي تُنفّذ أولاً: 92,000 / 5,520 / 3,680.
  * قفل الحارس (LATCH_LEVEL) طبقة تانية تحتها بمسافة (7,000 / 429.56 / 264.01)،
    لا أرضية بديلة. لا يرفعه إلا طلب صريح من المالك عبر Main.
وسقف التعرض رقم واحد بيد واحدة: EXPOSURE_CAP = 85%، ويُقرأ من config.RISK["max_exposure_pct"].

لم يُنشر بعد: لا يملك هذا الوكيل صلاحية كتابة على محتوى المستودع.
"""

from . import config

BASELINE_DATE = "2026-12-06"
BASELINE = {"egx": 100000.0, "global": 5988.75, "crypto": 4018.81}
# قفل الحارس: طبقة تانية تحت أرضية الحقوق، بمسافة. القيم 85% من أساس 6 ديسمبر.
LATCH_LEVEL = {"egx": 85000.0, "global": 5090.44, "crypto": 3415.99}
HALT_LEVEL = LATCH_LEVEL  # اسم قديم، محفوظ للتوافق فقط
HALT_KEY = "book_halt"
BLOCK_KEY = "block_log"
SIZE_PCT = 0.12
SIZE_FLOOR_PCT = 0.05
# سقف التعرض الذي يقص الدخول: 85% من رأس مال الكتاب. رقم واحد بيد واحدة:
# 19 ديسمبر 2026 صار يُقرأ من config.RISK["max_exposure_pct"]، لأن الرقم كان
# مكتوباً مرتين (هنا 0.85 وهناك 1.00) وrisk_verdict وcontroller بيحسبوا المساحة
# على 100% بينما الحارس يقص عند 85%. التغيير يوحّد المصدر ولا يحرّك الرقم الفعلي:
# الحارس هو آخر من يمسك الحجم قبل التنفيذ (guard.size_for وblock_reason).
EXPOSURE_CAP = config.RISK["max_exposure_pct"]
SHORT_MARKETS = ("crypto",)

# سقف الاتجاه الواحد: إعداد واحد باسم واحد. الكتاب غير المذكور هنا بلا سقف اتجاه.
# 0.60 يعني ألا يزيد اتجاه واحد عن 60% من notional الكتاب المنشور بعد الدخول الجديد.
ONE_SIDE_CAP = {"crypto": 0.60}

# إيقاف الدخول (9 ديسمبر 2026، 6:10 م، بموافقة صاحب الحساب عبر Main): كتب لا يُسمح
# فيها بأي دخول جديد. يمنع الدخول فقط: الستوبات والخروج تُنفَّذ في الخطوة 1 قبل الحارس،
# والمراكز المفتوحة لا تُمس ولا تُقلَّص. كل منع يُسجَّل في block_log بسبب entries_paused.
# 10 ديسمبر 2026، 12:04 م (موافقة صريحة من شريف عبر Main): رُفع الإيقاف عن كتاب الكريبتو
# حتى يعمل سقف صفقات trend اليومي. الإيقاف ما زال متاحاً لأي كتاب بنفس السطر.
# للرجوع: ENTRY_PAUSED = {"crypto": "<الوقت>"} — كلمة واحدة، بلا أي أثر آخر.
ENTRY_PAUSED = {}


def _equity(state, book):
    try:
        return float(((state or {}).get("markets") or {}).get(book, {}).get("equity") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def latch(state, today=""):
    """يقفل أي كتاب بلغ قفل الحارس. القفل لا يُرفع تلقائياً."""
    state = state if state is not None else {}
    halt = state.setdefault(HALT_KEY, {})
    for book, level in LATCH_LEVEL.items():
        equity = _equity(state, book)
        if equity and equity <= level and book not in halt:
            halt[book] = {"at": today, "equity": round(equity, 2), "level": level}
    return dict(halt)


def resume(state, book):
    """رفع القفل بطلب صريح من المدير التنفيذي عبر Main فقط."""
    return ((state or {}).get(HALT_KEY) or {}).pop(book, None)


def halted(state):
    return dict((state or {}).get(HALT_KEY) or {})


def open_positions(state, book):
    return [p for p in (state or {}).get("positions", []) if p.get("market") == book]


def exposure(state, book, pending=None):
    """التعرض الحالي + ما أُقرّ في نفس الدورة ولم يُكتب بعد (pending: كتاب -> مبلغ)."""
    held = sum(float(p.get("notional") or 0) for p in open_positions(state, book))
    return held + float((pending or {}).get(book, 0.0))


def agrees(action, side):
    """هل تتفق الإشارة مع الجهة؟ SELL يوافق short، وBUY يوافق long."""
    return (action == "BUY" and side == "long") or (action == "SELL" and side == "short")


def size_for(state, book, action=None, pending=None):
    """حجم دخول جديد: min(12%، نقد، المساحة) وبحد أدنى 5% إن سمحت المساحة."""
    equity = _equity(state, book)
    if not equity:
        return 0.0
    if action == "SELL" and book not in SHORT_MARKETS:
        return 0.0
    cash = float(((state or {}).get("markets") or {}).get(book, {}).get("cash") or 0.0)
    room = max(0.0, equity * EXPOSURE_CAP - exposure(state, book, pending))
    base = min(equity * SIZE_PCT, cash, room)
    floor = equity * SIZE_FLOOR_PCT
    if base < floor and room >= floor and cash >= floor:
        base = floor
    return max(0.0, base)


def upsize_for(state, book, symbol, action):
    """التكبير اتجاهي فقط: لا تكبير لاسم تختلف إشارته عن جهته."""
    for p in open_positions(state, book):
        if p.get("symbol") != symbol:
            continue
        if not agrees(action, p.get("side", "long")):
            return 0.0
        return max(0.0, _equity(state, book) * SIZE_PCT - float(p.get("notional") or 0))
    return 0.0


def one_side_check(state, book, action, amount, pending_side=None):
    """سقف الاتجاه الواحد: (سبب المنع أو None، تفاصيل للسجل).

    يُقاس على notional المراكز المفتوحة + ما أُقرّ في نفس الدورة لنفس الجهة.
    يمنع الدخول الجديد فقط: لا يمس أي مركز مفتوح ولا يغيّر وقفه أو هدفه.
    """
    cap = ONE_SIDE_CAP.get(book)
    if not cap or action not in ("BUY", "SELL") or float(amount or 0) <= 0:
        return None, None
    side = "short" if action == "SELL" else "long"
    totals = {"long": 0.0, "short": 0.0}
    for p in open_positions(state, book):
        totals["short" if p.get("side") == "short" else "long"] += float(p.get("notional") or 0)
    for (b, s), value in (pending_side or {}).items():
        if b == book and s in totals:
            totals[s] += float(value or 0)
    amount = float(amount)
    other = "long" if side == "short" else "short"
    side_after = totals[side] + amount
    other_after = totals[other]
    total_after = side_after + other_after
    if total_after <= 0:
        return None, None
    share = side_after / total_after
    if share <= cap:
        return None, None
    return "one_side_cap", {
        "side": side,
        "side_pct": round(share * 100, 1),
        "other_pct": round((1.0 - share) * 100, 1),
        "side_notional": round(side_after, 2),
        "other_notional": round(other_after, 2),
        "cap_pct": round(cap * 100, 1),
    }


def block_reason(state, book, symbol=None, pending=None):
    """سبب منع الدخول الآن، أو None إن كان مسموحاً. لا سقف أسماء."""
    if book in ENTRY_PAUSED:
        return "entries_paused"
    if book in halted(state):
        return "halt"
    equity = _equity(state, book)
    if equity and exposure(state, book, pending) >= equity * EXPOSURE_CAP:
        return "exposure_cap"
    if symbol and any(p.get("symbol") == symbol for p in open_positions(state, book)):
        return "already_open"
    return None


def log_block(state, today, book, symbol, reason, extra=None):
    state = state if state is not None else {}
    log = state.setdefault(BLOCK_KEY, [])
    entry = {"date": today, "book": book, "symbol": symbol, "reason": reason}
    if extra:
        entry.update(extra)
    log.append(entry)
    del log[:-200]
    return entry


# ---------------------------------------------------------------------------
# سقف صفقات trend اليومي (10 ديسمبر 2026، موافقة صريحة من شريف عبر Main على الخيار 3)
# في كتاب العملات الرقمية فقط: لا يُسمح بأكثر من 5 صفقات جديدة في اليوم يكون صوت
# trend هو الصوت القائد فيها. يمنع الدخول فقط، ولا يمس وقفاً ولا هدفاً ولا حجماً ولا
# أي صوت أو كتاب آخر. كل منع يُسجَّل في block_log بالسبب trend_daily_cap.
# ---------------------------------------------------------------------------
TREND_DAILY_CAP = 5
TREND_VOICE = "trend"


def leading_voice(votes):
    """الصوت القائد: الخبير صاحب أقوى رأي مطلق (نفس ما يُحفظ في opinions المركز).

    19 ديسمبر 2026: مع التجميع بالعائلات، الآراء أفراد تُقرأ من member_opinions،
    وإلا اختفى صوت trend القائد وسقط سقف صفقاته اليومي بصمت."""
    best, best_abs = "", 0.0
    for vote in votes or []:
        try:
            value = abs(float(getattr(vote, "stance", 0.0) or 0.0))
        except (TypeError, ValueError):
            continue
        if value > best_abs:
            best = str(getattr(vote, "advisor", "") or "")
            best_abs = value
    return best


def trend_entries_today(state, day):
    """عدد صفقات الكريبتو التي قادها trend واتفتحت في يوم معيّن (توقيت القاهرة).

    يُحسب من السجل نفسه لا من عدّاد: المراكز المفتوحة الآن + المغلقة التي فُتحت في
    اليوم، حتى لا يضيع شيء لو أُغلق مركز في نفس اليوم أو أُعيد تحميل الحالة."""
    total = 0
    records = list(state.get("positions") or []) + list(state.get("closed") or [])
    for record in records:
        if record.get("market") != "crypto" or record.get("opened") != day:
            continue
        opinions = record.get("opinions") or {}
        if not opinions:
            continue
        voice = max(opinions.items(), key=lambda item: abs(float(item[1] or 0.0)))[0]
        if voice == TREND_VOICE:
            total += 1
    return total


def trend_cap_check(state, day, decision):
    """سقف trend اليومي. يرجع (محظور؟, المستخدم اليوم, السقف).

    الرجوع بسطر واحد: TREND_DAILY_CAP = 0 يوقف السقف تماماً."""
    used = trend_entries_today(state, day)
    if TREND_DAILY_CAP <= 0:
        return False, used, TREND_DAILY_CAP
    if getattr(decision, "market", None) != "crypto":
        return False, used, TREND_DAILY_CAP
    votes = getattr(decision, "member_opinions", None) or getattr(decision, "votes", None)
    if leading_voice(votes) != TREND_VOICE:
        return False, used, TREND_DAILY_CAP
    return used >= TREND_DAILY_CAP, used, TREND_DAILY_CAP


def clamp(notional, state, book):
    """سقف صارم بعد أي تسعير من المتحكم."""
    return min(float(notional or 0.0), _equity(state, book) * SIZE_PCT)
