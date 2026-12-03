"""حفظ وقراءة حالة النظام، مع فصل واضح بين حالة التشغيل الحقيقي وحالة العرض التجريبي."""

import json
import os
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from . import config

MODES = ("live", "demo")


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
        json.dump(state, handle, ensure_ascii=False, indent=2)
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
