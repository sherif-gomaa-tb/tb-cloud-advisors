"""لقطة يومية + نقطة حفظ وسط التشغيل.

الغرض: أن يبقى للدولة نسخة واحدة على الأقل لكل يوم، وأن تُحفظ تغييرات الدورة
في المستودع قبل نهاية التشغيل، لا في خطوة أخيرة فقط. لا يغيّر أي قاعدة تداول.
"""
import datetime
import json
import os
import subprocess
import time

PATHS = ("state", "status", "reports")


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def write_snapshot(state_dir="state"):
    """يكتب state/daily/YYYYMMDD.json من state/live.json ويعيد المسار."""
    src = os.path.join(state_dir, "live.json")
    if not os.path.isfile(src):
        return None
    out_dir = os.path.join(state_dir, "daily")
    os.makedirs(out_dir, exist_ok=True)
    dst = os.path.join(out_dir, _now().strftime("%Y%m%d") + ".json")
    if os.path.isfile(dst):
        return dst  # نسخة اليوم موجودة بالفعل؛ لا نعيد كتابتها كل تِك
    with open(src, encoding="utf-8") as f:
        data = json.load(f)
    payload = {"snapshot_utc": _now().isoformat() + "Z", "state": data}
    tmp = dst + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    os.replace(tmp, dst)
    return dst


def _git(*args):
    return subprocess.run(["git"] + list(args), capture_output=True, text=True)


def commit(message, paths=PATHS, retries=3):
    """يحفظ paths في المستودع. يرجع SHA الالتزام أو None إذا لا يوجد تغيير."""
    _git("config", "user.name", "cloud-advisors")
    _git("config", "user.email", "cloud-advisors@users.noreply.github.com")
    _git("add", "-A", *paths)
    if _git("diff", "--cached", "--quiet").returncode == 0:
        return None
    _git("commit", "-q", "-m", message)
    # 7 Dec 16:27: -X theirs, so a concurrent commit from the monitor (a mark
    # reset, say) resolves in favour of the run's own state instead of aborting
    # the rebase and leaving the commit unpushed. On total failure return
    # "push-failed" and print the reason: None must keep meaning "nothing to
    # commit", or a lost state looks exactly like an unchanged one.
    last = None
    for _ in range(retries):
        pull = _git("pull", "--rebase", "-X", "theirs", "-q")
        if pull.returncode == 0:
            push = _git("push", "-q")
            if push.returncode == 0:
                return _git("rev-parse", "HEAD").stdout.strip()
            last = push.stderr.strip()
        else:
            last = pull.stderr.strip()
        _git("rebase", "--abort")
        time.sleep(5)
    print("checkpoint push failed after %d attempts: %s" % (retries, (last or "")[:300]))
    return "push-failed"


def checkpoint(state_dir="state", tag="checkpoint"):
    snap = write_snapshot(state_dir)
    sha = commit("%s %s%s" % (tag, _now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                              " + daily snapshot" if snap else ""))
    return snap, sha


if __name__ == "__main__":
    snap, sha = checkpoint(os.environ.get("TB_STATE_DIR") or "state", tag="watch checkpoint")
    print("daily snapshot: %s" % snap)
    print("checkpoint commit: %s" % sha)
