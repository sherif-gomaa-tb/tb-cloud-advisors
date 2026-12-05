"""تشغيل اختبار شبكة النطاق على بيانات ماضية وكتابة الدفتر المنفصل state/grid.json.

لا يغيّر أي قاعدة أو كتاب قائم. شبكة النطاق دفتر منفصل تماماً.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "app"))

from tb import config, grid  # noqa: E402


def main():
    result = grid.backtest()
    path = grid.write_ledger(result, os.environ.get("TB_STATE_DIR") or "state")
    t = result["total"]
    print("coins with qualified windows: %d | coin-windows: %d" % (t["coins"], t["windows"]))
    print("%-11s %5s %6s %9s %7s %7s %9s %6s %9s" % (
        "coin", "win", "trips", "gross", "fees", "slip", "net", "breaks", "worst"))
    for r in result["rows"]:
        print("%-11s %5d %6d %9.2f %7.2f %7.2f %9.2f %6d %9.2f" % (
            r["symbol"].replace("USDT", ""), r["windows"], r["trips"], r["gross"],
            r["fees"], r["slippage"], r["net"], r["breaks"], r["worst_break"]))
    print("TOTAL trips=%d gross=%.2f fees=%.2f slip=%.2f net=%.2f breaks=%d coins_pos=%d coins_neg=%d"
          % (t["trips"], t["gross"], t["fees"], t["slippage"], t["net"], t["breaks"],
             t["coins_positive"], t["coins_negative"]))
    print("alloc_per_coin=%.2f unit=%.2f errors=%d" % (t["alloc_per_coin"], t["unit"], len(result["errors"])))
    print("ledger: %s" % path)
    print("TB_GRID %s" % json.dumps({"total": t}, ensure_ascii=False))


if __name__ == "__main__":
    main()
