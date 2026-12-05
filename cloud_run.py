"""Cloud paper cycle. Paper only. Never prints secrets."""
import json, os, subprocess, sys, datetime
cycle = os.environ.get("INPUT_CYCLE") or ""
sched = os.environ.get("SCHED") or ""
if os.environ.get("EVENT") == "schedule":
    cycle = "midday" if sched.startswith("11 ") else "daily"
if cycle not in ("daily", "midday"):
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
p = subprocess.run([sys.executable, "-X", "utf8", "run.py", cycle] + (["--force"] if cycle == "daily" and (dry or os.environ.get("FORCE") == "true") else []), cwd="app", capture_output=True, text=True, encoding="utf-8")
out = p.stdout + p.stderr
print(out[-3000:])
summ = None
for line in out.splitlines():
    if line.startswith("TB_SUMMARY "):
        summ = json.loads(line[len("TB_SUMMARY "):])
status = {
    "label": "cloud copy (GitHub Actions, Linux). Paper only. Separate from the Windows app account.",
    "paper_only": True,
    "cycle": cycle,
    "dry_run_state_not_saved": dry,
    "exit_code": p.returncode,
    "run_at_utc": datetime.datetime.utcnow().isoformat() + "Z",
    "event": os.environ.get("EVENT"),
    "ai_key_present": bool(os.environ.get("TB_MODEL_API_KEY")),
    "summary": {k: summ.get(k) for k in ("date", "mode", "actions", "executed", "closed", "equity", "model_configured", "model_calls", "model_errors", "model_rate_limited", "closed_total", "win_rate", "active_lessons", "version")} if summ else None,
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
