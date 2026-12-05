"""شبكة النطاق (grid): نطاق من آخر 30 يوماً، 10 مستويات متساوية، وحدة لكل مستوى.

القواعد (كما حُدِّدت):
- النطاق = أعلى وأدنى إغلاق في آخر 30 يوماً. تُدرَج العملة فقط إذا كانت نسبة أعلى/أدنى <= 2.0
  وكان السعر قد قضى 80% من المدة على الأقل داخل النطاق.
- 10 مستويات متساوية بين أدنى وأعلى النطاق.
- يُشترى مستوى واحد عند الهبوط عبره، ويُباع عند الصعود عبر المستوى الأعلى (الوحدة الأقدم أولاً).
- تُحتسب الرحلات المكتملة فقط (شراء ثم بيع).
- الوحدة = 1/10 من تخصيص العملة. التخصيص صغير وثابت: 40 دولاراً لكل عملة، أي 1% من كتاب
  العملات الرقمية (4000 دولار)، ووحدة = 4 دولارات. السبب: لو امتلأت كل المستويات العشرة
  ثم كسر النطاق، تكون الخسارة القصوى في العملة الواحدة دولارات قليلة.
- عمولة حقيقية 0.1% على كل شراء وبيع + انزلاق 0.05%. الإجمالي والصافي يُفصَلان.
- كسر النطاق: إغلاق أقل من أدنى النطاق بـ3% => تُغلق الشبكة بسعر السوق وتُسجَّل الخسارة.

دفتر منفصل تماماً: لا يدخل في state/live.json ولا في عدّاد الآراء ولا في الأوزان ولا في أي
قاعدة قائمة. ملفه state/grid.json.
"""
import json
import os

from . import config

LABEL = "شبكة النطاق: دفتر منفصل، اختبار على بيانات ماضية، لا تغيّر أي قاعدة قائمة"


def band(closes, cfg=None):
    """يحسب النطاق من إغلاقات المدة (30 يوماً) ويقرر الأهلية."""
    cfg = cfg or config.GRID
    if len(closes) < cfg["band_days"]:
        return None
    window = list(closes)[-cfg["band_days"]:]
    low, high = min(window), max(window)
    if low <= 0:
        return None
    inside = sum(1 for c in window if low <= c <= high) / float(len(window))
    ratio = high / low
    ok = ratio <= cfg["max_ratio"] and inside >= cfg["min_inside"]
    return {"low": low, "high": high, "ratio": round(ratio, 4),
            "inside": round(inside, 4), "qualified": bool(ok)}


def levels(low, high, n=None):
    """مستويات الشبكة من الأدنى إلى الأعلى (n+1 مستوى)."""
    n = n or config.GRID["levels"]
    step = (high - low) / float(n)
    return [low + step * k for k in range(n + 1)]


class Grid:
    """شبكة واحدة على عملة واحدة. تستقبل سعر الإغلاق اليومي وتحدّث الوحدات والدفتر."""

    def __init__(self, low, high, alloc=None, cfg=None):
        cfg = cfg or config.GRID
        self.cfg = cfg
        self.low, self.high = low, high
        self.lv = levels(low, high, cfg["levels"])
        self.unit = (alloc if alloc is not None else cfg["alloc_per_coin"]) / float(cfg["levels"])
        self.fee_pct = float(config.FEES["fee_pct"])
        self.slip_pct = float(config.FEES["slippage_pct"])
        self.units = {}          # رقم المستوى -> سعر الشراء
        self.prev = None
        self.closed = False
        self.trips = 0
        self.gross = 0.0
        self.fees = 0.0
        self.slip = 0.0
        self.breaks = 0
        self.worst_break = 0.0
        self.events = []

    # --- محاسبة ---
    def _close_unit(self, buy, sell):
        qty = self.unit / buy
        gross = (sell - buy) * qty
        fee = (buy + sell) * qty * self.fee_pct
        slip = (buy + sell) * qty * self.slip_pct
        self.gross += gross
        self.fees += fee
        self.slip += slip
        return gross

    def _close_all(self, price):
        if not self.units:
            return 0.0
        loss = 0.0
        for buy in list(self.units.values()):
            loss += self._close_unit(buy, price)
        self.units.clear()
        return loss

    def on_price(self, price):
        """يعالج إغلاق يوم واحد. يعيد حدثاً إن وقع."""
        event = None
        if self.closed:
            return None
        if price < self.low * (1 - self.cfg["break_drop"]):
            loss = self._close_all(price)
            self.breaks += 1
            self.closed = True
            self.worst_break = min(self.worst_break, loss)
            event = {"kind": "band_break", "price": price, "loss": round(loss, 4),
                     "bottom": self.low, "trigger": round(self.low * (1 - self.cfg["break_drop"]), 8)}
        elif self.prev is not None:
            for k in range(1, len(self.lv)):
                if self.prev > self.lv[k] >= price and k not in self.units:
                    self.units[k] = self.lv[k]
            for k in range(2, len(self.lv)):
                if self.prev < self.lv[k] <= price and (k - 1) in self.units:
                    buy = self.units.pop(k - 1)
                    self._close_unit(buy, self.lv[k])
                    self.trips += 1
        self.prev = price
        return event

    def finish(self, price):
        """إغلاق الوحدات المتبقية عند نهاية المدة بسعر السوق (لا تُحتسب رحلة مكتملة)."""
        leftover = len(self.units)
        loss = self._close_all(price) if leftover else 0.0
        return {"leftover_units": leftover, "leftover_pnl": round(loss, 4)}

    def summary(self):
        net = self.gross - self.fees - self.slip
        return {"trips": self.trips, "gross": round(self.gross, 4), "fees": round(self.fees, 4),
                "slippage": round(self.slip, 4), "net": round(net, 4),
                "breaks": self.breaks, "worst_break": round(self.worst_break, 4),
                "open_units": len(self.units)}


