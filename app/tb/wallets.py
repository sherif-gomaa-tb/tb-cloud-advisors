"""مراقبة عناوين بيتكوين عامة (قراءة فقط): رصيد وعدد معاملات، بلا مفاتيح.

العنوان العام ليس سراً: أي شخص يستطيع رؤيته على السلسلة. البرنامج يقرأ فقط
من مصدر عام (Blockstream، واحتياطياً mempool.space) ولا يستطيع التحكم بأي
عنوان ولا إرسال أي شيء منه. العناوين تُدخل من شاشة الإعدادات.
"""

import json
import os
import tempfile
from datetime import datetime, timezone

from . import config, data

FILE_NAME = "wallets.json"
MAX_ADDRESSES = 10


def _es_base():
    return os.environ.get("TB_BLOCKSTREAM_BASE") or "https://blockstream.info/api"


def _mp_base():
    return os.environ.get("TB_MEMPOOL_BASE") or "https://mempool.space/api"


def configured_addresses():
    raw = os.environ.get("TB_WALLET_ADDRESSES") or ""
    addresses = [part.strip() for part in raw.replace("\n", ",").split(",") if part.strip()]
    return addresses[:MAX_ADDRESSES]


def _path():
    return config.STATE_DIR / FILE_NAME


def load():
    path = _path()
    if not path.exists():
        return {"addresses": {}, "last_error": None}
    try:
        with path.open(encoding="utf-8") as handle:
            doc = json.load(handle)
        if not isinstance(doc.get("addresses"), dict):
            raise ValueError("bad")
        return doc
    except (ValueError, OSError):
        return {"addresses": {}, "last_error": "ملف مراقبة العناوين تالف، بدأت سجلاً جديداً"}


def save(doc):
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False, dir=str(path.parent))
    try:
        json.dump(doc, handle, ensure_ascii=False)
        handle.flush()
        os.fsync(handle.fileno())
    finally:
        handle.close()
    os.replace(handle.name, path)


def fetch_address(address):
    """يرجع (رصيد_ساتوشي، عدد_المعاملات) من Blockstream أو mempool.space."""
    last_error = None
    for base in (_es_base(), _mp_base()):
        try:
            row = data._http_json("%s/address/%s" % (base, address), timeout=15)
            chain = row.get("chain_stats") or {}
            mempool = row.get("mempool_stats") or {}
            funded = int(chain.get("funded_txo_sum", 0)) + int(mempool.get("funded_txo_sum", 0))
            spent = int(chain.get("spent_txo_sum", 0)) + int(mempool.get("spent_txo_sum", 0))
            count = int(chain.get("tx_count", 0)) + int(mempool.get("tx_count", 0))
            return funded - spent, count
        except (data.DataError, KeyError, TypeError, ValueError) as exc:
            last_error = exc
    raise data.DataError("تعذر قراءة العنوان: %s" % last_error)


def tick(fetch=None):
    """فحص واحد لكل العناوين المهيأة. لا يرمي استثناء على فشل الشبكة."""
    addresses = configured_addresses()
    if not addresses:
        return {"configured": False, "note": "لا توجد عناوين مراقبة. أضف عنواناً عاماً من الإعدادات."}
    doc = load()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    results = []
    errors = []
    for address in addresses:
        try:
            sats, count = (fetch or fetch_address)(address)
        except data.DataError as exc:
            errors.append(str(exc)[:100])
            continue
        previous = (doc["addresses"].get(address) or {}).get("balance_sats")
        entry = {"balance_sats": sats, "tx_count": count, "checked_at": now,
                 "change_sats": (sats - previous) if previous is not None else None}
        doc["addresses"][address] = entry
        results.append(dict({"address": address}, **entry))
    doc["last_error"] = "; ".join(errors) if errors else None
    save(doc)
    return {"configured": True, "results": results, "errors": errors,
            "paper_note": "قراءة فقط من السلسلة العامة. لا تحكم بالعنوان ولا إرسال منه."}


def summary():
    doc = load()
    addresses = configured_addresses()
    rows = []
    for address in addresses:
        entry = doc["addresses"].get(address)
        if entry:
            rows.append(dict({"address": address}, **entry))
    return {"configured": bool(addresses), "rows": rows, "last_error": doc.get("last_error")}


def fmt_btc(sats):
    if sats is None:
        return "—"
    return "%.8f" % (sats / 1e8)
