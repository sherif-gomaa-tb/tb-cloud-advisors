#!/usr/bin/env python3
"""سند: عدّادات الصفقات المغلقة إلى status/sand-stats.json (8 ديسمبر 2026، موافقة شريف عبر Main).

يكتب وقتين منفصلين عمداً:
  as_of      وقت آخر تحديث أسعار في الحالة (من marks.as_of) — وقت الأرقام نفسها.
  checked_at وقت هذا الفحص نفسه (UTC) — يتغير كل تشغيل حتى لو الأرقام لم تتغير.

لا يخمّن شيئاً: كل رقم عدّ على قائمة closed في الحالة. أي نقص في الحالة يُفشل التشغيل
بصوت عالٍ (exit غير صفري) حتى يظهر في سجل الوركفل، ولا يبقى الملف صامتاً قديماً.
"""
import datetime
import json
import os
import sys

STATE = os.environ.get("TB_STATE_DIR") or "state"
PATH = "status/sand-stats.json"
MANUAL_EXIT = "إغلاق يدوي"  # نفس سبب الإغلاق الذي يكتبه close_now.py


def compute():
    path = os.path.join(STATE, "live.json")
    if not os.path.exists(path):
        raise SystemExit("state file missing: %s" % path)
    with open(path, encoding="utf-8") as fh:
        state = json.load(fh)
    closed = state.get("closed") or []
    as_of = (state.get("marks") or {}).get("as_of")
    if not as_of:
        raise SystemExit("state has no marks.as_of")
    today = as_of[:10]
    today_closed = [t for t in closed if t.get("closed") == today]
    # 19 ديسمبر 2026: العدّاد المجموع (wins_total) هو أصل «49% فوز» المضلل، فالعدّادات
    # تُفصل بنفس تقسيم lessons.win_split: إغلاق النظام وحده، والإغلاق البشري وحده.
    human = [t for t in closed if t.get("exit_reason") == MANUAL_EXIT]
    system = [t for t in closed if t.get("exit_reason") != MANUAL_EXIT]
    return {
        "closed_total": len(closed),
        "wins_total": sum(1 for t in closed if (t.get("pnl") or 0) > 0),
        "closed_system": len(system),
        "wins_system": sum(1 for t in system if (t.get("pnl") or 0) > 0),
        "closed_human": len(human),
        "wins_human": sum(1 for t in human if (t.get("pnl") or 0) > 0),
        "closes_today": len(today_closed),
        "wins_today": sum(1 for t in today_closed if (t.get("pnl") or 0) > 0),
        "as_of": as_of,
        "checked_at": datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
    }


def main():
    stats = compute()
    body = json.dumps(stats, ensure_ascii=False, indent=2) + "\n"
    current = ""
    if os.path.exists(PATH):
        with open(PATH, encoding="utf-8") as fh:
            current = fh.read()
    if current == body:
        print("sand-stats identical: %s" % json.dumps(stats, ensure_ascii=False))
        return 0
    folder = os.path.dirname(PATH)
    if folder and not os.path.isdir(folder):
        os.makedirs(folder, exist_ok=True)
    with open(PATH, "w", encoding="utf-8") as fh:
        fh.write(body)
    print("sand-stats updated: %s" % json.dumps(stats, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