def run_window(closes, cfg=None, alloc=None):
    """نافذة واحدة: أول 30 يوماً نطاق، والـ30 التالية تداول. لا بيانات مستقبلية."""
    cfg = cfg or config.GRID
    n = cfg["band_days"]
    if len(closes) < 2 * n:
        return None
    info = band(closes[:n], cfg)
    if not info:
        return None
    if not info["qualified"]:
        return {"qualified": False, "band": info}
    g = Grid(info["low"], info["high"], alloc=alloc, cfg=cfg)
    for price in closes[n:2 * n]:
        g.on_price(price)
    end = g.finish(closes[2 * n - 1])
    out = g.summary()
    out.update({"qualified": True, "band": info, "end": end})
    return out


def backtest(symbols=None, days=None, fetch=None, cfg=None, alloc=None):
    """اختبار على كل العملات: نوافذ متتالية بلا تداخل (30 نطاق + 30 تداول)."""
    from . import data
    cfg = cfg or config.GRID
    fetch = fetch or data.coinbase_daily
    days = days or cfg["backtest_days"]
    symbols = symbols or list(config.MARKETS["crypto"]["symbols"])
    rows = []
    errors = {}
    for symbol in symbols:
        try:
            series = fetch(symbol, days)
        except Exception as exc:  # noqa: BLE001
            errors[symbol] = str(exc)[:120]
            continue
        closes = [p["close"] for p in series]
        agg = {"symbol": symbol, "windows": 0, "trips": 0, "gross": 0.0, "fees": 0.0,
               "slippage": 0.0, "net": 0.0, "breaks": 0, "worst_break": 0.0,
               "leftover_units": 0, "positive_windows": 0}
        off = 0
        n = cfg["band_days"]
        while off + 2 * n <= len(closes):
            r = run_window(closes[off:off + 2 * n], cfg, alloc)
            off += n
            if not r or not r.get("qualified"):
                continue
            agg["windows"] += 1
            for key in ("trips", "gross", "fees", "slippage", "net", "breaks"):
                agg[key] += r[key]
            agg["worst_break"] = min(agg["worst_break"], r["worst_break"])
            agg["leftover_units"] += r["end"]["leftover_units"]
            if r["net"] > 0:
                agg["positive_windows"] += 1
        if agg["windows"]:
            for key in ("gross", "fees", "slippage", "net"):
                agg[key] = round(agg[key], 2)
            agg["worst_break"] = round(agg["worst_break"], 2)
            rows.append(agg)
    rows.sort(key=lambda r: r["net"], reverse=True)
    total = {k: round(sum(r[k] for r in rows), 2) for k in ("gross", "fees", "slippage", "net")}
    total.update({
        "coins": len(rows),
        "trips": sum(r["trips"] for r in rows),
        "breaks": sum(r["breaks"] for r in rows),
        "windows": sum(r["windows"] for r in rows),
        "coins_positive": sum(1 for r in rows if r["net"] > 0),
        "coins_negative": sum(1 for r in rows if r["net"] < 0),
        "leftover_units": sum(r["leftover_units"] for r in rows),
        "worst_break": round(min([r["worst_break"] for r in rows] or [0.0]), 2),
        "alloc_per_coin": alloc or cfg["alloc_per_coin"],
        "unit": round((alloc or cfg["alloc_per_coin"]) / float(cfg["levels"]), 2),
    })
    return {"label": LABEL, "rows": rows, "total": total, "errors": errors,
            "config": dict(cfg)}


def write_ledger(result, state_dir="state", enabled=None):
    """يكتب دفتر الشبكة المنفصل state/grid.json. لا يمسّ state/live.json."""
    cfg = config.GRID
    os.makedirs(state_dir, exist_ok=True)
    path = os.path.join(state_dir, "grid.json")
    payload = {
        "label": LABEL,
        "version": config.VERSION,
        "enabled": cfg["enabled"] if enabled is None else bool(enabled),
        "alloc_per_coin": cfg["alloc_per_coin"],
        "unit": round(cfg["alloc_per_coin"] / float(cfg["levels"]), 2),
        "levels": cfg["levels"],
        "band_days": cfg["band_days"],
        "max_ratio": cfg["max_ratio"],
        "min_inside": cfg["min_inside"],
        "break_drop": cfg["break_drop"],
        "backtest": {"total": result["total"], "rows": result["rows"],
                     "errors": result.get("errors", {})},
        "positions": {},
        "history": [],
    }
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    return path
