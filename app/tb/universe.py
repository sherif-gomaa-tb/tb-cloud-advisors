"""كون آراء الخبراء: أعلى 20 رمزاً بسيولة 24 ساعة (شريف، 7 ديسمبر 2026، رسالة 74519176).

القواعد المتفق عليها:
- العشرون بأعلى حجم تداول 24 ساعة بالدولار، من بين أزواج USDT في كون البرنامج.
- يُستبعد أي رمز عمره على المنصة أقل من 30 يوماً (إدراج حديث أو تاريخ قصير).
- القائمة تُختار مرة في الأسبوع (أسبوع ISO) ولا تتبدل كل دورة، فلا يتبدل رمز
  تحت مركز مفتوح.
- أي رمز فيه مركز مفتوح يبقى في القائمة حتى يُغلق، ولو خرج من العشرين.
- لو تعذّر جلب السيولة تُستخدم القائمة المحفوظة، وإلا الكون الكامل، والمصدر يُسجَّل.

لا يغيّر هذا الملف أي قاعدة تداول ولا حجماً ولا وقفاً: يحدد فقط على أي رموز
يُسأل الخبراء العشرة.
"""
import json
import urllib.error
import urllib.request
from datetime import date, datetime, timezone

from . import config

TOP_N = 20
MIN_HISTORY_DAYS = 30
TICKERS_URL = "https://www.okx.com/api/v5/market/tickers?instType=SPOT"
INSTRUMENTS_URL = "https://www.okx.com/api/v5/public/instruments?instType=SPOT"
STATE_KEY = "advisor_universe"

UNIVERSE = list(config.MARKETS["crypto"]["symbols"])


def _get_json(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "tb-universe"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _inst_to_symbol(inst_id):
    """BTC-USDT -> BTCUSDT."""
    return str(inst_id or "").replace("-", "").upper()


def liquidity_map(tickers=None, instruments=None, now=None):
    """(سيولة 24 ساعة بالدولار لكل رمز في كوننا، الرموز المستبعدة لقِصر عمرها)."""
    now = now or datetime.now(timezone.utc)
    if tickers is None:
        tickers = _get_json(TICKERS_URL)
    if instruments is None:
        instruments = _get_json(INSTRUMENTS_URL)
    allowed = set(UNIVERSE)
    listed = {}
    for item in (instruments or {}).get("data") or []:
        if not str(item.get("instId", "")).endswith("-USDT"):
            continue
        try:
            listed[_inst_to_symbol(item["instId"])] = int(item.get("listTime") or 0)
        except (TypeError, ValueError):
            continue
    fresh = set()
    for symbol, list_time in listed.items():
        if not list_time:
            continue
        age_days = (now.timestamp() * 1000.0 - list_time) / 86400000.0
        if age_days < MIN_HISTORY_DAYS:
            fresh.add(symbol)
    volumes = {}
    for item in (tickers or {}).get("data") or []:
        symbol = _inst_to_symbol(item.get("instId"))
        if symbol not in allowed or symbol in fresh:
            continue
        try:
            volume = float(item.get("volCcy24h") or 0.0)
        except (TypeError, ValueError):
            continue
        if volume > 0:
            volumes[symbol] = round(volume, 2)
    return volumes, sorted(fresh & allowed)


def _week_of(today):
    try:
        day = date.fromisoformat(str(today))
    except (TypeError, ValueError):
        day = datetime.now(timezone.utc).date()
    iso = day.isocalendar()
    return "%04d-W%02d" % (iso[0], iso[1])


def _open_symbols(state):
    return sorted({p.get("symbol") for p in (state or {}).get("positions") or []
                   if p.get("market") == "crypto" and p.get("symbol")})


def pick(state=None, today=None, force=False, tickers=None, instruments=None, now=None):
    """قائمة رموز الآراء لهذا الأسبوع، مع حفظها في الحالة."""
    state = state if isinstance(state, dict) else {}
    week = _week_of(today)
    stored = state.get(STATE_KEY) if isinstance(state.get(STATE_KEY), dict) else {}
    open_symbols = _open_symbols(state)

    def _with_open(symbols):
        merged = list(symbols)
        for symbol in open_symbols:
            if symbol not in merged:
                merged.append(symbol)
        return merged

    if stored.get("week") == week and stored.get("symbols") and not force:
        symbols = _with_open(stored["symbols"])
        record = dict(stored)
        record["symbols"] = symbols
        record["kept_for_open_positions"] = [s for s in symbols if s not in stored["symbols"]]
        state[STATE_KEY] = record
        return record

    try:
        volumes, excluded_recent = liquidity_map(tickers=tickers, instruments=instruments, now=now)
    except (urllib.error.URLError, urllib.error.HTTPError, ValueError, OSError, KeyError):
        volumes, excluded_recent = {}, []
    if volumes:
        ranked = sorted(volumes.items(), key=lambda item: item[1], reverse=True)
        symbols = [symbol for symbol, _ in ranked[:TOP_N]]
        record = {
            "week": week,
            "picked_at": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"),
            "symbols": _with_open(symbols),
            "top_symbols": symbols,
            "liquidity": {symbol: volume for symbol, volume in ranked[:TOP_N]},
            "excluded_recent": excluded_recent,
            "source": "okx_liquidity",
        }
        record["kept_for_open_positions"] = [s for s in record["symbols"] if s not in symbols]
        state[STATE_KEY] = record
        return record

    # لا سيولة الآن: تبقى قائمة الأسبوع السابق كما هي، وإلا الكون الكامل.
    if stored.get("symbols"):
        record = dict(stored)
        record["week"] = week
        record["source"] = "stored_fallback"
        record["symbols"] = _with_open(stored["symbols"])
        state[STATE_KEY] = record
        return record
    record = {"week": week, "picked_at": None, "symbols": list(UNIVERSE), "top_symbols": list(UNIVERSE),
              "liquidity": {}, "excluded_recent": [], "source": "full_universe_fallback",
              "kept_for_open_positions": []}
    state[STATE_KEY] = record
    return record
