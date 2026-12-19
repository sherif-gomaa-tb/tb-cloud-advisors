"""الوسيط الورقي: تنفيذ أوامر محاكاة، إدارة المراكز، وحساب النتائج.

لا يوجد أي اتصال بوسيط حقيقي أو منصة تداول. كل شيء هنا محاكاة داخل ملف الحالة.
"""

from datetime import date, datetime, timezone

from . import config


def new_state(today=None):
    today = today or date.today().isoformat()
    markets = {}
    for market, spec in config.MARKETS.items():
        markets[market] = {"cash": float(spec["capital"]), "equity": float(spec["capital"])}
    start_capital = {market: float(spec["capital"]) for market, spec in config.MARKETS.items()}
    return {
        "version": config.VERSION,
        "started": today,
        "start_capital": start_capital,
        "markets": markets,
        "positions": [],
        "closed": [],
        "weights": {advisor: 1.0 for advisor, _ in config.ADVISORS},
        "counters": {"losses": {}},
        "advisor_stats": {advisor: {"votes": 0, "correct": 0} for advisor, _ in config.ADVISORS},
        "equity_history": [],
        "days": [],
        "next_id": 1,
        "last_equity": {},
    }


def _next_id(state):
    value = state.get("next_id", 1)
    state["next_id"] = value + 1
    return value


def market_equity(state, market, snapshot):
    """النقد + قيمة المراكز بسعر السوق الحالي (طويلة وقصيرة)."""
    cash = state["markets"][market]["cash"]
    value = 0.0
    for position in state["positions"]:
        if position["market"] != market:
            continue
        entry = snapshot["symbols"].get(position["symbol"])
        price = entry["price"] if entry else position["entry"]
        if position.get("side", "long") == "short":
            value += (position["entry"] - price) * position["qty"]
        else:
            value += position["qty"] * price
    return cash + value


def total_equity(state, snapshot):
    return sum(market_equity(state, market, snapshot) for market in config.MARKETS)


def open_position(state, decision, price, today, opinions):
    """فتح مركز ورقي (طويل أو قصير). يرجع المركز أو None لو لا توجد سيولة كافية."""
    market = decision.market
    fee_pct = config.FEES["fee_pct"]
    slip = config.FEES["slippage_pct"]
    cash = state["markets"][market]["cash"]
    side = "short" if decision.action == "SELL" else "long"

    notional = min(decision.notional, cash / (1 + fee_pct))
    if notional <= 0:
        return None

    if side == "short":
        entry_price = price * (1 - slip)
        qty = notional / entry_price
        fee = notional * fee_pct
        stop = entry_price * (1 + decision.stop_pct)
        target = entry_price * (1 - decision.stop_pct * config.RISK["reward_multiple"])
        state["markets"][market]["cash"] = max(0.0, cash - fee)
    else:
        entry_price = price * (1 + slip)
        qty = notional / entry_price
        fee = notional * fee_pct
        stop = entry_price * (1 - decision.stop_pct)
        target = entry_price * (1 + decision.stop_pct * config.RISK["reward_multiple"])
        state["markets"][market]["cash"] = max(0.0, cash - notional - fee)

    position = {
        "id": _next_id(state),
        "market": market,
        "side": side,
        "symbol": decision.symbol,
        "qty": qty,
        "entry": entry_price,
        "stop": stop,
        "target": target,
        "opened": today,
        "cost": notional + fee,
        "notional": notional,
        "risk_amount": notional * decision.stop_pct,
        "score": decision.net_score,
        "reason": decision.reason,
        "strategy": list(getattr(decision, "strategy", None) or ["panel"]),
        # مع التجميع بالعائلات، آراء الأفراد تُحفظ للتعلّم مش صوت العائلة.
        "opinions": {vote.advisor: round(vote.stance, 3)
                     for vote in (getattr(decision, "member_opinions", None) or decision.votes)},
    }
    state["positions"].append(position)
    return position


# حالات تنفيذ الخروج (19 ديسمبر 2026، المرحلة 3). لا تُخلط في رقم واحد:
#   confirmed — علامة تنفيذ مؤكدة: عندنا سعر حقيقي من اللقطة أو من مصدر سعر مباشر.
#   estimated — خروج مقدَّر: مفيش سعر لحظي، والتنفيذ على آخر علامة معروفة.
#   unpriced  — خروج بلا سعر: مفيش أي سعر، فالصفقة تُقفل بلا ادعاء حركة سوق
#               (الرسوم والانزلاق فقط) وتُستثنى من إحصاءات R.
EXIT_FILLS = ("confirmed", "estimated", "unpriced")


