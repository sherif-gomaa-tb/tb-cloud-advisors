"""تحويل جدولة جيتهاب (cron) إلى نوع الدورة وخانتها.

7 ديسمبر 2026: كان الفحص `sched.startswith("17 ")` على نص "7 17 * * *"، وهو
بيبدأ بـ"7 " مش "17 "، فكانت الدورة اليومية بتتحوّل لدورة نهار بخانة 17:07.
ونتيجة كده إن كرون جيتهاب المتأخر شغّل نفس السلوت مرتين. هنا بنقرا الدقايق
والساعة من أول حقلين بالترتيب الصح."""

DAILY = "17:07"
MIDDAY = "11:11"


def cycle_and_slot(sched):
    """(cycle, slot) من نص الـ cron. cycle: daily / midday / intraday."""
    fields = (sched or "").split()
    minute = hour = None
    if len(fields) >= 2 and fields[0].isdigit() and fields[1].isdigit():
        minute, hour = int(fields[0]), int(fields[1])
    if minute is None:
        return "daily", None
    stamp = "%02d:%02d" % (hour, minute)
    if stamp == DAILY:
        return "daily", None
    if stamp == MIDDAY:
        return "midday", None
    return "intraday", stamp
