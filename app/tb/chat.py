"""محادثة المستشار داخل البرنامج: أسئلة بالعربية عن المحاكاة والمفاهيم.

قواعد ثابتة لا تتغير:
- حد يومي للرسائل (15 افتراضياً) حمايةً لطبقة النموذج المجانية.
- الإجابة من حالة البرنامج وملاحظات المعرفة فقط، ومع النموذج تُرسل هذه الخلاصة لا غير.
- لا تنفيذ ولا توصية شراء أو بيع، مهما طلب المستخدم؛ الرد يذكّر بأنها محاكاة ورقية.
- بدون مفتاح ذكاء اصطناعي يعمل رد حتمي بسيط، والواجهة تقول ذلك صراحة.
"""

import json
import os
import re
import tempfile
from datetime import date

from . import config, knowledge, lessons, model, state as state_mod

DISCLAIMER = "تذكير: هذه محاكاة ورقية تعليمية على جهازك، وليست نصيحة استثمارية ولا توصية شراء أو بيع."
TRADE_WORDS = ("اشتر", "اشتري", "بيع", "نفذ", "افتح صفقة", "دخلني", "طلعني", "بيع كل")


def daily_cap():
    try:
        return max(1, min(50, int(os.environ.get("TB_CHAT_CAP", "15"))))
    except ValueError:
        return 15


def _usage_path():
    return config.STATE_DIR / "chat_usage.json"


def _load_usage(today):
    try:
        with _usage_path().open(encoding="utf-8") as handle:
            doc = json.load(handle)
        if doc.get("date") == today:
            return {"date": today, "count": int(doc.get("count", 0))}
    except (OSError, ValueError, TypeError):
        pass
    return {"date": today, "count": 0}


def _save_usage(usage):
    path = _usage_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False, dir=str(path.parent))
    try:
        json.dump(usage, handle, ensure_ascii=False)
        handle.flush()
        os.fsync(handle.fileno())
    finally:
        handle.close()
    os.replace(handle.name, path)


def remaining(state=None, today=None):
    today = today or date.today().isoformat()
    return max(0, daily_cap() - _load_usage(today)["count"])


def _state_brief(state):
    lines = []
    totals = []
    for market, spec in config.MARKETS.items():
        entry = state.get("markets", {}).get(market) or {}
        totals.append("%.0f %s (%s)" % (entry.get("equity", entry.get("cash", 0.0)),
                                        spec["currency"], spec["name_ar"]))
    lines.append("المحفظة الورقية: " + " + ".join(totals))
    positions = state.get("positions") or []
    if positions:
        names = ", ".join("%s (%s)" % (p["symbol"], "طويل" if p.get("side", "long") == "long" else "قصير")
                          for p in positions[:6])
        lines.append("مراكز ورقية مفتوحة: %d — %s" % (len(positions), names))
    else:
        lines.append("لا مراكز ورقية مفتوحة الآن.")
    days = state.get("days") or []
    if days:
        last = days[-1]
        buys = [d for d in last.get("decisions", []) if d.get("action") in ("BUY", "SELL")]
        lines.append("آخر دورة (%s): %d قرار شراء/بيع، %d صفقة منفذة، %d مركز مغلق." % (
            last.get("date"), len(buys), len(last.get("executed") or []), len(last.get("closed") or [])))
    summ = lessons.summary(state)
    lines.append("إجمالي الصفقات الورقية المغلقة منذ البداية: %d." % summ["closed_trades"])
    return "\n".join(lines)


def _pick_notes(question, limit=2, max_chars=1800):
    """اختيار حتمي بسيط لأقرب الملاحظات بالكلمات المشتركة."""
    words = {w for w in re.split(r"\s+", question) if len(w) >= 3}
    if not words:
        return ""
    scored = []
    for name in knowledge.library_status()["files"]:
        path = knowledge.KNOWLEDGE_DIR / name
        try:
            text = path.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        title = text.splitlines()[0] if text else name
        hits = sum(1 for w in words if w in text)
        if hits:
            scored.append((hits, title, text))
    scored.sort(key=lambda item: item[0], reverse=True)
    parts = []
    total = 0
    for _hits, title, text in scored[:limit]:
        if total + len(text) > max_chars:
            break
        parts.append(text)
        total += len(text)
    return "\n\n".join(parts)


def _wants_trade(question):
    return any(word in question for word in TRADE_WORDS)