def close_position(state, position, price, today, exit_reason, manual=False, fill="confirmed"):
    """إغلاق مركز ورقي وحساب الربح والخسارة ومعامل R.

    manual=True تعني أن الإغلاق جاء من يد إنسان (زرار اللوحة). تُوسم الصفقة
    manual_exit وتدخل التعلّم في مسارها المنفصل؛ الوسم للأمام فقط.
    fill من EXIT_FILLS: جودة السعر اللي اتنفذ عليه الخروج. "unpriced" تستثني
    الصفقة من إحصاءات R لأننا لا نعرف حركة السعر.
    """
    market = position["market"]
    side = position.get("side", "long")
    fee_pct = config.FEES["fee_pct"]
    slip = config.FEES["slippage_pct"]

    if side == "short":
        exit_price = price * (1 + slip)
        fee = position["notional"] * fee_pct
        pnl = (position["entry"] - exit_price) * position["qty"] - fee
        state["markets"][market]["cash"] += pnl
    else:
        exit_price = price * (1 - slip)
        proceeds = position["qty"] * exit_price
        fee = proceeds * fee_pct
        state["markets"][market]["cash"] += proceeds - fee
        pnl = proceeds - fee - position["cost"]

    risk_amount = position["risk_amount"] or 1e-9
    r_multiple = pnl / risk_amount

    record = {
        "id": position["id"],
        "market": market,
        "side": side,
        "symbol": position["symbol"],
        "qty": position["qty"],
        "entry": position["entry"],
        "exit": exit_price,
        "pnl": pnl,
        "r": r_multiple,
        "opened": position["opened"],
        "closed": today,
        "exit_reason": exit_reason,
        "strategy": list(position.get("strategy") or ["panel"]),
        "opinions": position["opinions"],
        "score": position["score"],
        "exit_fill": fill if fill in EXIT_FILLS else "confirmed",
    }
    if record["exit_fill"] == "unpriced":
        record["r_excluded"] = True
    if manual:
        record["manual_exit"] = True
    state["closed"].append(record)
    state["positions"] = [p for p in state["positions"] if p["id"] != position["id"]]

    losses = state["counters"].setdefault("losses", {})
    if pnl < 0:
        entry = losses.setdefault(position["symbol"], {"count": 0, "last": today})
        entry["count"] += 1
        entry["last"] = today
    else:
        losses.pop(position["symbol"], None)
    return record


UNMEASURED_MAX_CYCLES = 2


def _snapshot_price(snapshot, symbol):
    """(السعر، جودة السعر) من اللقطة: confirmed / estimated / (None, None).

    اللقطة نفسها بتحط علامة سابقة مكان السعر الغايب (price_src = previous_mark)،
    ودي علامة قديمة مش تنفيذ حقيقي، فتُعامَل «مقدَّرة».
    """
    entry = ((snapshot or {}).get("symbols") or {}).get(symbol) or {}
    try:
        price = float(entry.get("price"))
    except (TypeError, ValueError):
        return None, None
    if price <= 0:
        return None, None
    quality = "estimated" if entry.get("price_src") == "previous_mark" else "confirmed"
    return price, quality


def manage_positions(state, snapshot, today, quote_fn=None, max_quotes=5):
    """إغلاق المراكز التي وصلت الوقف أو الهدف أو تجاوزت مدة الاحتفاظ.

    19 ديسمبر 2026 (المرحلة 3): قبل كده كان الوقف بيتنفذ على سعر الوقف بالظبط
    دايماً (45 صفقة كلها بين -1.02R و-1.11R، مفيش فجوة واحدة)، وكان الرمز الغايب
    عن اللقطة بيتخطاه `continue` فيفضل المركز مفتوح بلا وقف ولا مدة. دلوقتي:
      * الوقف يتنفذ على السعر اللي كسره فعلاً، مش على رقم الوقف؛
      * جودة السعر تتسجل مع الصفقة (confirmed / estimated / unpriced)؛
      * الرمز الغايب بيتحاول نجيب له سعر، ولو مفيش بيتسجل «وقف غير مُقاس»،
        والمركز ما يفضلش معلّق أكتر من دورة واحدة: الدورة التانية تقفله بلا سعر.
    """
    closed_today = []
    unmeasured = state.setdefault("unmeasured_stops", {})
    budget = {"quotes": 0}
    for position in list(state["positions"]):
        symbol = position["symbol"]
        price, quality = _snapshot_price(snapshot, symbol)
        if price is None and quote_fn is not None and budget["quotes"] < max_quotes:
            budget["quotes"] += 1
            price = quote_fn(symbol)
            quality = "confirmed" if price else None
        if price is None:
            previous = previous_mark(state, symbol)
            if previous:
                price, quality = previous, "estimated"
        age = _days_between(position["opened"], today)

        if price is None:
            # مفيش سعر خالص: نسجّل «وقف غير مُقاس» ونحاول تاني الدورة الجاية.
            seen = unmeasured.get(symbol) or {}
            cycles = int(seen.get("cycles") or 0) + 1
            unmeasured[symbol] = {"since": seen.get("since") or today, "cycles": cycles,
                                  "date": today, "market": position.get("market")}
            if cycles < UNMEASURED_MAX_CYCLES:
                continue
            # الدورة التانية بلا سعر: نقفل بلا ادعاء حركة سوق، ونستثنيها من R.
            closed_today.append(close_position(state, position, position["entry"], today,
                                               "خروج بلا سعر", fill="unpriced"))
            unmeasured.pop(symbol, None)
            continue
        unmeasured.pop(symbol, None)

        closed = None
        if position.get("side", "long") == "short":
            if price >= position["stop"]:
                closed = close_position(state, position, price, today, "وقف الخسارة", fill=quality)
            elif price <= position["target"]:
                closed = close_position(state, position, position["target"], today, "الهدف", fill=quality)
        elif price <= position["stop"]:
            closed = close_position(state, position, price, today, "وقف الخسارة", fill=quality)
        elif price >= position["target"]:
            closed = close_position(state, position, position["target"], today, "الهدف", fill=quality)

        if closed is None and age >= config.RISK["max_holding_days"]:
            closed = close_position(state, position, price, today, "انتهاء مدة الاحتفاظ", fill=quality)

        if closed is not None:
            closed_today.append(closed)
    return closed_today


