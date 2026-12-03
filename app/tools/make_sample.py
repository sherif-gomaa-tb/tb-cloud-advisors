#!/usr/bin/env python3
"""توليد بيانات عينة محلية (سلاسل أسعار يومية) للعمل بدون إنترنت.

البيانات صناعية وحتمية (بذرة ثابتة) وليست أسعاراً حقيقية.
"""

import json
import random
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "sample_prices.json"

SERIES = {
    "BTCUSDT": {"start": 62000.0, "vol": 0.030, "drift": 0.0016, "seed": 11},
    "ETHUSDT": {"start": 2450.0, "vol": 0.034, "drift": 0.0012, "seed": 12},
    "SOLUSDT": {"start": 128.0, "vol": 0.050, "drift": 0.0020, "seed": 13},
    "^SPX": {"start": 6120.0, "vol": 0.008, "drift": 0.0005, "seed": 21},
    "^NDX": {"start": 21400.0, "vol": 0.010, "drift": 0.0007, "seed": 22},
    "EGX30": {"start": 32400.0, "vol": 0.011, "drift": 0.0009, "seed": 31},
}

DAYS = 120
END = date(2026, 11, 30)


def build(spec, days=DAYS, end=END):
    rng = random.Random(spec["seed"])
    price = spec["start"]
    out = []
    for offset in range(days, 0, -1):
        day = end - timedelta(days=offset - 1)
        shock = rng.gauss(0, spec["vol"])
        price = max(1.0, price * (1 + spec["drift"] + shock))
        out.append({"date": day.isoformat(), "close": round(price, 4)})
    return out


def main():
    payload = {
        "generated": END.isoformat(),
        "note": "بيانات صناعية للتدريب فقط، وليست أسعاراً حقيقية.",
        "symbols": {symbol: build(spec) for symbol, spec in SERIES.items()},
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=1)
    print("تم إنشاء %s بعدد %d يوماً لكل رمز." % (OUT, DAYS))
    for symbol, series in payload["symbols"].items():
        print("  %-8s آخر سعر: %.2f" % (symbol, series[-1]["close"]))


if __name__ == "__main__":
    main()
