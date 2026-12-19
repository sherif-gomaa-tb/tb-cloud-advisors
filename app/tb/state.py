"""حفظ وقراءة حالة النظام، مع فصل واضح بين حالة التشغيل الحقيقي وحالة العرض التجريبي."""

import json
import os
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from . import config

MODES = ("live", "demo")

# ---------------------------------------------------------------------------
# قصّ الحالة قبل الكتابة (19 ديسمبر 2026، قرار Main)
# ---------------------------------------------------------------------------
# القص كان جوّه engine.run_day، فأي كاتب تاني (watch.py) كان بيسيب التراكم زي ما
# هو: pre_day فضل 5 أيام وintraday_days 97 بعد النشر، لأن الـwatch بيكتب من غير
# ما يمر على run_day. الآن القص دالة واحدة تُنادى من save()، فأي مسار بيكتب
# live.json بيسيبه مقصوص. لا علاقة لها بمنطق التداول: تقصّ ثلاثة مفاتيح فقط.
PRE_DAY_KEEP = 1          # نسخة «ما قبل اليوم» لليوم الحالي فقط (قارئها run_day بـ--force)
INTRADAY_KEEP = 20        # يومان من دورات النهار (10 في اليوم)
MIDDAY_KEEP = 30


def trim(state):
    """يقصّ سجلات الحالة الطويلة في مكانها ويرجّع نفس الحالة.

    دالة نقية بمعنى أنها لا تقرأ ولا تكتب خارج `state` ولا تعرف شيئاً عن التداول:
    - pre_day: تاريخ واحد فقط، الأحدث (اليوم الحالي).
    - intraday_days: آخر 20 تشغيلاً.
    - midday_days: آخر 30 تشغيلاً.
    """
    if not isinstance(state, dict):
        return state
    pre = state.get("pre_day")
    if isinstance(pre, dict) and len(pre) > PRE_DAY_KEEP:
        keep = sorted(pre)[-PRE_DAY_KEEP:]
        state["pre_day"] = {key: pre[key] for key in keep}
    for key, limit in (("intraday_days", INTRADAY_KEEP), ("midday_days", MIDDAY_KEEP)):
        rows = state.get(key)
        if isinstance(rows, list) and len(rows) > limit:
            del rows[:len(rows) - limit]
    return state



def state_path(mode="live"):
    name = "live.json" if mode == "live" else "demo.json"
    return config.STATE_DIR / name


def load(mode="live", path=None):
    path = Path(path) if path else state_path(mode)
    if not path.exists():
        return None
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def save(state, mode="live", path=None):
    path = Path(path) if path else state_path(mode)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False, dir=str(path.parent))
    try:
        # 19 ديسمبر 2026 (قرار Main): كانت الحالة بتتكتب بـindent=2، والمسافات
        # لوحدها كانت 13.9 ميجا من 37.7 ميجا في الملف — 37% من كل كوميت بيتحفظ
        # في git بلا فايدة. الحالة الحية ملف آلة، مش مستند يُقرأ؛ النسخة اليومية
        # في state/daily تفضل كما هي للقراءة عند الحاجة.
        json.dump(trim(state), handle, ensure_ascii=False, separators=(",", ":"))
        handle.flush()
        os.fsync(handle.fileno())
    finally:
        handle.close()
    os.replace(handle.name, path)
    return path


def reset(mode="live", path=None):
    path = Path(path) if path else state_path(mode)
    if path.exists():
        path.unlink()
    return path


def reset_all():
    for mode in MODES:
        reset(mode)


@contextmanager
def lock(mode="live", wait=40.0, stale=180.0):
    """قفل بسيط بملف حتى لا تكتب عمليتان (الدورة اليومية وفحص المراقبة) الحالة معاً."""
    config.STATE_DIR.mkdir(parents=True, exist_ok=True)
    path = config.STATE_DIR / ("%s.lock" % mode)
    deadline = time.time() + wait
    fd = None
    while fd is None:
        try:
            fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                if time.time() - path.stat().st_mtime > stale:
                    path.unlink()
                    continue
            except OSError:
                pass
            if time.time() > deadline:
                raise TimeoutError("الحالة مشغولة بعملية أخرى")
            time.sleep(0.5)
    try:
        yield
    finally:
        os.close(fd)
        try:
            path.unlink()
        except OSError:
            pass
