"""مدير المجلس المدعوم بالنموذج: يحوّل الآراء إلى قرارات، مع تحقق وحدود صارمة.

أي قرار لا يجتاز التحقق يُرفض ويُسجل سببه، ويُستكمل بالقرار الحتمي (panel.decide).
"""

from typing import Dict, List, Optional, Tuple

from . import advisors, config, model, panel

SYSTEM_PROMPT = """أنت مدير مجلس استشاري للتداول. أمامك آراء المستشارين وأرقام السوق.
اتخذ قراراً لكل رمز: شراء أو بيع (مركز قصير) أو انتظار.

قيود إلزامية:
- حجم الصفقة لا يزيد عن 10 بالمئة من رأس مال السوق.
- وقف الخسارة بين 1 و8 بالمئة.
- لا تخترع أرقاماً أو أخباراً.
- القرار يحتاج سبباً قصيراً بالعربية.

أعد JSON فقط:
{"decisions": [{"symbol": "BTCUSDT", "action": "BUY", "size_pct": 8, "stop_pct": 3, "reason": "..."}]}
"""


def _prompt(snapshot, state, opinions):
    lines = ["آراء المستشارين اليوم:"]
    for advisor_id, items in opinions.items():
        for opinion in items:
            if not opinion.active:
                continue
            lines.append("- %s | %s | رأي %.2f | ثقة %.2f | %s" % (
                config.ADVISOR_NAMES_AR.get(advisor_id, advisor_id),
                opinion.symbol, opinion.stance, opinion.confidence, opinion.reason))

    lines.append("")
    lines.append("أرقام السوق:")
    for market, spec in config.MARKETS.items():
        equity = state["markets"][market]["equity"]
        cash = state["markets"][market]["cash"]
        lines.append("- %s: رأس المال %.2f %s، النقد %.2f %s" % (
            spec["name_ar"], equity, spec["currency"], cash, spec["currency"]))
        for symbol in spec["symbols"]:
            entry = snapshot.get("symbols", {}).get(symbol)
            if not entry:
                lines.append("  - %s: لا بيانات" % symbol)
                continue
            values = [point["close"] for point in entry.get("history", [])]
            r20 = advisors.pct_change(values, 20) if len(values) > 21 else None
            lines.append("  - %s: سعر %.4f، عائد عشرين يوماً %s" % (
                symbol, values[-1], "%.2f%%" % (r20 * 100) if r20 is not None else "غير متاح"))
    lines.append("")
    lines.append("أعد القرارات الآن بصيغة JSON فقط.")
    return "\n".join(lines)


def model_decisions(client, snapshot, state, opinions, today) -> Tuple[Optional[List[panel.Decision]], dict]:
    """قرارات من النموذج، أو None إذا فشل كل شيء (فيعود المحرك للقواعد الحتمية)."""
    symbols_allowed = {symbol for spec in config.MARKETS.values() for symbol in spec["symbols"]}
    prompt = _prompt(snapshot, state, opinions)

    status = {"used": False, "rejected": [], "error": ""}
    try:
        payload = client.complete_json(SYSTEM_PROMPT, prompt)
    except model.ModelError as exc:
        status["error"] = str(exc)
        return None, status

    raw = payload.get("decisions") if isinstance(payload, dict) else None
    if not isinstance(raw, list) or not raw:
        status["error"] = "لا قرارات في استجابة النموذج"
        return None, status

    decisions: List[panel.Decision] = []
    for item in raw:
        try:
            clean = model.validate_decision(item, symbols_allowed)
        except model.ModelError as exc:
            status["rejected"].append({"item": str(item)[:160], "error": str(exc)})
            continue

        symbol = clean["symbol"]
        market = next(name for name, spec in config.MARKETS.items() if symbol in spec["symbols"])
        equity = state["markets"][market]["equity"]
        cash = state["markets"][market]["cash"]
        votes = [opinion for items in opinions.values() for opinion in items if opinion.symbol == symbol]

        if clean["action"] == "HOLD":
            decisions.append(panel.Decision(market, symbol, "HOLD", 0.0, 0.0, 0.0, 0.0,
                                            "قرار المدير: انتظار. %s" % clean["reason"], votes))
            continue

        exposure = sum(p.get("notional", 0.0) for p in state.get("positions", []) if p["market"] == market)
        room = equity * config.RISK["max_exposure_pct"] - exposure
        notional = min(equity * clean["size_pct"], cash, room)
        if notional < equity * 0.005:
            status["rejected"].append({"item": symbol, "error": "لا توجد مساحة كافية ضمن حدود التعرض"})
            continue

        discipline = advisors.discipline_verdict(state, symbol, today, market)
        if not discipline.allowed:
            decisions.append(panel.Decision(market, symbol, "HOLD", 0.0, 0.0, 0.0, 0.0,
                                            "منع الانضباط: " + " ".join(discipline.notes), votes,
                                            blocked_by=["discipline"]))
            continue

        decisions.append(panel.Decision(market, symbol, clean["action"], 0.0, 0.0, notional,
                                        clean["stop_pct"], "قرار المدير: %s" % clean["reason"], votes))

    if not decisions:
        status["error"] = "كل قرارات النموذج رُفضت"
        return None, status
    status["used"] = True
    return decisions, status
