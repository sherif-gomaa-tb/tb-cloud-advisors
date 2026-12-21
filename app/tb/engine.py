"""المحرك: دورة يوم واحد من التحليل إلى القرار إلى التنفيذ الورقي إلى التقرير."""

import copy
import os
from datetime import date, datetime, time, timedelta, timezone

try:  # Python 3.9+
    from zoneinfo import ZoneInfo
except Exception:  # noqa: BLE001
    ZoneInfo = None

from . import advisors, broker, config, controller, data, families, guard, knowledge, learning, learning_view, lessons, candidates, market_facts, model_advisors, panel, positioning, report, scoring, shadow, strategies, universe, state as state_mod


def _days_between(start, end):
    try:
        a = date.fromisoformat(start)
        b = date.fromisoformat(end)
    except (ValueError, TypeError):
        return 0
    return abs((b - a).days)


def _local_now(now=None):
    """الوقت الحالي بتوقيت القاهرة (أو الوقت الممرر للاختبار)."""
    if now is not None:
        return now
    if ZoneInfo is not None:
        return datetime.now(ZoneInfo(config.MARKET_TZ))
    return datetime.now(timezone.utc).astimezone()


def market_window(market, now=None):
    """هل السوق داخل نافذة قرار الآن؟ يرجع (مسموح، وصف عربي للسبب)."""
    spec = config.SESSIONS.get(market)
    if not spec:
        return True, ""
    if spec.get("always"):
        return True, "السوق يعمل ٢٤ ساعة"
    now = _local_now(now)
    name = config.MARKETS.get(market, {}).get("name_ar", market)
    if now.weekday() not in spec["days"]:
        return False, "%s مغلقة اليوم (عطلة)؛ لا قرار حتى الجلسة القادمة." % name
    open_h, open_m = [int(part) for part in spec["open"].split(":")]
    close_h, close_m = [int(part) for part in spec["close"].split(":")]
    open_at, close_at = time(open_h, open_m), time(close_h, close_m)
    current = now.time()
    if open_at <= current <= close_at:
        return True, "الجلسة مفتوحة الآن"
    if current > close_at:
        grace = timedelta(hours=float(spec.get("grace_hours", 0) or 0))
        grace_end = (datetime.combine(now.date(), close_at) + grace).time()
        if current <= grace_end:
            return True, "أغلقت جلسة اليوم؛ القرار على إغلاق اليوم"
        return False, "%s أغلقت اليوم وانتهت نافذة القرار." % name
    return False, "%s لم تفتح بعد اليوم." % name


def mark_stale(snapshot, today):
    """يزيل الرموز التي لا توجد لها بيانات حديثة، ويسجل سبباً صريحاً."""
    stale = []
    for symbol, entry in list(snapshot.get("symbols", {}).items()):
        history = entry.get("history") or []
        last_date = history[-1].get("date") if history else None
        age = _days_between(last_date, today) if last_date else 999
        entry["age_days"] = age
        if age > config.DATA["max_age_days"]:
            stale.append(symbol)
            snapshot["symbols"].pop(symbol, None)
            snapshot.setdefault("errors", []).append({
                "symbol": symbol,
                "error": "آخر بيانات أقدم من %d أيام (%s)" % (config.DATA["max_age_days"], last_date or "بلا تاريخ"),
            })
    return stale


def _market_facts(snapshot, state, client=None):
    """أرقام خبراء المصري والعالمي: الأساسيات من ماسح TradingView المصري، والماكرو
    من ماسحه العام. أي فشل في الجلب يترك الرقم غائباً («غير متاح») ولا يخترع رقماً،
    ولا يوقف الدورة.

    لا جلب من الشبكة إلا حين يكون هناك نموذج فعلي سيسأل: الدورة بلا نموذج لا تحتاج
    الأرقام، والاختبارات لا تلمس الشبكة."""
    fundamentals, macro = {}, {}
    if getattr(client, "available", False):
        try:
            fundamentals = data.tradingview_fundamentals(market_facts.EGX_SYMBOLS)
        except Exception:
            fundamentals = {}
        try:
            macro = data.tradingview_macro()
        except Exception:
            macro = {}
    return market_facts.build(snapshot, state, fundamentals, macro)


