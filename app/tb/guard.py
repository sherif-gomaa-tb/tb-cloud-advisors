"""حارس الكتب: إيقاف مقفول، سقف تعرض 85%، حجم واعٍ بالاتجاه، قفل المتحكم، سجل منع.

مواصفة المدير التنفيذي (6 ديسمبر 2026، عبر Main) بعد تعديلها الأخير:
- لا سقف لعدد الأسماء. سقف التعرض 85% هو الذي يقوم بعمل سقف الأسماء.
- الكتاب الذي هو على 85% أو أكثر يحتفظ بتنويعه: الدخول الجديد يُحجم بحيث يبقى
  التعرض عند 85% أو أقل، وبحد أدنى 5% لكل اسم.
- التكبير اتجاهي: يُكبَّر الاسم فقط إذا كانت الدرجة تتفق مع الجهة التي هو عليها.
  SELL على مركز قصير = اتفاق. BUY على مركز قصير = خروج.
- الإيقاف مقفول (latch) ولا ترفعه الدورة.

لم يُنشر بعد: لا يملك هذا الوكيل صلاحية كتابة على محتوى المستودع.
"""

BASELINE_DATE = "2026-12-06"
BASELINE = {"egx": 100000.0, "global": 5988.75, "crypto": 4018.81}
HALT_LEVEL = {"egx": 85000.0, "global": 5090.44, "crypto": 3415.99}
HALT_KEY = "book_halt"
BLOCK_KEY = "block_log"
SIZE_PCT = 0.12
SIZE_FLOOR_PCT = 0.05
EXPOSURE_CAP = 0.85
SHORT_MARKETS = ("crypto",)


def _equity(state, book):
    try:
        return float(((state or {}).get("markets") or {}).get(book, {}).get("equity") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def latch(state, today=""):
    """يقفل أي كتاب بلغ خط الإيقاف. القفل لا يُرفع تلقائياً."""
    state = state if state is not None else {}
    halt = state.setdefault(HALT_KEY, {})
    for book, level in HALT_LEVEL.items():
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


def block_reason(state, book, symbol=None, pending=None):
    """سبب منع الدخول الآن، أو None إن كان مسموحاً. لا سقف أسماء."""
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


def clamp(notional, state, book):
    """سقف صارم بعد أي تسعير من المتحكم."""
    return min(float(notional or 0.0), _equity(state, book) * SIZE_PCT)
