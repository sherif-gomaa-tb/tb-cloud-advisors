"""المدرب: خبير تداول بالنموذج يراجع المستشارين مرة واحدة كل دورة يومية.

القواعد:
- مكالمة واحدة لكل الدورة اليومية لكل المستشارين السبعة المقيَّمين (لا شيء في دورة منتصف اليوم).
- الحسابات (نسبة الإصابة، فاصل الثقة، الحالة) تُحسب هنا بالكود لا بالنموذج. النموذج يكتب الحكم والنصيحة فقط
  ويقترح تغييراً صغيراً في معامل الصوت، والكود هو من يقرر ويقصّ ضمن حدود ثابتة.
- أي فشل (لا مفتاح، فشل مكالمة، ردّ ليس JSON صالحاً، تغيير خارج المدى) يعني أن اليوم لا يتغير فيه شيء،
  ويُسجَّل ran=False مع السبب لتعرضه الصفحة.
- لا يمس وقف الخسارة ولا الأحجام ولا الحدود ولا أي قاعدة مخاطرة. المعامل بين 0.5 و1.5 وخطوته اليومية 0.05.
- المفتاح: TB_COACH_API_KEY إن وُجد (مع TB_COACH_BASE_URL وTB_COACH_MODEL)، وإلا نفس عميل المستشارين.
"""
import json
import math
import os

from . import model

VOTERS = ("egx", "global", "crypto_majors", "altcoins", "technical", "fundamental", "macro")
OFF_DUTY = ("egx", "global")          # خارج هدف العملات الرقمية: لا يتحرك معاملها
MIN_N = 30
STEP = 0.05
MULT_MIN, MULT_MAX = 0.5, 1.5
PROBATION_DAYS = 7
RECOVER_N = 20
NOTE_MAX = 220

SYSTEM_PROMPT = """أنت مدرب تداول خبير عتيق، قضيت أكثر من ثلاثين سنة في الأسواق: العملات الرقمية والأسهم (البورصة المصرية والأسواق العالمية) عبر دورات صعود وانهيار كاملة.
علّمتك الخسائر قبل الأرباح: رأس المال أولاً، ثم الانضباط، ثم الفرصة. لا تعد بربح ولا تتنبأ بالسوق، وتحكم على العملية والأدلة لا على الحظ.
تدرّب مجلساً من مستشارين على 30 يوماً من 1 إلى 30 ديسمبر 2026 والهدف إتقان التداول. مستشارو العملات الرقمية: crypto_majors وaltcoins وtechnical وfundamental وmacro. مستشارا الأسهم egx وglobal يعملان بالقواعد، وتدربهما بنفس الجدية.
أسلوبك: تعلّم السبب (لماذا) لا الأمر فقط، بجملة واضحة كما يحكيها أب مخضرم لمتدرب، وتذكر الخطأ الشائع في السوق الذي يشبه حالته.
معايير الحكم على كل مستشار، من الأرقام المعطاة لك فقط:
1) نسبة الإصابة وعدد الآراء وفاصل الثقة (أقل من 30 رأياً = مبكر جداً ولا حكم).
2) المعايرة: هل ثقته العالية تصيب أكثر من المنخفضة.
3) الثبات بين النصف الأول والثاني ومن أصل لآخر.
4) أداؤه على ساعة وأربع ساعات مقابل اليوم التالي: هل يطارد الضجيج.
5) انضباط الدور وعلاقته بالصفقات الخاسرة في سجل الأخطاء.
6) الثقة الزائدة وتقليد الآخرين.
7) احترام الحدود: يمتنع عند قلة البيانات ولا يدافع عن مخاطرة أكبر.
لكل مستشار اكتب نصيحة قصيرة (حتى 200 حرف) وحكماً: green أو amber أو red أو training.
اقترح تغييراً في معامل صوت مستشاري العملات بين -0.05 و+0.05 (0 إن كان العدد أقل من 30). لمستشاري الأسهم اكتب mult_change صفراً، ويمكنك إضافة rule_proposal: اقتراح نصي قصير لتعديل قاعدة، يُعرض على صاحب القرار ولا يُطبَّق تلقائياً.
أجب بـ JSON فقط بهذا الشكل:
{"advisors": {"<معرّف>": {"verdict": "green|amber|red|training", "note": "<نصيحة>", "mult_change": 0.0, "rule_proposal": ""}}, "summary": "<سطر واحد>"}
"""


