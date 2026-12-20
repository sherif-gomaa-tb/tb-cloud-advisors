"""Cloud paper cycle. Paper only. Never prints secrets."""
import json, os, subprocess, sys, datetime
cycle = os.environ.get("INPUT_CYCLE") or ""
sched = os.environ.get("SCHED") or ""
slot = None
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "app"))
from tb.schedule_map import cycle_and_slot  # noqa: E402

if os.environ.get("EVENT") == "schedule":
    # 7 ديسمبر 2026: عشر دورات في اليوم. 17:07Z هي الدورة الكاملة المسائية،
    # 11:11Z دورة المنتصف، وأي خانة أخرى تصبح دورة نهار بخانتها الزمنية.
    # 7 ديسمبر 20:26 (موافقة المالك عبر Main): القراءة من أول حقلين بالترتيب
    # الصح — قبل كده "7 17 * * *" ما كانش بيبدأ بـ"17 " فاليومية بقت نهار.
    cycle, slot = cycle_and_slot(sched)
# 7 ديسمبر 2026 (قرار المالك، عبر Main): المونيتور يطلق الخانات العشر في مواعيدها،
# فتصل الخانة مع الإطلاق اليدوي. الجدولة تبقى خطاً ثانياً، والدورة نفسها idempotent
# لكل (تاريخ، خانة)، فإطلاق مكرر لنفس الخانة يُتخطّى ولا ينفّذ دورتين.
slot_input = (os.environ.get("SLOT") or "").strip()
if os.environ.get("EVENT") != "schedule" and slot_input:
    slot = slot_input
if cycle not in ("daily", "midday", "intraday"):
    cycle = "daily"
if not os.environ.get("TB_MODEL_API_KEY"):
    for k in ("TB_MODEL_API_KEY", "TB_MODEL_BASE_URL", "TB_MODEL_NAME"):
        os.environ.pop(k, None)
dry = os.environ.get("DRY") == "true"
if dry:
    import shutil, tempfile
    tmp = tempfile.mkdtemp()
    src = os.environ.get("TB_STATE_DIR") or "state"
    if os.path.isdir(src):
        shutil.copytree(src, tmp + "/state")
    os.environ["TB_STATE_DIR"] = tmp + "/state"
    os.environ["TB_REPORT_DIR"] = tmp + "/reports"
os.environ["TB_GUI"] = "1"
os.environ["PYTHONUTF8"] = "1"
args = [sys.executable, "-X", "utf8", "run.py", cycle]
if cycle == "intraday":
    args += ["--slot", slot or "intraday"]
if cycle == "daily" and (dry or os.environ.get("FORCE") == "true"):
    args += ["--force"]
# 20 ديسمبر 2026: الدورة الكاملة المنطلقة من المراقب بخطوة زمنية (07:00 مثلاً)
# تسجل خانتها، وإلا مفيش حاجة تفرّقها عن دورة 17:07 المسائية.
if cycle == "daily" and slot:
    args += ["--slot", slot]
p = subprocess.run(args, cwd="app", capture_output=True, text=True, encoding="utf-8")
out = p.stdout + p.stderr
print(out[-3000:])
summ = None
for line in out.splitlines():
    if line.startswith("TB_SUMMARY "):
        summ = json.loads(line[len("TB_SUMMARY "):])

# 13 ديسمبر 2026 (موافقة Main): تكرار نفس الخانة يخرج قبل جلب البيانات، فلا state
# ولا status ولا checkpoint. التاريخ يفضل نظيف، والجدول يفضل خطاً ثانياً كما هو.
if any(line.startswith("TB_SKIP ") for line in out.splitlines()):
    print("خانة مكررة: مفيش كتابة state ولا status ولا checkpoint.")
    sys.exit(0)
status = {
    "label": "cloud copy (GitHub Actions, Linux). Paper only. Separate from the Windows app account.",
    "paper_only": True,
    "cycle": cycle,
    "slot": slot,
    "dry_run_state_not_saved": dry,
    "exit_code": p.returncode,
    "run_at_utc": datetime.datetime.utcnow().isoformat() + "Z",
    "event": os.environ.get("EVENT"),
    "ai_key_present": bool(os.environ.get("TB_MODEL_API_KEY")),
    # 19 ديسمبر 2026: نسبة الفوز تُكتب مفصولة (النظام وحده / الإغلاق البشري وحده / المجموع).
    # win_rate وحده كان يعرض 49% ويخفي أن النظام نفسه عند 25.4%.
    "summary": {k: summ.get(k) for k in ("date", "mode", "actions", "executed", "closed", "equity", "model_configured", "model_calls", "model_errors", "model_rate_limited", "model_quality", "closed_total", "win_rate", "win_rate_system", "win_rate_human", "closed_system", "wins_system", "closed_human", "wins_human", "active_lessons", "version", "shadow")} if summ else None,
}
os.makedirs("status", exist_ok=True)
json.dump(status, open("status/latest.json", "w"), ensure_ascii=False, indent=1)
with open("status/history.jsonl", "a") as f:
    f.write(json.dumps(status, ensure_ascii=False) + "\n")

# v0.8.4: نقطة حفظ وسط التشغيل + لقطة يومية، قبل خطوة الحفظ الأخيرة في الوركفلو.
# لو مات التشغيل بعد هذه النقطة لا تضيع الدورة. لا تغيير في أي قاعدة تداول.
if not dry:
    try:
        import snapshot
        snap, sha = snapshot.checkpoint(os.environ.get("TB_STATE_DIR") or "state", tag="cycle checkpoint")
        print("daily snapshot: %s" % snap)
        print("checkpoint commit: %s" % sha)
    except Exception as exc:  # الحفظ النهائي في الوركفلو يبقى شبكة أمان
        print("mid-run checkpoint skipped: %s" % exc)

sys.exit(0 if p.returncode in (0, 2) else p.returncode)
