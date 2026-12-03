"""بصمة إعادة الإنتاج: النسخة، بيانات العينة، والإعدادات المؤثرة في النتيجة."""

import hashlib
import json

from . import candidates, config, lessons


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def build(state, mode, days=None):
    cfg = {"RISK": config.RISK, "LEARNING": config.LEARNING, "FEES": config.FEES,
           "GATE": candidates.GATE, "LESSON_RULE": lessons.LESSON_RULE}
    cfg_hash = hashlib.sha256(json.dumps(cfg, sort_keys=True, default=str).encode()).hexdigest()
    return {
        "version": config.VERSION,
        "mode": mode,
        "demo_days": days,
        "sample_data_sha256": (_sha(config.DATA_DIR / "sample_prices.json") or "")[:16] or None,
        "config_sha256": cfg_hash[:16],
        "engine_type": "قواعد حتمية؛ لا يوجد تعلم بنموذج لغوي",
        "data_kind": "بيانات عينة اصطناعية محلية" if mode == "demo" else "بيانات حية",
    }