# v0.8.8: حارس العلامات. علامة واحدة تتحرك أكثر من هذا السقف بين فحصين تُرفض،
# يُعاد جلبها مرة واحدة من المصدر البديل، وإن بقيت شاذة يُحتفظ بالعلامة السابقة
# ويُسجَّل الرفض. السبب: 7 ديسمبر ظهر الكتاب المصري 100,192.87 ثم 99,841.24 ثم
# عاد، لأن الدورة سعّرته من إغلاق يومي قديم والفحص من سعر الجلسة.
MARK_MOVE_LIMIT = {"egx": 0.10, "global": 0.10}
# معاملات المقياس التي تدل على خطأ وحدة أو إعادة تقسيم، لا على سعر جديد.
SCALE_FACTORS = (10.0, 100.0, 1000.0)
MARK_REJECT_LOG_MAX = 100


def market_of(symbol):
    for market, spec in config.MARKETS.items():
        if symbol in spec.get("symbols", []):
            return market
    return None


def previous_mark(state, symbol):
    """العلامة المحفوظة لهذا الرمز، أو None."""
    marks = state.get("marks") if isinstance(state.get("marks"), dict) else {}
    prices = marks.get("prices") if isinstance(marks.get("prices"), dict) else {}
    try:
        value = float(prices.get(symbol))
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def mark_problem(state, market, symbol, price):
    """سبب رفض العلامة، أو None إن كانت مقبولة. لا يغيّر شيئاً."""
    try:
        price = float(price)
    except (TypeError, ValueError):
        return "سعر غير صالح"
    if price <= 0:
        return "سعر غير صالح"
    limit = MARK_MOVE_LIMIT.get(market)
    prev = previous_mark(state, symbol)
    if not prev:
        return None
    ratio = price / prev
    # 7 Dec 2026 (Main, من ملاحظة المحاسب التنفيذي): سعر ينحرف بمعامل مقياس
    # (×10 أو ÷10 وما شابه، كأنه وحدة عملة أو إعادة تقسيم) يُرفض كخطأ مقياس،
    # لا كسعر جديد. يُحفظ آخر سعر سليم مع تاريخه، ويُسجَّل بكود scale.
    for factor in SCALE_FACTORS:
        if 0.9 * factor <= ratio <= 1.1 * factor or 0.9 / factor <= ratio <= 1.1 / factor:
            return "قفزة مقياس ×%.2f عن العلامة السابقة %.4f" % (ratio, prev)
    if not limit:
        return None
    move = ratio - 1.0
    if abs(move) > limit:
        return "قفزة %.1f%% عن العلامة السابقة %.4f" % (move * 100.0, prev)
    return None


