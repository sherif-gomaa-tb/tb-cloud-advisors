#!/usr/bin/env python3
"""واجهة تشغيل نظام رجل الأعمال والمستشارين العشرة.

أوامر:
  python3 run.py daily [--force]   دورة يوم واحد ببيانات حية
  python3 run.py demo [-d 25]      تشغيل تجريبي على بيانات عينة (حالة منفصلة)
  python3 run.py report [--mode]   طباعة آخر تقرير
  python3 run.py model-status      حالة طبقة النموذج بدون أي استدعاء
  python3 run.py check-data        فحص اتصال مصادر البيانات
  python3 run.py reset [--all]     تصفير حالة التشغيل الحي (أو الحالتين)
  python3 run.py selftest          تشغيل الاختبارات الآلية
"""

import argparse
import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


def _utf8_output():
    """يضمن طباعة العربية على ويندوز حتى لو خرج النص إلى ملف أو كان ترميز الطرفية قديماً."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


_utf8_output()

from tb import chat, knowledge, learning_view, watch, broker, config, data, engine, lessons, model, report, scoring, state as state_mod  # noqa: E402


def _totals_text(totals):
    names = {"EGP": "جنيه", "USD": "دولار"}
    return " + ".join("%.2f %s" % (value, names.get(code, code)) for code, value in sorted(totals.items()))


_LAST_SUMMARY = {}


def _extra_summary(state, today, decisions):
    """حقول العرض الجديدة: العملات الرقمية أولاً، وقسم ما تعلّمه المستشارون (مختصر)."""
    crypto = set(config.MARKETS.get("crypto", {}).get("symbols", []))
    crypto_rows = []
    for d in decisions:
        symbol = d.symbol if hasattr(d, "symbol") else d.get("symbol")
        if symbol not in crypto:
            continue
        action = d.action if hasattr(d, "action") else d.get("action")
        score = d.net_score if hasattr(d, "net_score") else d.get("score", 0.0)
        crypto_rows.append({"symbol": symbol, "action": action, "score": round(float(score), 2)})
    view = learning_view.build(state, today)
    return {
        "crypto": crypto_rows,
        "learning": {
            "history_days": view["history_days"],
            "has_7d": view["has_7d"],
            "sample": learning_view.sample_text(view),
            "weight_moves": view["weight_moves"],
            "rows": [{"name": r["name"], "n": r["n"], "hits": r["hits"], "rate": r["rate"],
                      "w7": r["w7"]} for r in view["rows"]],
            "note": view["note"],
        },
    }


def _shadow_summary(result):
    """حقول مسار الظل لـ`status/latest.json` (19 ديسمبر 2026، المرحلة 1 من الخيار (ج)).

    مختصرة عن قصد: الرقم اللي يهم في السطر هو كم قراراً كان سيتغير، والتوزيع
    والجدول للقراءة. لا تُنسخ رموز الرموز كلها إلى الملف.
    """
    record = (result or {}).get("shadow") or {}
    if not record.get("enabled"):
        return None
    if record.get("skipped"):
        return {"enabled": True, "skipped": record["skipped"]}
    if record.get("error"):
        return {"enabled": True, "error": record["error"],
                "failed": int(record.get("failed") or 0)}
    counts = record.get("counts") or {}
    return {
        "enabled": True,
        "calls": int(record.get("calls") or 0),
        "failed": int(record.get("failed") or 0),
        "scored": int(counts.get("scored") or 0),
        "would_change": int(counts.get("would_change") or 0),
        "changed_symbols": (counts.get("changed_symbols") or [])[:10],
        "distribution": record.get("distribution"),
        "thresholds": record.get("thresholds"),
    }


def _summary_from_existing(result):
    """يعيد بناء ملخص اليوم من السجل المحفوظ، عند تخطي دورة مكررة."""
    state = result.get("state") or {}
    days_key = {"midday": "midday_days", "intraday": "intraday_days"}.get(result.get("cycle"), "days")
    day = next((d for d in reversed(state.get(days_key, [])) if d.get("date") == result.get("date")), None)
    if not day:
        return None
    decisions = day.get("decisions") or []
    model_info = day.get("model") or {}
    report_path = _report_path(result)
    lesson_info = lessons.summary(state)
    extra = _extra_summary(state, result["date"], decisions)
    return dict(extra, **{
        "skipped": False,
        "from_existing": True,
        "mode": result.get("mode"),
        "date": result.get("date"),
        "actions": len([d for d in decisions if d.get("action") in ("BUY", "SELL")]),
        "executed": len(day.get("executed") or []),
        "closed": len(day.get("closed") or []),
        "equity": day.get("equity_by_currency") or {},
        "model_configured": bool(model_info.get("configured")),
        "model_calls": int(model_info.get("calls") or 0),
        "model_errors": 0,
        "model_quality": None,
        "model_rate_limited": False,
        "report": str(report_path),
        "closed_total": lesson_info["closed_trades"],
        "win_rate": lesson_info["win_rate"],
        "win_rate_system": lesson_info["win_rate_system"],
        "win_rate_human": lesson_info["win_rate_human"],
        "closed_system": lesson_info["closed_system"],
        "wins_system": lesson_info["wins_system"],
        "closed_human": lesson_info["closed_human"],
        "wins_human": lesson_info["wins_human"],
        "active_lessons": lesson_info["active_lessons"],
        "version": config.VERSION,
        "scored_opinions": sum(r["n"] for r in scoring.table(state)),
        "windows": day.get("windows") or {},
        "deferred": len(day.get("deferred") or []),
    })


def _print_summary(result):
    if result.get("skipped"):
        print("لم يتم تنفيذ دورة جديدة: %s" % result.get("reason"))
        _LAST_SUMMARY.clear()
        _LAST_SUMMARY.update({"skipped": True, "mode": result.get("mode"), "date": result.get("date")})
        rebuilt = _summary_from_existing(result)
        if rebuilt:
            print("نتيجة اليوم المحفوظة (من دورة سابقة لنفس اليوم):")
            print("إجمالي المحفظة الورقية: %s" % _totals_text(rebuilt["equity"]))
            _LAST_SUMMARY.clear()
            _LAST_SUMMARY.update(rebuilt)
        return
    decisions = result["decisions"]
    actions = [d for d in decisions if d.action in ("BUY", "SELL")]
    print("")
    print("التاريخ: %s | الوضع: %s | مصدر البيانات: %s"
          % (result["date"], result.get("mode"), result["snapshot"].get("source")))
    print("قرارات تنفيذ (شراء أو بيع): %d | صفقات منفذة: %d | مراكز مغلقة: %d"
          % (len(actions), len(result["executed"]), len(result["closed"])))
    for decision in decisions:
        label = {"BUY": "شراء", "SELL": "بيع", "HOLD": "انتظار"}.get(decision.action, decision.action)
        print("  - %-8s %-6s درجة %.2f | %s" % (decision.symbol, label, decision.net_score, decision.reason[:90]))
    for market, label in (result.get("windows") or {}).items():
        print("  سوق %s: %s" % (config.MARKETS.get(market, {}).get("name_ar", market), label))
    print("إجمالي المحفظة الورقية: %s" % _totals_text(result.get("equity_by_currency") or {}))
    status = result.get("model_status") or {}
    print("طبقة النموذج: %s" % ("مهيأة ومستخدمة" if status.get("configured") else "غير مهيأة (قواعد حتمية فقط)"))
    report_path = _report_path(result)
    print("التقرير: %s" % report_path)
    _LAST_SUMMARY.clear()
    _LAST_SUMMARY.update({
        "skipped": False,
        "mode": result.get("mode"),
        "date": result.get("date"),
        "actions": len(actions),
        "executed": len(result.get("executed") or []),
        "closed": len(result.get("closed") or []),
        "equity": result.get("equity_by_currency") or {},
        "model_configured": bool(status.get("configured")),
        "model_calls": int(status.get("calls") or 0),
        "model_errors": len(status.get("errors") or []),
        "model_quality": status.get("quality"),
        "model_rate_limited": any("429" in str(e) for e in (status.get("errors") or [])),
        "report": str(report_path),
        "closed_total": lessons.summary(result["state"])["closed_trades"],
        "win_rate": lessons.summary(result["state"])["win_rate"],
        "win_rate_system": lessons.summary(result["state"])["win_rate_system"],
        "win_rate_human": lessons.summary(result["state"])["win_rate_human"],
        "closed_system": lessons.summary(result["state"])["closed_system"],
        "wins_system": lessons.summary(result["state"])["wins_system"],
        "closed_human": lessons.summary(result["state"])["closed_human"],
        "wins_human": lessons.summary(result["state"])["wins_human"],
        "active_lessons": lessons.summary(result["state"])["active_lessons"],
        "version": config.VERSION,
        "scored_opinions": sum(r["n"] for r in scoring.table(result["state"])),
        "windows": result.get("windows") or {},
        "deferred": len(result.get("deferred") or []),
        "shadow": _shadow_summary(result),
    })
    _LAST_SUMMARY.update(_extra_summary(result["state"], result["date"], decisions))


def _client():
    return model.ModelClient(model.ModelConfig.from_env())


def _report_path(result):
    cycle = result.get("cycle")
    if cycle == "midday":
        stamp = "%s-midday" % result["date"]
    elif cycle == "intraday":
        stamp = "%s-%s" % (result["date"], (result.get("slot") or "intraday").replace(":", ""))
    else:
        stamp = result["date"]
    return config.REPORT_DIR / result.get("mode", "live") / ("%s.md" % stamp)


def _duplicate_cycle(mode, today, cycle, slot, force=False):
    """فحص الخانة قبل أي جلب بيانات أو نداء خبراء.

    13 ديسمبر 2026 (موافقة Main): المحرك كان بيتخطى التكرار بالفعل، لكن بعد جلب
    لقطة السوق وبعد كتابة status، فكان التكرار بيسيب كوميت checkpoint فاضي في
    تاريخ الريبو. الفحص هنا يخرج قبل الجلب وقبل أي كتابة. لا يغيّر أي قاعدة تداول."""
    if force:
        return None
    state = state_mod.load(mode)
    if not state:
        return None
    if not engine.slot_already_ran(state, today, cycle, slot):
        return None
    return {
        "skipped": True,
        "date": today,
        "state": state,
        "snapshot": {},
        "mode": mode,
        "cycle": cycle,
        "slot": slot,
        "reason": "تم تشغيل هذه الدورة بالفعل (%s). استخدم --force لإعادة التشغيل." % (slot or "اليوم"),
    }


def _print_duplicate(result):
    """يطبع سطر التخطي، ويضيف TB_SKIP ليقرأه cloud_run فلا يكتب status ولا checkpoint."""
    print("TB_SKIP " + json.dumps({"cycle": result.get("cycle"), "slot": result.get("slot"),
                                   "date": result.get("date")}, ensure_ascii=False))
    _print_summary(result)


def cmd_midday(args):
    """دورة منتصف اليوم: العملات الرقمية والبورصة المصرية (جلستها مفتوحة في هذا الوقت).

    اللقطة تشمل كل الرموز، لكن بوابة ساعات السوق تمنع أي قرار على سوق خارج نافذته،
    فالأسهم العالمية لا تُقرَّر في هذه الدورة."""
    today = args.date or date.today().isoformat()
    duplicate = _duplicate_cycle("live", today, "midday", None, args.force)
    if duplicate:
        _print_duplicate(duplicate)
        return 0
    client = _client()
    try:
        snapshot = data.fetch_snapshot()
        print("تم جلب بيانات السوق لدورة منتصف اليوم.")
    except data.DataError as exc:
        print("تعذر جلب البيانات الحية: %s" % exc)
        return 2
    with state_mod.lock("live"):
        result = engine.run_day(snapshot, today=args.date or date.today().isoformat(),
                                mode="live", force=args.force, client=client, cycle="midday")
    _print_summary(result)
    return 0


def cmd_intraday(args):
    """دورة نهار: العملات الرقمية والبورصة المصرية، خانة زمنية واحدة لكل تشغيل.

    نفس الإشارات ونفس قواعد المخاطر ونفس سقف التعرض؛ الفرق الوحيد هو موعد التشغيل.
    بوابة ساعات السوق تمنع أي قرار على سوق خارج نافذته، كما في دورة المنتصف."""
    today = args.date or date.today().isoformat()
    duplicate = _duplicate_cycle("live", today, "intraday", args.slot, args.force)
    if duplicate:
        _print_duplicate(duplicate)
        return 0
    client = _client()
    try:
        snapshot = data.fetch_snapshot()
        print("تم جلب بيانات السوق لدورة النهار %s." % args.slot)
    except data.DataError as exc:
        print("تعذر جلب البيانات الحية: %s" % exc)
        return 2
    with state_mod.lock("live"):
        result = engine.run_day(snapshot, today=args.date or date.today().isoformat(),
                                mode="live", force=args.force, client=client,
                                cycle="intraday", slot=args.slot)
    _print_summary(result)
    return 0


def cmd_chat(args):
    client = _client()
    with state_mod.lock("live"):
        result = chat.answer(args.question, mode="live", client=client)
    if not result.get("ok"):
        print(result.get("error"))
        if os.environ.get("TB_GUI") == "1":
            print("TB_CHAT " + json.dumps(result, ensure_ascii=False))
        return 2
    if result.get("fallback_note"):
        print(result["fallback_note"])
    print(result["answer"])
    print("الرسائل المتبقية اليوم: %d من %d" % (result["remaining"], result["cap"]))
    if os.environ.get("TB_GUI") == "1":
        print("TB_CHAT " + json.dumps(result, ensure_ascii=False))
    return 0


def cmd_daily(args):
    today = args.date or date.today().isoformat()
    # 20 ديسمبر 2026: خانة الإطلاق تُمرَّر للدورة الكاملة كمان، فالسجل يعرف إنها
    # أُطلقت 07:00 مثلاً، وما تتخطاش الدورة المسائية 17:07 بعدها.
    slot = (getattr(args, "slot", None) or "").strip() or None
    duplicate = _duplicate_cycle("live", today, "full", slot, args.force)
    if duplicate:
        _print_duplicate(duplicate)
        return 0
    client = _client()
    try:
        snapshot = data.fetch_snapshot()
        print("تم جلب بيانات حية.")
    except data.DataError as exc:
        print("تعذر جلب البيانات الحية: %s" % exc)
        print("لن أشغّل دورة حية ببيانات قديمة. استخدم demo لبيانات العينة.")
        return 2
    usd_egp = None
    try:
        usd_egp = data.fetch_usd_egp()
    except data.DataError:
        pass
    with state_mod.lock("live"):
        result = engine.run_day(snapshot, today=args.date or date.today().isoformat(),
                                mode="live", force=args.force, client=client, usd_egp=usd_egp,
                                slot=slot)
    _print_summary(result)
    return 0


def cmd_watch(args):
    result = watch.tick(force=args.force)
    print("مراقبة العملات الرقمية: %s" % result["status"])
    for coin in result["coins"]:
        if coin["price"] is not None:
            print("  %s: %s" % (coin["symbol"], coin["price"]))
    if result.get("note"):
        print(result["note"])
    if os.environ.get("TB_GUI") == "1":
        print("TB_WATCH " + json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] in ("ok", "partial", "skipped") else 2


def cmd_demo(args):
    state_mod.reset("demo")
    total = data.sample_length()
    if total < 30:
        print("بيانات العينة قصيرة جداً. شغّل أداة make_sample من مجلد tools")
        return 1
    start = max(25, total - args.days)
    today = date.today().isoformat()
    state = broker.new_state(today)
    result = None
    for index in range(start, total):
        snapshot = data.sample_snapshot(index)
        day = snapshot["symbols"].get("BTCUSDT", {}).get("history", [{}])[-1].get("date", today)
        result = engine.run_day(snapshot, today=day, state=state, mode="demo", save=False)
        print("%s | قرارات %d | منفذ %d | مغلق %d | %s"
              % (day,
                 len([d for d in result["decisions"] if d.action in ("BUY", "SELL")]),
                 len(result["executed"]), len(result["closed"]),
                 _totals_text(result.get("equity_by_currency") or {})))
    if result:
        state_mod.save(state, "demo")
        report.write_reports(result, "demo")
        _print_summary(result)
    return 0


def cmd_report(args):
    text = report.latest_report_text(args.mode)
    if not text:
        print("لا يوجد تقرير بعد في وضع %s." % args.mode)
        return 1
    print(text)
    return 0


def cmd_open_report(args):
    path = report.latest_report_path(args.mode, "html") or report.latest_report_path(args.mode, "md")
    if path is None:
        print("لا يوجد تقرير بعد في وضع %s. شغّل الدورة أولاً." % args.mode)
        return 1
    print("التقرير: %s" % path)
    opened = False
    try:
        import webbrowser
        opened = bool(webbrowser.open(path.resolve().as_uri()))
    except Exception:  # noqa: BLE001 - لا نريد إفشال الفتح بسبب المتصفح
        opened = False
    if opened:
        print("تم فتح التقرير في المتصفح.")
    else:
        print("لو لم يفتح المتصفح تلقائياً، افتح ملف التقرير من المسار أعلاه بالنقر عليه.")
    return 0


def cmd_ai_ping(args):
    """استدعاء واحد صغير جداً للتأكد من أن المفتاح والنموذج يعملان. يُشغَّل فقط بضغطة المستخدم."""
    client = _client()
    if not client.available:
        print("النموذج غير مهيأ: %s" % client.config.status_ar)
        return 3
    try:
        client.complete_json("Reply with a JSON object only.", 'Return {"ok": true}')
    except model.RateLimitError as exc:
        print("المزود طلب التمهل (429). سيعمل البرنامج بالقواعد وحدها عند الحاجة. %s" % exc)
        return 4
    except model.ModelError as exc:
        print("فشل الاتصال بالنموذج: %s" % exc)
        return 5
    print("الاتصال بالنموذج ناجح (استدعاء واحد).")
    return 0


def cmd_model_status(args):
    cfg = model.ModelConfig.from_env()
    print("حالة طبقة النموذج: %s" % cfg.status_ar)
    print("المستشارون المفعّلون بالنموذج: %s" % (", ".join(cfg.advisors) or "الافتراضي: " + ", ".join(config.MODEL["default_advisors"])))
    print("مدير القرار بالنموذج: %s" % ("مفعّل" if cfg.controller else "غير مفعّل"))
    print("لن يتم أي استدعاء في هذا الفحص.")
    return 0


def cmd_check(args):
    print("فحص مصادر البيانات:")
    for symbol, status, count, extra in data.check_sources():
        print("  %-8s %-10s عدد الأيام: %-4s %s" % (symbol, status, count, extra))
    return 0


def cmd_reset(args):
    if args.all:
        state_mod.reset_all()
        print("تم تصفير حالة التشغيل الحي والتجريبي.")
    else:
        state_mod.reset("live")
        print("تم تصفير حالة التشغيل الحي فقط. الحالة التجريبية كما هي.")
    return 0


def cmd_selftest(args):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT)
    code = subprocess.call([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"], cwd=str(ROOT), env=env)
    lib = knowledge.library_status()
    print("مكتبة المعرفة: %s، %d ملاحظة (%s)" % (
        "مفعّلة" if lib["enabled"] else "مغلقة", lib["count"], ", ".join(lib["files"][:4])))
    return code


def main(argv=None):
    parser = argparse.ArgumentParser(description="نظام رجل الأعمال والمستشارين العشرة (محاكاة ورقية)")
    sub = parser.add_subparsers(dest="command")

    daily = sub.add_parser("daily", help="دورة يوم واحد ببيانات حية")
    daily.add_argument("--date", help="تاريخ الدورة بصيغة YYYY-MM-DD")
    daily.add_argument("--slot", default=None,
                       help="الخانة الزمنية اللي أُطلقت بيها الدورة (اختياري)، مثل 17:07")
    daily.add_argument("--force", action="store_true", help="إعادة تشغيل نفس اليوم رغم أنه نُفذ")
    daily.set_defaults(func=cmd_daily)

    midday = sub.add_parser("midday", help="دورة منتصف اليوم: العملات الرقمية والبورصة المصرية")
    midday.add_argument("--date", help="تاريخ الدورة بصيغة YYYY-MM-DD")
    midday.add_argument("--force", action="store_true")
    midday.set_defaults(func=cmd_midday)

    intraday = sub.add_parser("intraday", help="دورة نهار: العملات الرقمية والبورصة المصرية")
    intraday.add_argument("--date", help="تاريخ الدورة بصيغة YYYY-MM-DD")
    intraday.add_argument("--slot", required=True, help="خانة الدورة الزمنية بالتوقيت العالمي، مثل 07:00")
    intraday.add_argument("--force", action="store_true")
    intraday.set_defaults(func=cmd_intraday)

    chat_cmd = sub.add_parser("chat", help="سؤال واحد لمستشار المحادثة")
    chat_cmd.add_argument("--question", required=True, help="نص السؤال بالعربية")
    chat_cmd.set_defaults(func=cmd_chat)

    watch_cmd = sub.add_parser("watch-tick", help="فحص أسعار العملات الرقمية (ورقي)")
    watch_cmd.add_argument("--force", action="store_true")
    watch_cmd.set_defaults(func=cmd_watch)

    demo = sub.add_parser("demo", help="تشغيل تجريبي على بيانات العينة")
    demo.add_argument("-d", "--days", type=int, default=10, help="عدد الأيام التجريبية")
    demo.set_defaults(func=cmd_demo)

    rep = sub.add_parser("report", help="طباعة آخر تقرير")
    rep.add_argument("--mode", choices=["live", "demo"], default="live")
    rep.set_defaults(func=cmd_report)

    op = sub.add_parser("open-report", help="فتح آخر تقرير في المتصفح")
    op.add_argument("--mode", choices=["live", "demo"], default="live")
    op.set_defaults(func=cmd_open_report)

    status = sub.add_parser("model-status", help="حالة طبقة النموذج")
    status.set_defaults(func=cmd_model_status)

    ping = sub.add_parser("ai-ping", help="استدعاء واحد لاختبار المفتاح")
    ping.set_defaults(func=cmd_ai_ping)

    check = sub.add_parser("check-data", help="فحص المصادر")
    check.set_defaults(func=cmd_check)

    reset = sub.add_parser("reset", help="تصفير الحالة")
    reset.add_argument("--all", action="store_true", help="تصفير الحالتين")
    reset.set_defaults(func=cmd_reset)

    selftest = sub.add_parser("selftest", help="تشغيل الاختبارات")
    selftest.set_defaults(func=cmd_selftest)

    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    code = args.func(args) or 0
    if os.environ.get("TB_GUI") == "1" and _LAST_SUMMARY:
        print("TB_SUMMARY " + json.dumps(_LAST_SUMMARY, ensure_ascii=False))
        # 8 ديسمبر 2026: سطر جودة مختصر بعد الملخص، لأن سجل الوركفل يحتفظ بآخر
        # 3000 حرف فقط، والملخص الطويل يُقصّ فيضيع منه تفصيل الجودة.
        quality = _LAST_SUMMARY.get("model_quality") or {}
        if quality:
            keys = ("slots", "ok", "failed", "failed_pct", "failed_provider", "failed_no_data",
                    "advisors_silent", "silent_reason", "failed_by_advisor", "failed_by_error",
                    "min_opinions", "median_opinions", "advisors_all_neutral", "reduced_panel")
            print("TB_QUALITY " + json.dumps({k: quality[k] for k in keys if k in quality}, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
