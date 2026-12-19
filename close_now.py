"""إغلاق المراكز عند الطلب — البيع الفردي اللي ورا زرار اللوحة.

كل دوسة على زرار البيع بتكتب ملف مستقل في state/requests/<الرمز>.json، والسكربت ده
بيشتغل مرة مع كل push وبيـنفّذ **كل** ملفات الطلبات الموجودة. كل طلب بيقفل المركز بسعر
آخر علامة معروفة (نفس الرقم اللي اللوحة بتعرضه) عبر نفس دالة الإغلاق بتاعة الوسيط (نفس
الرسوم والانزلاق وتسجيل النتيجة)، وبيتسجل في state/close-done.json بسطر فيه المركز
والربح/الخسارة والسبب، وملفه بيتمسح بعد ما يخلص.

مفيش طلب بيضيع ومفيش طلب بيتنفّذ مرتين:
  * طلب اتقفل -> ok=true وملفه بيتمسح؛
  * طلب لمركز مش مفتوح أصلاً (دوسة تانية على نفس المركز) -> ok=false error=no_position
    وملفه بيتمسح، فمستحيل يقفل نفس المركز مرتين؛
  * طلب مقدرش يجيب سعر -> الملف بيفضل مكانه والسبب متسجل، فالجولة اللي بعدها بتحاول
    تاني والـkeepalive بينبّه عليه بعد 10 دقايق.

مفيش أي تغيير في منطق التداول: الدخول والوقف والهدف وحدود المخاطر زي ما هم.
"""
import datetime
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "app"))

from tb import broker  # noqa: E402
from tb import learning  # noqa: E402
from tb import state as tb_state  # noqa: E402

STATE_DIR = os.environ.get("TB_STATE_DIR") or os.path.join(HERE, "state")
REQ_DIR = os.path.join(STATE_DIR, "requests")
LEGACY = os.path.join(STATE_DIR, "close-request.json")
DONE = os.path.join(STATE_DIR, "close-done.json")
REASON = "إغلاق يدوي"


def _now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def request_paths():
    paths = sorted(glob.glob(os.path.join(REQ_DIR, "*.json")))
    if os.path.exists(LEGACY):
        paths.append(LEGACY)
    return paths


def record(rec):
    done = []
    if os.path.exists(DONE):
        try:
            done = json.load(open(DONE, encoding="utf-8"))
        except Exception:
            done = []
    done.append(rec)
    with open(DONE, "w", encoding="utf-8") as f:
        json.dump(done[-400:], f, ensure_ascii=False, indent=2)
    print(json.dumps(rec, ensure_ascii=False))


def close_one(sym, rid):
    """يعيد (السطر, هل نمسح الملف). لو مقدرناش ننفّذ بنسيب الملف لمحاولة تانية."""
    st = tb_state.load("live")
    if st is None:
        return {"id": rid, "symbol": sym, "at": _now(), "ok": False, "error": "no_state", "reason": REASON}, False
    today = datetime.date.today().isoformat()
    pos = next((p for p in st.get("positions") or [] if p.get("symbol") == sym), None)
    if pos is None:
        return {"id": rid, "symbol": sym, "at": _now(), "ok": False, "error": "no_position", "reason": REASON}, True
    marks = st.get("marks") or {}
    price = (marks.get("prices") or {}).get(sym) or pos["entry"]
    # جودة سعر التنفيذ: العلامة المعروضة وقت الدوس. لو من نفس اليوم فهي مؤكدة،
    # ولو أقدم فهي مقدَّرة (بننفذ على آخر سعر معروف، مش على سعر لحظي).
    fill = "confirmed" if str(marks.get("as_of") or "")[:10] == today else "estimated"
    try:
        closed = broker.close_position(st, pos, price, today, REASON, manual=True, fill=fill)
        # 19 ديسمبر 2026: الإغلاق البشري يدخل مسار التعلّم الكامل (إحصاء + بوابة أوزان
        # + دروس + مسار القياس البشري)، بنفس دالة الدورة. قبل كده كان بيحفظ الحالة وخلاص،
        # فالـ33 صفقة اللي قفلها إنسان ما وصلتش لا لإحصاء الدقة ولا للدروس.
        learning.after_close(st, [closed], today)
        tb_state.save(st, "live")
    except Exception as ex:  # نسيبه في مكانه مع السبب
        return {"id": rid, "symbol": sym, "at": _now(), "ok": False,
                "error": "close_failed: %s" % str(ex)[:120], "reason": REASON}, False
    return {"id": rid, "symbol": sym, "at": _now(), "ok": True, "market": closed["market"],
            "side": closed["side"], "qty": closed["qty"], "price": closed["exit"],
            "pnl": closed["pnl"], "r": closed["r"], "reason": REASON,
            "lane": learning.lane_of(closed)}, True


def main():
    paths = request_paths()
    if not paths:
        print("no close requests")
        return 0
    seen = set()
    left = 0
    for path in paths:
        try:
            req = json.load(open(path, encoding="utf-8"))
        except Exception:
            req = {}
        sym = str(req.get("symbol") or "")
        rid = req.get("id")
        if not sym:
            record({"id": rid, "symbol": None, "at": _now(), "ok": False, "error": "no_symbol", "reason": REASON})
            os.remove(path)
            continue
        if sym in seen:
            # دوسة تانية على نفس المركز في نفس الدفعة: الأولى قفلته
            record({"id": rid, "symbol": sym, "at": _now(), "ok": False, "error": "duplicate_in_batch", "reason": REASON})
            os.remove(path)
            continue
        seen.add(sym)
        rec, drop = close_one(sym, rid)
        record(rec)
        if drop:
            os.remove(path)
        else:
            left += 1
    if left:
        print("kept %d request(s) for a retry" % left)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
