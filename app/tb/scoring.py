"""تقييم يومي لكل مستشار: رأي اليوم مقابل حركة السعر حتى الدورة التالية.

هذا قياس فقط. لا يغيّر الأوزان ولا القرارات ولا ضوابط المخاطر. الأوزان تتغير فقط
من الصفقات المغلقة (learning.py). الأرقام هنا على بيانات قصيرة ولا تثبت مهارة ولا ربحاً.
"""

from . import config

VOTERS = ("egx", "global", "crypto_majors", "altcoins", "technical", "fundamental", "macro")


def _price(snapshot, symbol):
    entry = (snapshot.get("symbols") or {}).get(symbol)
    if not entry:
        return None
    return entry.get("price") or (entry.get("history") or [{}])[-1].get("close")


def update(state, snapshot, today):
    """يقيّم آراء الدورات السابقة بحركة السعر حتى الآن، ثم يفرّغ المعلّقة."""
    scores = state.setdefault("daily_scores", {})
    for item in state.get("score_pending", []):
        if item["date"] >= today:
            continue
        price = _price(snapshot, item["symbol"])
        if not price or not item.get("price"):
            continue
        move = price / item["price"] - 1.0
        if abs(move) < 0.0005:
            continue
        row = scores.setdefault(item["advisor"], {"n": 0, "hits": 0})
        row["n"] += 1
        if (move > 0) == (item["stance"] > 0):
            row["hits"] += 1
    state["score_pending"] = []


def record(state, opinions, snapshot, today):
    pending = []
    for advisor, items in opinions.items():
        for opinion in items:
            if opinion.symbol == "MARKET" or not opinion.active:
                continue
            price = _price(snapshot, opinion.symbol)
            if not price:
                continue
            pending.append({"date": today, "advisor": advisor, "symbol": opinion.symbol,
                            "stance": opinion.stance, "price": price})
    state["score_pending"] = pending


def table(state):
    rows = []
    for advisor, name in config.ADVISORS:
        if advisor not in VOTERS:
            rows.append({"advisor": advisor, "name": name, "n": 0, "hits": 0, "rate": None, "voter": False})
            continue
        row = state.get("daily_scores", {}).get(advisor, {"n": 0, "hits": 0})
        n, hits = row.get("n", 0), row.get("hits", 0)
        rows.append({"advisor": advisor, "name": name, "n": n, "hits": hits,
                     "rate": round(hits / n, 3) if n else None, "voter": True})
    from . import strategies as _s
    for advisor, row in (state.get("daily_scores") or {}).items():
        if advisor not in _s.STRATEGY_NAMES_AR:
            continue
        n, hits = row.get("n", 0), row.get("hits", 0)
        rows.append({"advisor": advisor, "name": _s.STRATEGY_NAMES_AR[advisor] + " (استراتيجية)",
                     "n": n, "hits": hits, "rate": round(hits / n, 3) if n else None, "voter": True})
    return rows
