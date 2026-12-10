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

# 10 Dec: the daily file was doubling every day (0.7 MB on the 8th, 1.2 on the 9th,
# 2.3 on the 10th) because the state carries up to five near-complete copies of
# itself in `pre_day`, and every copy keeps its own `intraday_days` run log. Left
# alone it would pass GitHub's 100 MB per-file limit around the 16th-17th. The
# snapshot is a restore point, not the working state: it keeps the newest pre-day
# copy, without the nested run log (the top-level one is kept, capped), and every
# other field exactly as the state holds it. Nothing here changes a trading rule.
PRE_DAY_KEEP = 1
INTRADAY_KEEP = 1


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def slim(data, snap_date):
    """نسخة أخف من الحالة للحفظ في اللقطة اليومية.

    لا تمسّ state/live.json: تُبنى نسخة جديدة، والملف المحفوظ هو وحده الذي يُقصّ.
    pre_day: أحدث نسخة فقط، وبلا سجل intraday_days المتداخل.
    intraday_days: كل تشغيلات يوم اللقطة + آخر INTRADAY_KEEP تشغيل قبله.
    """
    out = dict(data)
    pre = data.get("pre_day")
    if isinstance(pre, dict) and pre:
        keep = {}
        for day in sorted(pre)[-PRE_DAY_KEEP:]:
            entry = pre[day]
            if isinstance(entry, dict):
                entry = dict(entry)
                entry["intraday_days"] = []
            keep[day] = entry
        out["pre_day"] = keep
    runs = data.get("intraday_days")
    if isinstance(runs, list):
        older = [r for r in runs if str(r.get("date") or "") < snap_date]
        older = older[-INTRADAY_KEEP:] if INTRADAY_KEEP > 0 else []
        same = [r for r in runs if str(r.get("date") or "") >= snap_date]
        out["intraday_days"] = older + same
    return out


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
    snap_date = _now().strftime("%Y-%m-%d")
    payload = {"snapshot_utc": _now().isoformat() + "Z",
               "state": slim(data, snap_date)}
    tmp = dst + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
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