def wilson(hits, n, z=1.96):
    if not n:
        return None, None
    p = hits / n
    den = 1 + z * z / n
    centre = p + z * z / (2 * n)
    margin = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n)
    return round((centre - margin) / den, 3), round((centre + margin) / den, 3)


def code_status(n, hits):
    """حالة بالكود: training أقل من 30 رأياً، وإلا green أو amber أو red."""
    if n < MIN_N:
        return "training"
    low, high = wilson(hits, n)
    rate = hits / n
    if low is not None and low > 0.5:
        return "green"
    if (high is not None and high < 0.5) or rate < 0.45:
        return "red"
    return "amber"


def facts(state):
    scores = state.get("daily_scores") or {}
    intra = state.get("intraday_scores") or {}
    stats = state.get("advisor_stats") or {}
    mist = (state.get("mistakes") or [])[-10:]
    hist = state.get("learning_history") or []
    out = {}
    for adv in VOTERS:
        row = scores.get(adv, {"n": 0, "hits": 0})
        n, hits = row.get("n", 0), row.get("hits", 0)
        low, high = wilson(hits, n)
        recent = []
        for h in hist[-5:]:
            r = (h.get("scores") or {}).get(adv)
            if r:
                recent.append({"date": h.get("date"), "n": r.get("n"), "hits": r.get("hits")})
        out[adv] = {
            "off_duty_stocks_only": adv in OFF_DUTY,
            "scored_opinions": n, "hits": hits,
            "hit_rate": round(hits / n, 3) if n else None,
            "ci95": [low, high], "code_status": code_status(n, hits),
            "last_days": recent,
            "intraday_1h_4h": intra.get(adv) or {},
            "trade_votes": stats.get(adv) or {},
            "on_losing_trades": sum(1 for m in mist if adv in (m.get("advisors_aligned_with_loss") or [])),
        }
    return out


def validate(payload):
    """ردّ صالح أو None مع السبب. أي مخالفة تلغي اليوم كله (لا تغيير)."""
    if not isinstance(payload, dict) or not isinstance(payload.get("advisors"), dict):
        return None, "الردّ ليس بالشكل المطلوب"
    clean = {}
    for adv, item in payload["advisors"].items():
        if adv not in VOTERS or not isinstance(item, dict):
            return None, "مستشار غير معروف في الردّ"
        verdict = item.get("verdict")
        note = item.get("note")
        change = item.get("mult_change", 0.0)
        if verdict not in ("green", "amber", "red", "training") or not isinstance(note, str):
            return None, "حكم أو نصيحة غير صالحة"
        if isinstance(change, bool) or not isinstance(change, (int, float)) or abs(change) > STEP + 1e-9:
            return None, "تغيير المعامل خارج المدى المسموح"
        prop = item.get("rule_proposal", "")
        prop = prop.strip()[:NOTE_MAX] if isinstance(prop, str) else ""
        clean[adv] = {"verdict": verdict, "note": note.strip()[:NOTE_MAX], "change": float(change), "proposal": prop}
    if not clean:
        return None, "ردّ فارغ"
    return clean, ""


def _client(client, env=None):
    env = env or os.environ
    key = env.get("TB_COACH_API_KEY")
    if key:
        cfg = model.ModelConfig(api_key=key,
                                base_url=(env.get("TB_COACH_BASE_URL") or env.get("TB_MODEL_BASE_URL") or "https://api.openai.com/v1").rstrip("/"),
                                model=env.get("TB_COACH_MODEL") or env.get("TB_MODEL_NAME") or None)
        return model.ModelClient(cfg)
    return client