def _model_quality(statuses, model_opinions, advisor_ids):
    """v0.9.0: جودة آراء الدورة — كم خانة رأي فشلت، ومن لم يشارك، وأقل عدد آراء على رمز.

    لا يغيّر أي قرار ولا يوقف دخولاً. يُسجَّل فقط، حتى لا تبدو دورة عملت بلجنة ناقصة
    مثل دورة كاملة: في دورة 12:30Z يوم 7 ديسمبر فشل 23 استدعاءً من 50، ولم يكن في
    السجل ما يقول ذلك بجانب الصفقات الخمس التي فُتحت."""
    rows = [row for row in (statuses or []) if row.get("advisor")]
    ok = [row for row in rows if row.get("ok")]
    failed = [row for row in rows if not row.get("ok")]
    provider = [row for row in failed if "HTTP" in str(row.get("error") or "") or "المزود" in str(row.get("error") or "")]
    no_data = [row for row in failed if "بيانات غير كافية" in str(row.get("error") or "")]
    silent = [advisor_id for advisor_id in (advisor_ids or [])
              if not any(row.get("ok") and row.get("advisor") == advisor_id for row in rows)]
    per_symbol = {}
    for items in (model_opinions or {}).values():
        for opinion in items:
            if getattr(opinion, "stance", 0.0):
                per_symbol[opinion.symbol] = per_symbol.get(opinion.symbol, 0) + 1
    samples = []
    for row in failed:
        text = str(row.get("error") or "").strip()
        if text and text not in samples:
            samples.append(text)
    counts = sorted(per_symbol.values())
    by_symbol = dict(sorted(per_symbol.items(), key=lambda kv: kv[1]))
    slots = len(rows)
    failed_pct = round(100.0 * len(failed) / slots, 1) if slots else 0.0
    # 8 ديسمبر 2026: تفصيل الفشل لكل خبير ونوع خطأ، فالتشخيص كان يقف عند عينة
    # من أربعة نصوص بلا معرفة أي خبير أو أي نوع خانة سقط.
    by_advisor = {}
    for row in failed:
        key = row.get("advisor") or "?"
        by_advisor[key] = by_advisor.get(key, 0) + 1
    by_error = {}
    for row in failed:
        text = str(row.get("error") or "").strip()[:60] or "بلا سبب مسجل"
        by_error[text] = by_error.get(text, 0) + 1
    silent_reason = {}
    for advisor_id in silent:
        texts = [str(row.get("error") or "").strip()[:80]
                 for row in failed if row.get("advisor") == advisor_id and str(row.get("error") or "").strip()]
        if texts:
            silent_reason[advisor_id] = max(set(texts), key=texts.count)
    return {
        "slots": slots,
        "ok": len(ok),
        "failed": len(failed),
        "failed_pct": failed_pct,
        "failed_provider": len(provider),
        "failed_no_data": len(no_data),
        "failed_by_advisor": by_advisor,
        "failed_by_error": sorted(by_error.items(), key=lambda kv: -kv[1])[:8],
        "silent_reason": silent_reason,
        "error_samples": samples[:5],
        "advisors": len(advisor_ids or []),
        "advisors_silent": silent,
        "symbols_voted": len(counts),
        "min_opinions": counts[0] if counts else 0,
        "median_opinions": counts[len(counts) // 2] if counts else 0,
        "opinions_by_symbol": by_symbol,
        "opinions_by_symbol_model": by_symbol,
        # خبير أجاب في كل رموزه بدرجة صفر: لا يضيف شيئاً، ويُقاس على 3 دورات.
        "advisors_all_neutral": [advisor_id for advisor_id in (advisor_ids or [])
                                 if (model_opinions or {}).get(advisor_id)
                                 and not any(abs(getattr(o, "stance", 0.0)) > 0.0
                                             for o in model_opinions[advisor_id])],
        "reduced_panel": bool(silent) or failed_pct >= 20.0,
    }


GATE_MIN_OPINIONS = 3
GATE_MAX_FAILED_PCT = 20.0
# بوابة اللجنة بقت بعتبة (موافقة صاحب الحساب عبر Main، 7 ديسمبر 2026، 23:30):
# خبير واحد أو اثنان غايبان ما يمنعوش الدخول؛ المنع الكلي من ثلاثة خبراء صامتين
# أو أكثر (أقل من 7 من 10 صالحين = فشل لجنة 30% أو أكثر).
GATE_MAX_SILENT_ADVISORS = 3
PANEL_SIZE = 10
PANEL_DEGRADED_STREAK = 3


MODEL_ADVISOR_IDS = frozenset(model_advisors.REMITS)


def _slot_source():
    """مصدر الخانة: جدولة GitHub أم إطلاق المراقب أم تشغيل محلي.

    7 ديسمبر 2026 (Main): يُسجَّل مع الخانة، فجدولة GitHub المتأخرة لا تلتبس
    بإطلاق المراقب عند مراجعة السجل."""
    event = os.environ.get("EVENT") or ""
    if event == "schedule":
        return "github_cron"
    if event == "workflow_dispatch":
        return "monitor"
    return "local"


def _active_votes(decision):
    """عدد الآراء الفاعلة في القرار: الكل، ومن الخبراء العشرة فقط.

    قرار المالك (7 ديسمبر 2026، 18:45): الشرط الثالث يعدّ آراء الخبراء العشرة
    وحدها. أي رأي جاي من قاعدة أو كود لا يُحتسب في هذا الشرط."""
    raw = getattr(decision, "votes", None)
    if not raw:
        return {"all": 0, "model": 0}
    if isinstance(raw, (int, float)):
        return {"all": int(raw), "model": 0}
    try:
        active = [vote for vote in raw if getattr(vote, "active", True)]
    except TypeError:
        return {"all": 0, "model": 0}
    model = [vote for vote in active if getattr(vote, "advisor", "") in MODEL_ADVISOR_IDS]
    return {"all": len(active), "model": len(model)}


def _entry_gate(quality, decisions, cycle, streak=0):
    """بوابة جودة اللجنة قبل فتح أي صفقة جديدة (عتبة معتمدة، 7 ديسمبر 2026، 23:30).

    على الدخول فقط، ولا شيء منها على الخروج أو وقف الخسارة:
    1) منع كلي لو ثلاثة خبراء أو أكثر بلا رأي صالح في الدورة (أقل من 7 من 10).
       خبير أو اثنان غايبان لا يمنعان الدخول — القرار وقتها لقاعدة الآراء لكل رمز.
    2) رمز بأقل من ثلاث آراء فاعلة (opinions_lt_3) — زي ما هي، لكل رمز على حدة.

    نسبة الخانات الفاشلة لسه تُقاس وتُسجَّل كل دورة (quality_flags) عشان التدهور
    يبان، لكنها ما بقتش تمنع لوحدها: العتبة المعتمدة هي عدد الخبراء الصامتين.

    تعريف "مستشار صامت": مستشار بلا رأي صالح في الدورة كلها — لا "صفر آراء على
    هذا الرمز". من حقه يمتنع حين لا تكفي بياناته."""
    q = quality or {}
    silent = list(q.get("advisors_silent") or [])
    silent_count = len(silent)
    failed_pct = float(q.get("failed_pct") or 0.0)
    panel_blocked = quality is not None and silent_count >= GATE_MAX_SILENT_ADVISORS
    quality_flags = []
    if quality is not None and failed_pct > GATE_MAX_FAILED_PCT:
        quality_flags.append("failed_slots_gt_20")
    codes = ["advisor_silent"] if panel_blocked else []
    blocked = []
    for decision in decisions or []:
        if getattr(decision, "action", None) not in ("BUY", "SELL"):
            continue
        counts = _active_votes(decision)
        votes = counts["model"]
        if codes:
            blocked.append({"symbol": decision.symbol, "code": codes[0], "codes": list(codes),
                            "votes": votes, "votes_all": counts["all"]})
        elif families.enabled():
            # 19 ديسمبر 2026 (المرحلة 4 (ج)): مع التجميع بالعائلات، الشرط عائلتين
            # مختلفتين في نفس الاتجاه، مش 3 آراء. تلات آراء من عائلة واحدة = صوت واحد.
            family_count = families.count(getattr(decision, "member_opinions", None) or decision.votes)
            if family_count < config.DECISION["min_families"]:
                blocked.append({"symbol": decision.symbol, "code": "families_lt_2",
                                "codes": ["families_lt_2"], "votes": votes, "votes_all": counts["all"],
                                "families": family_count})
        elif votes < GATE_MIN_OPINIONS:
            blocked.append({"symbol": decision.symbol, "code": "opinions_lt_3",
                            "codes": ["opinions_lt_3"], "votes": votes, "votes_all": counts["all"]})
    return {
        "applied": True,
        "quality_available": quality is not None,
        "codes": codes,
        "silent_advisors": silent,
        "silent_count": silent_count,
        "panel_size": PANEL_SIZE,
        "max_silent_advisors": GATE_MAX_SILENT_ADVISORS,
        "panel_blocked": panel_blocked,
        "degraded_streak": streak,
        "degraded_streak_threshold": PANEL_DEGRADED_STREAK,
        "failed_pct": failed_pct,
        "quality_flags": quality_flags,
        "min_opinions": GATE_MIN_OPINIONS,
        "family_aggregation": families.enabled(),
        "min_families": config.DECISION["min_families"],
        "counts": "model_advisors_only",
        "max_failed_pct": GATE_MAX_FAILED_PCT,
        "blocked": blocked,
        "blocked_count": len(blocked),
        "note": ("" if quality is not None else
                 "لا طبقة نموذج في هذه الدورة: شرط الخبراء الصامتين غير قابل للقياس، وقاعدة الآراء مطبّقة"),
    }


def _panel_silent_streak(state, current_silent, threshold):
    """عدد الدورات المتتالية (بما فيها الحالية) اللي فيها خبراء صامتون عند الحد أو فوقه.

    البوابة ما تصحّش تتعطّل بصمت: لو اللجنة منقوصة ثلاث دورات ورا بعض، التقرير يرفعها."""
    if current_silent < threshold:
        return 0
    streak = 1
    records = []
    for key in ("days", "midday_days", "intraday_days"):
        for rec in state.get(key) or []:
            if isinstance(rec, dict) and rec.get("at"):
                records.append(rec)
    records.sort(key=lambda rec: rec.get("at") or "", reverse=True)
    for rec in records:
        silent = ((rec.get("entry_gate") or {}).get("silent_advisors")) or []
        if len(silent) >= threshold:
            streak += 1
        else:
            break
    return streak


def _gate_reason(item, gate):
    """نص سبب المنع، بكود الشرط صريحاً في أول السطر."""
    code = item.get("code")
    if code == "advisor_silent":
        detail = "خبراء بلا رأي صالح %d من %d (الحد %d): %s" % (
            int(gate.get("silent_count") or 0), int(gate.get("panel_size") or 10),
            int(gate.get("max_silent_advisors") or 3),
            ", ".join(gate.get("silent_advisors") or []) or "—")
    elif code == "families_lt_2":
        detail = "عائلات مختلفة %d أقل من %d" % (
            int(item.get("families") or 0), int(item.get("min_families") or 2))
    elif code == "failed_slots_gt_20":
        detail = "%.1f%% من خانات الآراء فشلت والحد %.0f%%" % (
            float(gate.get("failed_pct") or 0.0), GATE_MAX_FAILED_PCT)
    else:
        detail = "آراء الخبراء %d أقل من %d (إجمالي الآراء الفاعلة %d)" % (
            item.get("votes") or 0, GATE_MIN_OPINIONS, item.get("votes_all") or 0)
    return "ممنوع فتح صفقة جديدة — بوابة جودة اللجنة [%s]: %s." % (code, detail)


def _quote_for_symbol(symbol):
    """محاولة سعر واحدة لرمز غايب عن اللقطة، قبل ما نتخطاه (المرحلة 3، 19 ديسمبر 2026).

    تفشل بهدوء وترجع None: الدورة ما تقفش عشان رمز واحد. الحد الأقصى للمحاولات
    في الدورة الواحدة في broker.manage_positions (max_quotes=5).
    """
    try:
        if symbol.endswith(".CA"):
            quote = data.tradingview_quote(symbol)
            return float(quote["price"]) if quote and quote.get("price") else None
        if symbol in config.MARKETS.get("crypto", {}).get("symbols", []):
            history, _errors = data.fetch_crypto([symbol], days=2)
            rows = history.get(symbol) or []
            return float(rows[-1]["close"]) if rows else None
        price = data.yahoo_last(symbol)
        return float(price) if price else None
    except Exception:  # noqa: BLE001 — فشل جلب السعر لا يوقف الدورة
        return None


def _model_status(client):
    if client is None:
        return {"configured": False, "advisors": [], "calls": 0, "errors": [], "controller": None,
                "note": "طبقة النموذج غير مستخدمة في هذا التشغيل"}
    return {"configured": client.available, "advisors": [], "calls": 0, "errors": [],
            "controller": None, "note": client.config.status_ar}


def _reapply_intraday(state, records, today):
    """يعيد تطبيق إغلاقات اليوم اللحظية بعد استعادة نسخة ما قبل اليوم في --force.

    النسخة المحفوظة قد تسبق إغلاقات حدثت بعد بدء الدورة، فيعاد المركز خطأً.
    يُعاد فقط ما لم يكن مسجلاً في سجل النسخة المستعادة (حسب معرف الصفقة)."""
    if not records:
        return
    already = {entry.get("id") for entry in (state.get("intraday_closed") or [])}
    pending = [trade for trade in records if trade.get("id") not in already]
    if not pending:
        return
    ids = {trade["id"] for trade in pending}
    state["positions"] = [p for p in state.get("positions", []) if p.get("id") not in ids]
    fee_pct = config.FEES["fee_pct"]
    log = state.setdefault("intraday_closed", [])
    for trade in pending:
        if trade.get("side", "long") == "short":
            state["markets"][trade["market"]]["cash"] += trade["pnl"]
        else:
            state["markets"][trade["market"]]["cash"] += trade["qty"] * trade["exit"] * (1 - fee_pct)
        state.setdefault("closed", []).append(trade)
        log.append({"id": trade["id"], "date": today, "ts": trade.get("ts", ""),
                    "symbol": trade["symbol"], "reason": trade["exit_reason"],
                    "pnl": round(trade["pnl"], 2), "r": round(trade["r"], 2)})
        losses = state["counters"].setdefault("losses", {})
        if trade["pnl"] < 0:
            entry = losses.setdefault(trade["symbol"], {"count": 0, "last": today})
            entry["count"] += 1
            entry["last"] = today
        else:
            losses.pop(trade["symbol"], None)
    del log[:-50]
    learning.after_close(state, pending, today)


def _update_stats_only(state, closed_trades):
    # إحصاءات دقة المستشارين تُحدَّث دائماً، أما الأوزان الحية فتمر عبر بوابة candidates
    learning.update_stats_only(state, closed_trades)


def _exit_fill_counts(trades):
    """عدّ إغلاقات اليوم بحسب جودة سعر التنفيذ: منفّذ / مقدَّر / بلا سعر."""
    counts = {fill: 0 for fill in broker.EXIT_FILLS}
    for trade in trades or []:
        fill = trade.get("exit_fill") or "confirmed"
        counts[fill] = counts.get(fill, 0) + 1
    return counts


def _decision_row(decision):
    row = {"symbol": decision.symbol, "market": decision.market, "action": decision.action,
           "score": round(decision.net_score, 3), "notional": round(decision.notional, 2),
           "reason": decision.reason}
    if decision.manual_lane_score is not None:
        row["manual_lane_score"] = decision.manual_lane_score
        row["manual_lane_changed"] = bool(decision.manual_lane_changed)
    return row


def _kept_decisions(decisions, hold_limit=10):
    acted = [d for d in decisions if d.action in ("BUY", "SELL")]
    holds = sorted([d for d in decisions if d.action not in ("BUY", "SELL")],
                   key=lambda d: -abs(d.net_score))[:hold_limit]
    return acted + holds


def _decision_counts(decisions):
    counts = {"total": len(decisions), "buy": 0, "sell": 0, "hold": 0, "by_market": {}}
    for decision in decisions:
        bucket = counts["by_market"].setdefault(decision.market, {"buy": 0, "sell": 0, "hold": 0})
        if decision.action == "BUY":
            counts["buy"] += 1
            bucket["buy"] += 1
        elif decision.action == "SELL":
            counts["sell"] += 1
            bucket["sell"] += 1
        else:
            counts["hold"] += 1
            bucket["hold"] += 1
    return counts


def apply_guard(state, decisions, today=""):
    """يمنع الدخول الجديد فقط: قفل إيقاف، سقف تعرض 85%، سقف اتجاه واحد، حجم 12% بحد أدنى 5%."""
    blocked = []
    pending = {}  # ما أُقرّ في هذه الدورة ولم يُكتب بعد، حتى لا يرى كل قرار نفس المساحة القديمة
    pending_side = {}  # نفس الشيء لكن لكل جهة، لسقف الاتجاه الواحد
    for decision in decisions:
        if decision.action not in ("BUY", "SELL"):
            continue
        book = decision.market
        reason = guard.block_reason(state, book, decision.symbol, pending)
        if reason:
            guard.log_block(state, today, book, decision.symbol, reason)
            decision.reason = "منع دخول %s في %s: %s." % (decision.symbol, book, reason)
            decision.action = "HOLD"
            decision.notional = 0.0
            blocked.append({"book": book, "symbol": decision.symbol, "reason": reason})
            continue
        allowed = guard.size_for(state, book, decision.action, pending)
        if allowed <= 0:
            guard.log_block(state, today, book, decision.symbol, "no_size")
            decision.reason = "منع دخول %s في %s: لا حجم متاح." % (decision.symbol, book)
            decision.action = "HOLD"
            decision.notional = 0.0
            blocked.append({"book": book, "symbol": decision.symbol, "reason": "no_size"})
            continue
        if decision.notional and decision.notional > allowed:
            decision.notional = allowed
        side_reason, side_info = guard.one_side_check(
            state, book, decision.action, decision.notional, pending_side)
        if side_reason:
            guard.log_block(state, today, book, decision.symbol, side_reason, side_info)
            decision.reason = (
                "منع دخول %s في %s: %s — الجهة %s ستصل %s%% مقابل %s%% للجهة الأخرى (السقف %s%%)."
                % (decision.symbol, book, side_reason, side_info["side"], side_info["side_pct"],
                   side_info["other_pct"], side_info["cap_pct"]))
            decision.action = "HOLD"
            decision.notional = 0.0
            blocked.append(dict({"book": book, "symbol": decision.symbol, "reason": side_reason},
                                **side_info))
            continue
        pending[book] = pending.get(book, 0.0) + float(decision.notional or 0.0)
        side = "short" if decision.action == "SELL" else "long"
        pending_side[(book, side)] = pending_side.get((book, side), 0.0) + float(decision.notional or 0.0)
    return blocked


DAILY_SLOT = "17:07"
MIDDAY_SLOT = "11:11"


def _slot_already_ran(state, today, cycle, slot):
    """هل اشتغلت خانة (اليوم، السلوت) دي قبل كده في أي من السجلات؟

    7 ديسمبر 2026 (موافقة صاحب الحساب عبر Main): كرون جيتهاب اتأخر 58 دقيقة
    فشغّل نفس سلوت 17:07 تاني — دورتنا كتبت الدورة اليومية في days، وهو كتب
    دورة نهار في intraday_days، فمفتاح التكرار اللي بيبص على سجل واحد ما لقطهاش.
    الخانة تُحسب مرة واحدة في اليوم مهما كان السجل اللي كتب فيها."""
    want = slot or {"full": DAILY_SLOT, "midday": MIDDAY_SLOT}.get(cycle, "")
    if not want:
        return False
    for key in ("days", "midday_days", "intraday_days"):
        for day in state.get(key) or []:
            if not isinstance(day, dict) or day.get("date") != today:
                continue
            if (day.get("slot") or "") == want:
                return True
            # 18 ديسمبر 2026 (موافقة Main 10:06 ص): الدورة اليومية تُطلق أحياناً
            # بخانة (إطلاق المراقب) وسجلها يبقى بلا خانة، فالسجل نفسه يحمل الخانة
            # التي أُطلق بها. نفس الخانة لا تشتغل مرتين في اليوم بسبب ده.
            # ولا يمسّ ده بقية الخانات: اليومية المُطلقة في 17:07 لا تلغي 19:00 ولا 20:30.
            if not day.get("slot") and (day.get("dispatch_slot") or "") == want:
                return True
            # سجلات قديمة بلا خانة: الكاملة هي 17:07 والمنتصف هو 11:11.
            # 20 ديسمبر 2026: السجل اللي خانة إطلاقه معروفة (dispatch_slot) ما
            # يغطّيش غير خانته هو. سطر كامل أُطلق 07:00 كان بيغطي 17:07، فالدورة
            # المسائية تتخطى وسطر الحقوق اليومي يبقى واقف على أسعار ما قبل الافتتاح.
            if (not day.get("slot") and not (day.get("dispatch_slot") or "")
                    and want in (DAILY_SLOT, MIDDAY_SLOT)):
                expected = "full" if want == DAILY_SLOT else "midday"
                if day.get("cycle") == expected:
                    return True
    return False


def slot_already_ran(state, today, cycle, slot):
    """واجهة عامة لنفس فحص الخطوة صفر، يستخدمها الواجهة قبل جلب البيانات.

    13 ديسمبر 2026 (موافقة Main): التكرار كان بيتخطى داخل المحرك بعد جلب اللقطة،
    فكان بيكلّف جلب بيانات وكوميت checkpoint فاضي. الفحص ده يسمح بالخروج قبلهم.
    لا يغيّر أي قاعدة تداول: نفس الدالة، نفس المعنى."""
    return _slot_already_ran(state, today, cycle, slot)


def run_day(snapshot, today=None, state=None, mode="live", force=False, client=None, save=True,
            cycle="full", usd_egp=None, now=None, slot=None):
    """دورة واحدة. cycle='full' دورة السابعة مساءً الكاملة، و'midday' دورة منتصف اليوم للعملات الرقمية فقط.

    الدورتان تتعايشان: لكل منهما سجل أيام مستقل، ونسخة ما قبل اليوم (لإعادة التشغيل)
    تخص الدورة الكاملة وحدها حتى لا تمسح دورة المنتصف مرجع الأمان."""
    today = today or date.today().isoformat()
    if state is None:
        state = state_mod.load(mode) or broker.new_state(today)
    days_key = {"full": "days", "midday": "midday_days"}.get(cycle, "intraday_days")

    # 0) منع التنفيذ المكرر. الخانة الزمنية تُحسب مرة واحدة في اليوم مهما كان
    #    السجل اللي كتب فيها (اليومي أو منتصف اليوم أو دورة النهار).
    if not force:
        duplicate = _slot_already_ran(state, today, cycle, slot)
        if duplicate:
            return {
                "skipped": True,
                "date": today,
                "state": state,
                "snapshot": snapshot,
                "mode": mode,
                "cycle": cycle,
                "slot": slot,
                "reason": "تم تشغيل هذه الدورة بالفعل (%s). استخدم --force لإعادة التشغيل." % (
                    slot or "اليوم"),
            }

    # 0.2) إعادة التشغيل الصريحة للدورة الكاملة: العودة إلى حالة ما قبل اليوم
    if force and cycle == "full":
        pre = (state.get("pre_day") or {}).get(today)
        if pre is not None:
            intraday = [trade for trade in state.get("closed", [])
                        if trade.get("intraday") and trade.get("closed") == today]
            saved_pre = state.get("pre_day") or {}
            state.clear()
            state.update(copy.deepcopy(pre))
            state["pre_day"] = saved_pre
            state["days"] = [day for day in state.get("days", []) if day.get("date") != today]
            _reapply_intraday(state, intraday, today)

    # 0.3) نسخة من الحالة قبل أي تعديل، حتى يكون --force آمناً (الدورة الكاملة فقط)
    if cycle == "full":
        pre_day = state.setdefault("pre_day", {})
        # 20 ديسمبر 2026: مرجع «ما قبل اليوم» يُحفظ مرة واحدة، في أول دورة كاملة
        # لليوم. لو اشتغلت الكاملة تاني (إطلاق مبكر ثم المسائية) النسخة الأولى
        # تفضل هي المرجع، و`--force` يرجّع لبداية اليوم مش لمنتصفه.
        if today not in pre_day:
            pre_day[today] = copy.deepcopy({key: value for key, value in state.items() if key != "pre_day"})
        # 19 ديسمبر 2026 (قرار Main): نسخة «ما قبل اليوم» تُحفظ لليوم الحالي فقط.
        # القارئ الوحيد هو إعادة تشغيل الدورة الكاملة بـ`--force`، وبيقرأ
        # `pre_day[today]` بالحرف (سطر 549 فوق) — فالأيام الأقدم مالها قارئ،
        # وكانت بتاخد 15 ميجا من ملف الحالة. snapshot.py بيعمل نفس الشي في اللقطة.
        # تثبيت المفتاح على `today` بدل «الأحدث بالترتيب»: الترتيب النصي كان بيفشل
        # لو فيه تاريخ أحدث من اليوم في الملف.
        state["pre_day"] = {today: pre_day[today]} if today in pre_day else {}

    if usd_egp:
        board = state.setdefault("scoreboard", {})
        board["usd_egp"] = round(float(usd_egp), 4)
        board["usd_egp_date"] = today

    # 0.5) صلاحية البيانات
    mark_stale(snapshot, today)

    # 0.6) بيانات التمركز والمشاعر (عامة، بلا مفاتيح، تفشل بهدوء ولا توقف الدورة)
    positioning_freshness = None
    if snapshot.get("source") == "live" and os.environ.get("TB_POSITIONING", "on").strip().lower() not in ("off", "0", "false"):
        snapshot["positioning"] = positioning.get()
        # 10 ديسمبر 2026: حارس الصلاحية. أي قيمة تمركز أقدم من 24 ساعة لا تدخل التقييم،
        # والتجاهل يُسجَّل صراحةً في سجل التشغيل وفي state["positioning_ignored"]
        # وفي سجل الدورة. التمركز القديم الصامت هو العطل، لا انقطاع المصدر.
        positioning_freshness = positioning.freshness(snapshot["positioning"])
        if positioning_freshness["ignored"]:
            positioning.log_ignored(state, snapshot["positioning"], positioning_freshness)

    # 1) إدارة المراكز المفتوحة أولاً (وقف، هدف، مدة)
    # محاولة جلب سعر للرمز الغايب في التشغيل الحي فقط: في وضع العينة/الاختبار
    # مفيش شبكة، والسعر الحقيقي لرمز غايب كان هيقفل مركزاً وهمياً بسعر السوق.
    quote_fn = _quote_for_symbol if snapshot.get("source") == "live" else None
    closed_today = broker.manage_positions(state, snapshot, today, quote_fn=quote_fn)

    # 2) التعلم من نتائج الصفقات المغلقة (نفس المسار اللي بيستخدمه الإغلاق اليدوي)
    learning.after_close(state, closed_today, today)
    # 2.1) مسارا القياس (نظامي / بشري) يتعبّوا من السجل الموجود مرة واحدة، فالـ33
    # صفقة القديمة تدخل مسار الإغلاق البشري بلا وسم بأثر رجعي ولا كتابة على السجل.
    learning.ensure_lanes(state, today)

    # 3) آراء المستشارين: قواعد حتمية، ثم النموذج لمن هو مفعّل
    if knowledge.enabled():
        state.setdefault("knowledge", {"enabled_since": today})
    opinions = advisors.collect_opinions(snapshot, state)
    for advisor_id, items in strategies.strategy_opinions(snapshot, state).items():
        opinions[advisor_id] = items
    model_status = _model_status(client)
    if client is not None and client.available:
        advisor_ids = client.config.advisors or config.MODEL["default_advisors"]
        advisor_ids = [advisor_id for advisor_id in advisor_ids if advisor_id in model_advisors.REMITS]
        # 7 ديسمبر 2026: ثلاثة خبراء للمصري والعالمي تُضاف فوق خبراء الرقمية، فلا
        # يتغيّر مسار الرقمية ولا قائمة خبرائها.
        for market_advisor in config.MODEL.get("market_advisors") or []:
            if market_advisor in model_advisors.REMITS and market_advisor not in advisor_ids:
                advisor_ids.append(market_advisor)
        # 7 ديسمبر 2026: الآراء على كون أسبوعي من 20 رمزاً بأعلى سيولة (زائد أي رمز
        # فيه مركز مفتوح)، لا على الكون الكامل. اختيار الرموز لا يغيّر أي قاعدة.
        universe_pick = universe.pick(state, today=today)
        model_advisors.set_universe(universe_pick.get("symbols"))
        model_status["universe"] = {key: universe_pick.get(key) for key in (
            "week", "picked_at", "symbols", "top_symbols", "liquidity",
            "excluded_recent", "source", "kept_for_open_positions")}
        facts = _market_facts(snapshot, state, client)
        model_status["market_facts"] = facts.get("coverage")
        model_opinions, statuses = model_advisors.model_opinions(client, snapshot, state, advisor_ids, facts)
        for advisor_id, items in model_opinions.items():
            opinions[advisor_id] = items
        model_status["advisors"] = statuses
        model_status["quality"] = _model_quality(statuses, model_opinions, advisor_ids)
        if isinstance(state.get("caution"), dict):
            state["caution"]["date"] = today   # تاريخ الدورة نفسها، فلا يطبَّق حذر قديم
    else:
        model_advisors.set_universe(None)      # بلا نموذج: لا كون محدود يبقى من دورة سابقة

    # 3.5) تقييم يومي لكل مستشار (قياس فقط، لا يغيّر القرار)
    scoring.update(state, snapshot, today)
    scoring.record(state, opinions, snapshot, today)
    try:
        _now = datetime.now(timezone.utc)
        scoring.record_intraday(state, opinions, snapshot, _now.isoformat())
    except Exception:  # noqa: BLE001 - قياس إضافي لا يوقف الدورة
        pass

    # 3.6) المدرب (الدورة اليومية فقط): مكالمة واحدة، وأي فشل يعني لا تغيير
    if cycle == "full":
        try:
            from . import coach
            coach.run(state, today, client)
        except Exception:  # noqa: BLE001
            pass

    # 4) القرار: مدير النموذج إن فعّل، وإلا القواعد الحتمية
    decisions = None
    if client is not None and client.available and client.config.controller:
        decisions, controller_status = controller.model_decisions(client, snapshot, state, opinions, today)
        model_status["controller"] = controller_status
    if decisions is None:
        decisions = panel.decide(snapshot, state, opinions, today)
        if model_status["controller"] is None:
            model_status["controller"] = {"used": False, "rejected": [],
                                          "error": "المدير بالنموذج غير مفعّل؛ استُخدمت القواعد الحتمية"}
    if client is not None:
        model_status["calls"] = client.calls
        model_status["errors"] = client.failures

    # 4.5) ساعات السوق الحقيقية: لا قرار تنفيذي على سوق خارج نافذته
    now_local = _local_now(now)
    cycle_markets = config.CYCLE_MARKETS.get(cycle, tuple(config.MARKETS))
    # 19 ديسمبر 2026: الكتاب العالمي يشارك في دورات النهار لما الفلاج يفتح، ونافذة
    # جلسته (SESSIONS["global"]) هي اللي تقرر قرار أو تأجيل. مقفول افتراضياً.
    if getattr(config, "GLOBAL_US_SESSION", False) and cycle in ("intraday", "midday") \
            and "global" not in cycle_markets:
        cycle_markets = tuple(cycle_markets) + ("global",)
    windows = {}
    market_open = {}
    for name in config.MARKETS:
        if name not in cycle_markets:
            market_open[name] = False
            windows[name] = "خارج دورة %s" % config.CYCLE_LABELS.get(cycle, "المساء")
            continue
        allowed, label = market_window(name, now_local)
        market_open[name] = allowed
        windows[name] = label
    deferred = []
    for decision in decisions:
        if decision.action not in ("BUY", "SELL") or market_open.get(decision.market, True):
            continue
        deferred.append({"symbol": decision.symbol, "action": decision.action,
                         "score": round(decision.net_score, 3)})
        decision.reason = "مؤجل خارج ساعات السوق (%s): الإشارة كانت %s بدرجة %.2f." % (
            windows.get(decision.market, ""), decision.action, decision.net_score)
        decision.action = "HOLD"
        decision.notional = 0.0

    # 4.6) حارس الكتب (مواصفة المدير التنفيذي، 6 ديسمبر 2026): قفل الإيقاف،
    # منع الدخول عند سقف التعرض 85%، وحجم 12% بحد أدنى 5%. المراكز المفتوحة لا تُمس.
    guard.latch(state, today)
    guard_blocked = apply_guard(state, decisions, today)

    # 4.7) بوابة جودة اللجنة (عتبة معتمدة، 7 ديسمبر 2026، 23:30): منع كلي للدخول
    # لو ثلاثة خبراء أو أكثر بلا رأي صالح (أقل من 7 من 10)، أو رمز بأقل من ثلاث آراء
    # فاعلة. خبير أو اثنان غايبان ما بيمنعوش الدخول. الخروج والوقف تمّا في الخطوة 1.
    gate_quality = model_status.get("quality")
    gate_silent = len((gate_quality or {}).get("advisors_silent") or [])
    entry_gate = _entry_gate(
        gate_quality, decisions, cycle,
        streak=_panel_silent_streak(state, gate_silent, GATE_MAX_SILENT_ADVISORS))
    gate_items = {item["symbol"]: item for item in entry_gate["blocked"]}
    for decision in decisions:
        item = gate_items.get(decision.symbol)
        if item is None:
            continue
        decision.reason = _gate_reason(item, entry_gate)
        decision.action = "HOLD"
        decision.notional = 0.0

    # 5) التنفيذ الورقي (مركز واحد لكل رمز)
    held = {position["symbol"] for position in state["positions"]}
    executed = []
    blocked_by_lesson = []
    # 19 ديسمبر 2026 (المرحلة 3): سقف الصفقات اليومية يتنفذ جوه الدورة نفسها.
    # قبل كده كان discipline_verdict بيعدّ المراكز المفتوحة وقت اتخاذ القرار،
    # وكل القرارات بتتاخد قبل التنفيذ — فاتفتح 21 صفقة يوم 5 ديسمبر والسقف 15.
    max_new_today = int(config.DISCIPLINE["max_new_positions_per_day"])
    opened_today = len([p for p in state["positions"] if p.get("opened") == today])
    for decision in decisions:
        if decision.action not in ("BUY", "SELL") or decision.symbol in held:
            continue
        entry = snapshot["symbols"].get(decision.symbol)
        if not entry:
            continue
        side = "short" if decision.action == "SELL" else "long"
        if lessons.is_blocked(state, decision.symbol, side, today):
            blocked_by_lesson.append(decision.symbol)
            continue
        # 10 ديسمبر 2026 (موافقة صريحة من شريف عبر Main على الخيار 3): سقف 5 صفقات
        # جديدة في اليوم يكون trend هو الصوت القائد فيها، لكتاب الكريبتو وحده.
        # يمنع الدخول فقط؛ لا يمس وقفاً ولا هدفاً ولا حجماً ولا أي كتاب آخر.
        cap_blocked, cap_used, cap = guard.trend_cap_check(
            state, now_local.date().isoformat(), decision)
        if cap_blocked:
            guard.log_block(state, today, decision.market, decision.symbol, "trend_daily_cap",
                            {"used": cap_used, "cap": cap})
            guard_blocked.append({"book": decision.market, "symbol": decision.symbol,
                                  "reason": "trend_daily_cap", "used": cap_used, "cap": cap})
            decision.reason = ("منع دخول %s: سقف %d صفقات في اليوم يقودها trend وصل "
                               "(%d اليوم) في كتاب الكريبتو." % (decision.symbol, cap, cap_used))
            decision.action = "HOLD"
            decision.notional = 0.0
            continue
        if opened_today >= max_new_today:
            guard.log_block(state, today, decision.market, decision.symbol, "daily_cap",
                            {"used": opened_today, "cap": max_new_today})
            guard_blocked.append({"book": decision.market, "symbol": decision.symbol,
                                  "reason": "daily_cap", "used": opened_today, "cap": max_new_today})
            decision.reason = ("منع دخول %s: سقف %d صفقة جديدة في اليوم وصل (%d اليوم)."
                               % (decision.symbol, max_new_today, opened_today))
            decision.action = "HOLD"
            decision.notional = 0.0
            continue
        position = broker.open_position(state, decision, entry["price"], today, decision.votes)
        if position:
            executed.append(position)
            held.add(decision.symbol)
            opened_today += 1

    # 5.9) قياس أثر مسار الإغلاق البشري على قرارات الدورة (قياس فقط، لا يغيّر قراراً)
    manual_lane_effect = {
        "scored": len([d for d in decisions if d.manual_lane_score is not None]),
        "changed": [d.symbol for d in decisions if d.manual_lane_changed],
    }

    # 5.95) مسار الظل (19 ديسمبر 2026، المرحلة 1 من الخيار (ج)): تجميع العائلات
    # يُحسب جانباً على نفس الآراء، والقرار الحقيقي فوقه ما اتغيّرش ولا هيتغيّر.
    # أي استثناء هنا يُسجَّل ويمشي: الظل ما يوقفش دورة تداول أبداً.
    shadow_record = {"enabled": False}
    if shadow.enabled():
        try:
            shadow_record = shadow.evaluate(opinions, decisions, state, snapshot, today, cycle)
        except Exception as error:  # noqa: BLE001
            shadow_record = {"enabled": True, "calls": 0, "failed": 1, "symbols": [],
                             "error": "%s: %s" % (type(error).__name__, error)}
        # صف لكل دورة لا للدورة الكاملة وحدها: اليوم فيه 10 دورات، وكل واحدة
        # قرار مستقل. القصر على الكاملة كان هيخلي التجميع 7 صفوف في الأسبوع بدل 70.
        shadow.remember(state, shadow.daily_row(shadow_record, today, cycle))

    # 6) تقييم المحفظة
    broker.mark_markets(state, snapshot)
    by_currency = currency_totals(state, snapshot)

    # 7) تسجيل اليوم
    # 7 Dec 2026 (Main): مصدر الخانة يُسجَّل معها، فلا يلتبس إطلاق المراقب
    # بجدولة GitHub المتأخرة عند مراجعة السجل.
    slot_source = _slot_source()
    day_record = {
        "date": today,
        "mode": mode,
        "cycle": cycle,
        # 20 ديسمبر 2026: الدورة الكاملة تفضل بلا خانة في سجلها زي ما كانت،
        # وخانة إطلاقها (17:07 مثلاً) تتحفظ في dispatch_slot تحت. كده سطر اليوم
        # ما يلتبسش بسطر نهار، وفحص التكرار يعرف الخانة اللي أُطلق بيها فعلاً.
        "slot": slot if cycle != "full" else None,
        # 18 ديسمبر 2026: الخانة التي أُطلق بها التشغيل تُحفظ كمان، لأن الدورة
        # اليومية تُطلق بخانة (إطلاق المراقب) وسجلها يبقى بلا خانة، فبلا الحقل ده
        # ما ينفعش فحص التكرار يعرف إن الخانة دي اشتغلت أصلاً.
        "dispatch_slot": slot,
        "slot_source": slot_source,
        # 7 Dec 2026: وقت الدورة يُحفظ معها، فالصفحة تعرض وقت آخر دورة فعلي
        # بدل نص ثابت (كان مكتوباً بالحرف "6 ديسمبر 2026، 7:49 م").
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": snapshot.get("source", "unknown"),
        "equity_by_currency": {code: round(value, 2) for code, value in by_currency.items()},
        "closed": closed_today,
        "executed": [{"symbol": p["symbol"], "side": p.get("side", "long"), "qty": round(p["qty"], 6),
                      "entry": round(p["entry"], 4), "stop": round(p["stop"], 4)} for p in executed],
        # v0.8.2: مع 100 عملة يُحفظ في الحالة كل قرار شراء/بيع، وأعلى 10 قرارات انتظار درجةً فقط،
        # مع عدّادات كاملة. الجدول الكامل يبقى في تقرير الدورة نفسه، فالحالة لا تتضخم كل 15 دقيقة.
        "decisions": [_decision_row(d) for d in _kept_decisions(decisions)],
        # 8 Dec 2026 (Main, approved): كل قرار يُسجَّل بسبب مختصر، لا أعلى 10 فقط،
        # حتى يكون توزيع أسباب الرفض كاملاً على كل الرموز. تسجيل فقط، لا يغيّر أي قرار.
        "decision_log": [_decision_row(d) for d in decisions],
        "decision_counts": _decision_counts(decisions),
        "missing": [item["symbol"] for item in snapshot.get("errors", [])],
        "blocked_by_lesson": blocked_by_lesson,
        "windows": windows,
        "deferred": deferred,
        "halted_books": guard.halted(state),
        "block_log": (state.get("block_log") or [])[-50:],
        "guard_blocked": guard_blocked,
        "cycle_markets": list(cycle_markets),
        "model": {"configured": model_status["configured"], "calls": model_status["calls"],
                  "controller_used": bool((model_status.get("controller") or {}).get("used"))},
        "data_quality": model_status.get("quality"),
        "positioning": positioning_freshness,
        "market_facts": model_status.get("market_facts"),
        "advisor_universe": model_status.get("universe"),
        "entry_gate": entry_gate,
        "manual_lane_effect": manual_lane_effect,
        "shadow": shadow_record,
        "unmeasured_stops": dict(state.get("unmeasured_stops") or {}),
        "exit_fills": _exit_fill_counts(closed_today),
    }
    if cycle == "full":
        # 20 ديسمبر 2026: سطر اليوم الكامل يُستبدل لو اشتغلت الكاملة مرتين في
        # اليوم نفسه (إطلاق مبكر ثم المسائية)، فلا يتكرر سطر واحد في سجل الأيام.
        state[days_key] = [day for day in (state.get(days_key) or [])
                           if not (isinstance(day, dict) and day.get("date") == today)]
    state.setdefault(days_key, []).append(day_record)
    # 19 ديسمبر 2026 (قرار Main): قصّ سجلات الدورات الطويلة انتقل إلى
    # state.trim() اللي بينادى من state.save()، فأي كاتب (watch أو run_day)
    # بيسيب الحالة مقصوصة. ما يتكررش هنا.
    if cycle == "full":
        learning_view.snapshot(state, today)
        # 20 ديسمبر 2026: نقطة اليوم تُكتب مرة واحدة في اليوم وتُستبدل عند إعادة
        # التشغيل، بدل ما تتضاف تاني. كانت الإضافة العمياء بتسيب سطر 18 ديسمبر
        # على قيمة ما قبل الافتتاح، وأي إعادة تشغيل كانت هتكرر السطر نفسه.
        row = {"date": today, "by_currency": day_record["equity_by_currency"]}
        history = state.setdefault("equity_history", [])
        for index, existing in enumerate(history):
            if isinstance(existing, dict) and existing.get("date") == today:
                history[index] = row
                break
        else:
            history.append(row)

    result = {
        "skipped": False,
        "date": today,
        "mode": mode,
        "cycle": cycle,
        "slot": slot,
        "snapshot": snapshot,
        "state": state,
        "opinions": opinions,
        "decisions": decisions,
        "executed": executed,
        "closed": closed_today,
        "equity_by_currency": by_currency,
        # 19 ديسمبر 2026: كان اسمه equity_total ويجمع الجنيه بالدولار. الاسم الآن
        # يقول إنه مجموع مختلط لا يُعرض؛ أي عرض يستخدم equity_by_currency.
        "mixed_total_do_not_display": by_currency.get("EGP", 0.0) + by_currency.get("USD", 0.0),
        "model_status": model_status,
        "entry_gate": entry_gate,
        "windows": windows,
        "deferred": deferred,
        "manual_lane_effect": manual_lane_effect,
        "shadow": shadow_record,
        "unmeasured_stops": dict(state.get("unmeasured_stops") or {}),
        "exit_fills": _exit_fill_counts(closed_today),
    }

    if save:
        state_mod.save(state, mode)
        report.write_reports(result, mode, cycle=cycle)

    return result


def currency_totals(state, snapshot):
    """إجمالي المحفظة لكل عملة على حدة. لا نخلط الجنيه بالدولار."""
    totals = {}
    for market, spec in config.MARKETS.items():
        code = spec["currency"]
        totals[code] = totals.get(code, 0.0) + broker.market_equity(state, market, snapshot)
    return totals


def equity_summary(state, snapshot):
    rows = []
    for market, spec in config.MARKETS.items():
        cash = state["markets"][market]["cash"]
        value = broker.market_equity(state, market, snapshot) - cash
        rows.append({
            "market": market,
            "name": spec["name_ar"],
            "currency": spec["currency"],
            "cash": round(cash, 2),
            "positions": round(value, 2),
            "equity": round(cash + value, 2),
        })
    return rows