def _deterministic_answer(question, state):
    if _wants_trade(question):
        return ("لا أستطيع تنفيذ صفقات ولا توصية شراء أو بيع: هذا البرنامج محاكاة ورقية تعليمية فقط، "
                "والقرارات الورقية يتخذها مجلس المستشارين في الدورة اليومية وفق قواعد معلنة. "
                "أستطيع أن أشرح لك كيف يقرر المجلس أو ما معنى أي مفهوم.")
    lowered = question.strip()
    strong = ("نتيجة", "أداء", "رصيد", "مراكز", "صفقات منفذة", "كم في المحفظة", "حالة المحفظة")
    portfolio_words = ("محفظة", "تقرير", "مفتوحة")
    if any(word in lowered for word in strong) or (
            "محفظة" in lowered and any(word in lowered for word in ("كم", "حالة", "وضع"))):
        return "حالة المحاكاة الآن:\n" + _state_brief(state)
    if "تقرير" in lowered and not any(word in lowered for word in portfolio_words[:1]):
        return "حالة المحاكاة الآن:\n" + _state_brief(state)
    notes = _pick_notes(question)
    if notes:
        return "من ملاحظات المعرفة داخل البرنامج:\n\n" + notes
    return ("أستطيع الإجابة عن: حالة المحفظة الورقية، ومعنى المفاهيم الموجودة في مكتبة المعرفة "
            "(التحليل الفني، إدارة المخاطر، الاحتمالات). جرّب سؤالاً مثل: ما هو وقف الخسارة؟ "
            "أو: كم نتيجة المحفظة الورقية الآن؟")


def answer(question, state=None, mode="live", client=None, today=None, save=True):
    """يرد على سؤال واحد. يرجع قاموساً: ok/answer/used_model/remaining/fallback_note."""
    today = today or date.today().isoformat()
    question = (question or "").strip()
    if not question:
        return {"ok": False, "error": "اكتب سؤالاً أولاً.", "remaining": remaining(state or {}, today)}
    if state is None:
        state = state_mod.load(mode) or {}
    left = remaining(today=today)
    if left <= 0:
        return {"ok": False,
                "error": "وصلت الحد اليومي للمحادثة (%d رسالة). يتجدد العد غداً؛ الهدف حماية الطبقة المجانية للنموذج." % daily_cap(),
                "remaining": 0}
    usage = _load_usage(today)
    usage["count"] += 1
    _save_usage(usage)

    used_model = False
    fallback_note = None
    text = None
    if client is not None and client.available:
        system = (
            "أنت مساعد تعليمي داخل برنامج محاكاة تداول ورقية (لا أموال حقيقية إطلاقاً). "
            "أجب بالعربية البسيطة في أربع جمل على الأكثر. "
            "ممنوع تقديم توصية شراء أو بيع أو وعد بربح، وممنوع الادعاء بتنفيذ أي شيء. "
            "استند إلى خلاصة حالة المحاكاة وملاحظات المعرفة المرفقة فقط. "
            'أرجع كائن JSON فقط بالشكل {"answer": "..."}'
        )
        context = "خلاصة حالة المحاكاة:\n%s" % _state_brief(state)
        notes = _pick_notes(question)
        if notes:
            context += "\n\nملاحظات معرفة ذات صلة:\n" + notes
        try:
            payload = client.complete_json(system, context + "\n\nسؤال المستخدم: " + question)
            candidate = str(payload.get("answer", "")).strip()
            if candidate:
                if _wants_trade(question):
                    candidate = ("لا أنفذ صفقات ولا أوصي بشراء أو بيع (محاكاة ورقية فقط). "
                                 "وللعلم: " + candidate)
                text = candidate
                used_model = True
        except model.RateLimitError:
            fallback_note = "النموذج طلب التمهل (حد الاستخدام المجاني)، فأجبت بالقواعد المحلية."
        except model.ModelError as exc:
            fallback_note = "تعذر الاتصال بالنموذج (%s)، فأجبت بالقواعد المحلية." % str(exc)[:60]
    if text is None:
        text = _deterministic_answer(question, state)

    return {
        "ok": True,
        "answer": text + "\n\n" + DISCLAIMER,
        "used_model": used_model,
        "fallback_note": fallback_note,
        "remaining": remaining(today=today),
        "cap": daily_cap(),
    }
