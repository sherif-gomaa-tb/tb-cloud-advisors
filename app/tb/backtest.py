"""اختبار تاريخي لقواعد المستشارين على أسعار العملات الرقمية الماضية.

مهم: هذا اختبار تاريخي منفصل. يُحفظ في ملف خاص (backtest.json) ولا يدخل في إحصاءات
الأداء الحي ولا في عدّاد المئة رأي ولا في الأوزان. يغطي القواعد الحتمية فقط (لا النموذج)،
ولا يستخدم أي بيانات من المستقبل: كل رأي يُحسب من الأيام السابقة له فقط ثم يقارَن بحركة اليوم التالي.
"""
import json
import math
from datetime import datetime, timezone

from . import advisors, config, data

LABEL = "اختبار تاريخي على بيانات ماضية، قواعد فقط، منفصل عن الأداء الحي ولا يُحسب ضمن المئة رأي"
MIN_MOVE = 0.0005


def _wilson_low(hits, n, z=1.96):
    if not n:
        return None
    p = hits / n
    den = 1 + z * z / n
    centre = p + z * z / (2 * n)
    margin = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n)
    return round((centre - margin) / den, 3)


def run(symbols=None, days=300, fetch=None):
    fetch = fetch or data.coinbase_daily
    symbols = symbols or [s for s in config.MARKETS["crypto"]["symbols"]]
    rows = {"crypto_majors": {"n": 0, "hits": 0}, "technical": {"n": 0, "hits": 0}}
    halves = {k: [[0, 0], [0, 0]] for k in rows}
    errors = {}
    for symbol in symbols:
        try:
            series = fetch(symbol, days)[:-1]  # آخر شمعة غير مكتملة
        except Exception as exc:  # noqa: BLE001
            errors[symbol] = str(exc)[:100]
            continue
        total = len(series)
        for i in range(55, total - 1):
            hist = [{"date": p["date"], "close": p["close"]} for p in series[: i + 1]]
            snap = {"symbols": {symbol: {"history": hist}}}
            nxt = series[i + 1]["close"] / series[i]["close"] - 1.0
            if abs(nxt) < MIN_MOVE:
                continue
            ops = []
            if symbol in ("BTCUSDT", "ETHUSDT"):
                ops += advisors.advisor_crypto_majors(snap, {})
            ops += [o for o in advisors.advisor_technical(snap, {}) if o.symbol == symbol]
            for op in ops:
                if op.advisor not in rows or op.symbol != symbol or not op.active:
                    continue
                hit = (nxt > 0) == (op.stance > 0)
                rows[op.advisor]["n"] += 1
                rows[op.advisor]["hits"] += 1 if hit else 0
                half = 0 if i < total / 2 else 1
                halves[op.advisor][half][0] += 1
                halves[op.advisor][half][1] += 1 if hit else 0
    out = {}
    for advisor, row in rows.items():
        n, hits = row["n"], row["hits"]
        out[advisor] = {"n": n, "hits": hits, "rate": round(hits / n, 3) if n else None,
                        "ci95_low": _wilson_low(hits, n),
                        "first_half_rate": round(halves[advisor][0][1] / halves[advisor][0][0], 3) if halves[advisor][0][0] else None,
                        "second_half_rate": round(halves[advisor][1][1] / halves[advisor][1][0], 3) if halves[advisor][1][0] else None}
    return {"label": LABEL, "kind": "historical_test", "counted_in_live_stats": False,
            "generated_at": datetime.now(timezone.utc).isoformat(), "symbols": len(symbols),
            "days_per_symbol": days, "errors": errors, "advisors": out}


def save(doc, path=None):
    path = path or (config.STATE_DIR / "backtest.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    return path