def _apply(state, clean, today, facts_now):
    """الكود يقرر. التغيير يتبع الحالة المحسوبة: green لا ينقص، red لا يزيد، amber وtraining صفر. ثم الحدود والمراقبة."""
    c = state.setdefault("coach", {})
    mult = c.setdefault("mult", {})
    red_days = c.setdefault("red_days", {})
    prob = c.setdefault("probation", {})
    applied = {}
    for adv in VOTERS:
        status = facts_now[adv]["code_status"]
        cur = float(mult.get(adv, 1.0))
        if adv in OFF_DUTY:
            applied[adv] = 0.0
            continue
        if status == "red":
            red_days[adv] = red_days.get(adv, 0) + 1
        else:
            red_days[adv] = 0
        want = clean.get(adv, {}).get("change", 0.0)
        if status == "green":
            step = max(0.0, want) if want else STEP
            step = min(step, STEP)
        elif status == "red":
            step = min(0.0, want) if want else -STEP
            step = max(step, -STEP)
        else:
            step = 0.0
        new = max(MULT_MIN, min(MULT_MAX, cur + step))
        if red_days[adv] >= PROBATION_DAYS and adv not in prob:
            prob[adv] = {"since": today, "n_at_start": facts_now[adv]["scored_opinions"]}
        if adv in prob:
            new = MULT_MIN
            if status in ("green", "amber") and facts_now[adv]["scored_opinions"] - prob[adv]["n_at_start"] >= RECOVER_N \
                    and facts_now[adv]["hit_rate"] and facts_now[adv]["hit_rate"] > 0.5:
                prob.pop(adv)
                new = MULT_MIN + STEP
        mult[adv] = round(new, 3)
        applied[adv] = round(new - cur, 3)
    return applied


def run(state, today, client=None, env=None):
    """يرجع سجل اليوم ويحفظه في state['coach']. لا يرمي استثناء."""
    c = state.setdefault("coach", {})
    record = {"date": today, "ran": False, "reason": "", "advisors": {}, "summary": ""}
    try:
        cli = _client(client, env)
        if cli is None or not cli.available:
            record["reason"] = "لا مفتاح للمدرب في هذا التشغيل"
        else:
            f = facts(state)
            user_prompt = "أرقام اليوم (%s) لكل مستشار:\n%s\n\nأجب بـ JSON فقط." % (
                today, json.dumps(f, ensure_ascii=False))
            payload = cli.complete_json(SYSTEM_PROMPT, user_prompt)
            clean, why = validate(payload)
            if clean is None:
                record["reason"] = why
            else:
                applied = _apply(state, clean, today, f)
                notes = c.setdefault("notes", {})
                for adv, item in clean.items():
                    record["advisors"][adv] = {"verdict": item["verdict"], "code_status": f[adv]["code_status"],
                                               "note": item["note"], "applied_change": applied.get(adv, 0.0),
                                               "mult": c["mult"].get(adv, 1.0)}
                    if item["proposal"] and adv in OFF_DUTY:
                        record["advisors"][adv]["rule_proposal"] = item["proposal"]
                        c.setdefault("proposals", {})[adv] = {"date": today, "text": item["proposal"]}
                    if item["note"] and adv not in OFF_DUTY:
                        notes[adv] = item["note"]
                record["ran"] = True
                record["summary"] = str(payload.get("summary", ""))[:200]
    except Exception as exc:  # noqa: BLE001 - المدرب لا يوقف الدورة أبداً
        record["reason"] = "تعذر تشغيل المدرب: %s" % str(exc)[:120]
    c["last"] = record
    hist = c.setdefault("history", [])
    hist.append({"date": today, "ran": record["ran"], "reason": record["reason"]})
    del hist[:-60]
    return record


def multipliers(state):
    return dict((state.get("coach") or {}).get("mult") or {})


def note_for(state, advisor_id):
    return ((state.get("coach") or {}).get("notes") or {}).get(advisor_id, "")
