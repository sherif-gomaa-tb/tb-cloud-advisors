"""إغلاق مركز واحد عند الطلب — البيع الفردي اللي ورا زرار اللوحة.

يقرا state/close-request.json ({"symbol": ..., "id": ...})، ويقفل المركز بسعر آخر علامة
معروفة (نفس الرقم اللي اللوحة بتعرضه) عبر نفس دالة الإغلاق بتاعة الوسيط (نفس الرسوم
والانزلاق وتسجيل النتيجة)، وبيسجل النتيجة في state/close-done.json. مفيش أي تغيير في
منطق التداول: الدخول والوقف والهدف وحدود المخاطر زي ما هم.
"""
import datetime
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "app"))

from tb import broker  # noqa: E402
from tb import state as tb_state  # noqa: E402

STATE_DIR = os.environ.get("TB_STATE_DIR") or os.path.join(HERE, "state")
REQ = os.path.join(STATE_DIR, "close-request.json")
DONE = os.path.join(STATE_DIR, "close-done.json")


def _now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def main():
    if not os.path.exists(REQ):
        print("no close-request.json")
        return 0
    req = json.load(open(REQ, encoding="utf-8"))
    sym = str(req.get("symbol") or "")
    st = tb_state.load("live")
    today = datetime.date.today().isoformat()
    rec = {"id": req.get("id"), "symbol": sym, "at": _now()}
    pos = next((p for p in st.get("positions") or [] if p.get("symbol") == sym), None)
    if pos is None:
        rec.update(ok=False, error="no_position")
    else:
        price = ((st.get("marks") or {}).get("prices") or {}).get(sym) or pos["entry"]
        closed = broker.close_position(st, pos, price, today, "إغلاق يدوي")
        tb_state.save(st, "live")
        rec.update(ok=True, market=closed["market"], side=closed["side"], qty=closed["qty"],
                   price=closed["exit"], pnl=closed["pnl"], r=closed["r"])
    done = []
    if os.path.exists(DONE):
        try:
            done = json.load(open(DONE, encoding="utf-8"))
        except Exception:
            done = []
    done.append(rec)
    with open(DONE, "w", encoding="utf-8") as f:
        json.dump(done[-200:], f, ensure_ascii=False, indent=2)
    os.remove(REQ)
    print(json.dumps(rec, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