def log_mark_reject(state, market, symbol, price, reason, source=None, action="kept_previous", now=None):
    """يسجل رفض علامة في الحالة وفي سجل التشغيل. السجل مقصوص عند 100 سطر."""
    try:
        shown = round(float(price), 6)
    except (TypeError, ValueError):
        shown = None
    text = str(reason or "")
    if text.startswith("قفزة مقياس"):
        code = "scale"
    elif text.startswith("قفزة"):
        code = "jump"
    elif text.startswith("سعر غير صالح"):
        code = "invalid"
    else:
        code = "other"
    entry = {
        "ts": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"),
        "code": code,
        "market": market,
        "symbol": symbol,
        "price": shown,
        "prev": previous_mark(state, symbol),
        "reason": reason,
        "source": source,
        "action": action,
    }
    log = state.get("mark_rejects")
    if not isinstance(log, list):
        log = state["mark_rejects"] = []
    log.append(entry)
    del log[:-MARK_REJECT_LOG_MAX]
    print("mark_reject %s %s %s: %s (%s)" % (market, symbol, shown, reason, action))
    return entry


def sanitize_marks(state, snapshot, now=None):
    """يرفض أسعار اللقطة الشاذة قبل أن تعيد تسعير أي كتاب.

    علامة مرفوضة تُستبدل بسعر المصدر البديل إن كان سليماً، وإلا بالعلامة السابقة،
    فلا يتحرك رصيد على سعر رفضناه. يُسجَّل كل رفض."""
    from . import data  # استيراد مؤجل: data لا يستورد broker

    rejected = []
    for symbol, entry in list((snapshot.get("symbols") or {}).items()):
        market = market_of(symbol)
        if market is None:
            continue
        price = entry.get("price")
        problem = mark_problem(state, market, symbol, price)
        if not problem:
            continue
        source = entry.get("price_src")
        alt = None
        if market == "egx" and source != "tradingview":
            try:
                quote = data.tradingview_quote(symbol)
            except data.DataError:
                quote = None
            if quote and quote.get("price") and not mark_problem(state, market, symbol, quote["price"]):
                alt = quote["price"]
        if alt is not None:
            entry["price"] = alt
            entry["price_src"] = "tradingview"
            log_mark_reject(state, market, symbol, price, problem, source=source, action="used_alternative", now=now)
            continue
        prev = previous_mark(state, symbol)
        log_mark_reject(state, market, symbol, price, problem, source=source, action="kept_previous", now=now)
        if prev:
            entry["price"] = prev
            entry["price_src"] = "previous_mark"
        else:
            snapshot["symbols"].pop(symbol, None)
            snapshot.setdefault("errors", []).append({
                "symbol": symbol,
                "error": "علامة مرفوضة بلا علامة سابقة: %s" % problem,
            })
        rejected.append(symbol)
    return rejected


def mark_markets(state, snapshot):
    sanitize_marks(state, snapshot)
    before = {market: state["markets"][market].get("equity") for market in config.MARKETS}
    for market in config.MARKETS:
        state["markets"][market]["equity"] = market_equity(state, market, snapshot)
    total = total_equity(state, snapshot)
    # 19 ديسمبر 2026: كان الحقل اسمه total ويجمع الجنيه بالدولار (109,790.41 وهو
    # رقم بلا معنى). الاسم الآن يصرخ بما هو: مجموع مختلط لا يُعرض.
    state["last_equity"] = {"mixed_total_do_not_display": total}
    # v0.8.7: الدورة تعيد تسعير الكتب ولا تلمس marks، فيتحرك رقم على الصفحة ويقف
    # وقته. كل إعادة تسعير تغيّر رصيداً تختم وقت العلامات، فيتحرك الاثنان معاً.
    if any(state["markets"][m].get("equity") != before.get(m) for m in config.MARKETS):
        _stamp_marks(state, snapshot)
    return total


def _stamp_marks(state, snapshot):
    """يحفظ أسعار التسعير ووقتها. لا قاعدة ولا حجم ولا وقف هنا، ختم وقت فقط."""
    marks = state.get("marks") if isinstance(state.get("marks"), dict) else {}
    marked = dict(marks.get("prices") or {})
    dates = dict(marks.get("dates") or {})
    for symbol, entry in (snapshot.get("symbols") or {}).items():
        try:
            price = float((entry or {}).get("price"))
        except (TypeError, ValueError, AttributeError):
            continue
        if price > 0:
            marked[symbol] = round(price, 6)
            # v0.8.9: تاريخ السعر يُحفظ معه، فإغلاق يوم سابق لا يبدو سعراً حالياً.
            # 7 Dec 2026: مصدر بلا تاريخ جلسة لا يمحو تاريخاً معروفاً - يُترك القديم.
            new_date = (entry or {}).get("price_date")
            if new_date:
                dates[symbol] = new_date
    if not marked:
        return
    state["marks"] = {"as_of": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                      "prices": marked, "dates": dates}


def _days_between(start, end):
    try:
        a = date.fromisoformat(start)
        b = date.fromisoformat(end)
    except ValueError:
        return 0
    return (b - a).days
