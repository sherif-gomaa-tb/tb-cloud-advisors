"""مراقبة العملات الرقمية كل 15 دقيقة: أسعار فقط وسجل يومي لحظي.

لا قواعد دخول ولا خروج هنا بعد. هذه الوحدة تجلب السعر اللحظي من مصدر عام (Coinbase)،
وتحفظه في سجل محلي، وتحسب تغيراً وصفياً (ساعة و24 ساعة) للعرض فقط.
ورقي بالكامل: لا مفاتيح ولا حسابات ولا تنفيذ."""
import json
import os
import time
import tempfile
from datetime import date, datetime, timedelta, timezone

from . import arbitrage, broker, config, data, learning, strategies, wallets, state as state_mod

SYMBOLS = tuple(config.MARKETS["crypto"]["symbols"])
KEEP_DAYS = 7
MIN_GAP_SECONDS = 300
FILE_NAME = "crypto_watch.json"


def _base():
    return os.environ.get("TB_COINBASE_BASE") or "https://api.exchange.coinbase.com"


def _path():
    return config.STATE_DIR / FILE_NAME


def load():
    path = _path()
    if not path.exists():
        return {"version": 1, "points": [], "last_error": None}
    try:
        with path.open(encoding="utf-8") as handle:
            doc = json.load(handle)
        if not isinstance(doc.get("points"), list):
            raise ValueError("bad")
        return doc
    except (ValueError, OSError):
        return {"version": 1, "points": [], "last_error": "ملف المراقبة تالف، بدأت سجلاً جديداً"}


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


def _one_price(symbol, attempts=2):
    product = data.COINBASE_MAP[symbol]
    last = ""
    for attempt in range(attempts):
        try:
            row = data._http_json("%s/products/%s/ticker" % (_base(), product), timeout=15)
            price = float(row["price"])
            if not price > 0:
                raise data.DataError("سعر غير صالح")
            return symbol, price, None
        except (data.DataError, KeyError, TypeError, ValueError) as exc:
            last = str(exc)[:120]
            if "429" in last and attempt + 1 < attempts:
                time.sleep(0.6)   # المصدر العام يرفض الطلبات السريعة: نتمهل ونعيد مرة واحدة
                continue
            break
    return symbol, None, last


def fetch_prices():
    """يرجع (أسعار، أخطاء). الفشل الجزئي مسموح ولا يُخمَّن أي سعر ناقص.
    v0.8.2: 100 عملة تُجلب على التوازي، وإلا طال زمن المراقبة كل 15 دقيقة."""
    from concurrent.futures import ThreadPoolExecutor

    prices, errors = {}, {}
    # v0.8.2: عاملان فقط. القياس: 2 = 100/100 في 5 ثوان، 4 = 36 خطأ 429.
    with ThreadPoolExecutor(max_workers=2) as pool:
        for symbol, price, error in pool.map(_one_price, SYMBOLS):
            if error is not None:
                errors[symbol] = error
            else:
                prices[symbol] = price
    return prices, errors


def _parse(ts):
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def change_since(points, symbol, now, hours):
    """التغير النسبي مقارنة بأقرب نقطة قبل الفترة المطلوبة. None إن لم يوجد سجل كافٍ."""
    cutoff = now - timedelta(hours=hours)
    last = points[-1]["prices"].get(symbol) if points else None
    base = None
    for point in points:
        if _parse(point["ts"]) <= cutoff and symbol in point["prices"]:
            base = point["prices"][symbol]
    if base is None or last is None or base <= 0:
        return None
    return round(last / base - 1.0, 4)


def _mark_price(symbol, prices):
    """(سعر العلامة، مصدره، تاريخه) لرمز: من أسعار الفحص إن وُجد، وإلا آخر سعر
    داخل الجلسة، وإلا آخر إغلاق يومي. التاريخ None يعني سعراً لحظياً بلا إغلاق.
    (None, None, None) يعني: لا سعر موثوق الآن، ولا نخمّن."""
    if symbol in prices:
        return prices[symbol], "live_ticker", None
    if symbol not in data.COINBASE_MAP:
        live = None
        src = None
        day = None
        # v0.8.6: أسهم البورصة المصرية من ماسح TradingView، لأن Yahoo توقف عن تحديثها.
        if symbol.upper().endswith(".CA"):
            # 7 Dec 2026: الماسح يرسل update_time، فصار تاريخ الجلسة معروفاً
            # ويُحفظ مع العلامة. قبل كده كان .CA يُحفظ بلا تاريخ أبداً.
            try:
                quote = data.tradingview_quote(symbol)
            except data.DataError:
                quote = None
            if quote and quote.get("price") and quote["price"] > 0:
                live = quote["price"]
                day = quote.get("date")
                src = "tradingview"
        if not live or live <= 0:
            try:
                bar = data.yahoo_last_bar(symbol)
                live = bar["price"] if bar else None
                day = bar["date"] if bar else None
                src = "yahoo_last" if live else None
            except data.DataError:
                live = None
                src = None
                day = None
        if live and live > 0:
            return live, src, day
    try:
        history = data.fetch_history(symbol, 5)
        price = float(history[-1]["close"])
        if price > 0:
            return price, "daily_close", history[-1].get("date")
        return None, None, None
    except (data.DataError, KeyError, IndexError, TypeError, ValueError):
        return None, None, None


def _retry_mark(state, market, symbol, price, src, problem, now=None):
    """علامة مرفوضة: يُعاد جلبها مرة واحدة من المصدر البديل، وإلا تُبقى العلامة السابقة.
    لا تُكتب علامة مرفوضة في الحالة أبداً، ولا يتحرك رصيد عليها."""
    alt = None
    alt_src = None
    alt_day = None
    if symbol.upper().endswith(".CA"):
        try:
            if src != "tradingview":
                # المصدر البديل يحمل تاريخه أيضاً، فلا تُكتب علامة بلا تاريخ.
                alt_quote = None
                try:
                    alt_quote = data.tradingview_quote(symbol)
                except data.DataError:
                    alt_quote = None
                alt = (alt_quote or {}).get("price")
                alt_src = "tradingview"
                alt_day = (alt_quote or {}).get("date")
            else:
                alt, alt_src = data.yahoo_last(symbol), "yahoo_last"
        except data.DataError:
            alt, alt_src = None, None
    if alt and alt > 0 and not broker.mark_problem(state, market, symbol, alt):
        broker.log_mark_reject(state, market, symbol, price, problem, source=src, action="used_alternative", now=now)
        return alt, alt_src, alt_day
    prev = broker.previous_mark(state, symbol)
    broker.log_mark_reject(state, market, symbol, price, problem, source=src, action="kept_previous", now=now)
    return prev, "previous_mark", None


def _write_marks(state, prices, now):
    """يعيد حساب رصيد كل كتاب من أسعار السوق الحالية ويحفظه في الحالة.

    v0.8.6: قبل هذا كانت الأسعار لا تُحفظ بين الدورات، فيبقى رصيد الكتاب في
    state/live.json ثابتاً ساعات بينما السوق يتحرك، وأي رقم يُعرض بين دورتين
    يكون قديماً. هنا نحفظ العلامة فقط: لا قاعدة دخول ولا خروج ولا وقف ولا حجم.
    لا يُحدَّث كتاب إذا غاب سعر أي مركز مفتوح فيه، حتى لا يُخمَّن رصيد."""
    updated = False
    marks = state.get("marks") if isinstance(state.get("marks"), dict) else {}
    marked = dict(marks.get("prices") or {})
    dates = dict(marks.get("dates") or {})
    today_iso = now.date().isoformat()
    for market in config.MARKETS:
        positions = [p for p in state.get("positions", []) if p.get("market") == market]
        if not positions:
            continue
        snap = {"symbols": {}}
        ok = True
        for position in positions:
            symbol = position["symbol"]
            price, src, day = _mark_price(symbol, prices)
            if price and price > 0:
                problem = broker.mark_problem(state, market, symbol, price)
                if problem:
                    price, src, day = _retry_mark(state, market, symbol, price, src, problem, now)
            if not price or price <= 0:
                ok = False
                break
            snap["symbols"][symbol] = {"price": price}
            marked[symbol] = round(price, 6)
            # v0.8.9: تاريخ السعر يُحفظ معه، فإغلاق يوم سابق لا يبدو سعراً حالياً.
            # 7 Dec 2026: سعر لحظي بلا تاريخ لا يمحو تاريخاً معروفاً.
            if day:
                dates[symbol] = day
            if day and day < today_iso:
                print("mark_daily_close %s %s من %s" % (market, symbol, day))
        if not ok:
            continue
        equity = round(broker.market_equity(state, market, snap), 2)
        book = state["markets"].setdefault(market, {})
        if book.get("equity") != equity:
            book["equity"] = equity
            updated = True
    if marked:
        state["marks"] = {"as_of": now.isoformat(timespec="seconds"), "prices": marked, "dates": dates}
        # 21 Dec 2026: العلامات نفسها تُحسب تغييراً. قبل كده كان حفظ live.json معلّقاً على
        # تغيّر رصيد كتاب فقط، فلو الأسعار اتجددت والرصيد قرّب لنفس القرشين يبقى الملف ما
        # بيتكتبش، ووقت «آخر تحديث» على الصفحة يجمّد بينما الفحص الآلي شغّال.
        updated = True
    return updated


def manage_open_crypto(prices, today=None, now=None, wait=40.0):
    """يطبّق وقف الخسارة والهدف الحاليين فقط على مراكز العملات الرقمية المفتوحة في الدفتر الورقي الحي.

    لا دخول جديد هنا، ولا تغيير للوقف أو الهدف، ولا شرط مدة الاحتفاظ (يبقى للدورة اليومية).
    نفس منطق الإغلاق والرسوم والانزلاق المستخدم في الدورة اليومية."""
    from . import engine  # تجنب الاستيراد الدائري
    today = today or date.today().isoformat()
    now = now or datetime.now(timezone.utc)
    with state_mod.lock("live", wait=wait):
        state = state_mod.load("live")
        if not state:
            return []
        closed = []
        grid_events = strategies.grid_update(state, prices, now)
        try:
            from . import scoring
            _had = bool(state.get("intraday_pending"))
            scoring.score_intraday(state, prices, now)
            state["_intraday_dirty"] = _had
        except Exception:  # noqa: BLE001
            pass
        for position in list(state.get("positions", [])):
            if position.get("market") != "crypto":
                continue
            price = prices.get(position["symbol"])
            if not price:
                continue
            side = position.get("side", "long")
            reason = trigger = None
            if side == "short":
                if price >= position["stop"]:
                    reason, trigger = "وقف الخسارة", position["stop"]
                elif price <= position["target"]:
                    reason, trigger = "الهدف", position["target"]
            elif price <= position["stop"]:
                reason, trigger = "وقف الخسارة", position["stop"]
            elif price >= position["target"]:
                reason, trigger = "الهدف", position["target"]
            if reason:
                # 19 ديسمبر 2026 (المرحلة 3): الوقف يتنفذ على السعر اللي كسره فعلاً،
                # لا على رقم الوقف. الهدف يفضل على سعر الهدف (أمر حد)، والسعر هنا
                # لحظي من مصدر حقيقي فجودته مؤكدة.
                fill_price = trigger if reason == "الهدف" else price
                record = broker.close_position(state, position, fill_price, today, reason,
                                               fill="confirmed")
                record["intraday"] = True
                closed.append(record)
        # العلامات تُكتب في كل فحص، لا في الدورات فقط (v0.8.6)
        marks_changed = _write_marks(state, prices, now)
        dirty = state.pop("_intraday_dirty", False)
        if not closed and not grid_events:
            if dirty or marks_changed:
                state_mod.save(state, "live")
            return []
        if grid_events and not closed:
            state_mod.save(state, "live")
            return []
        # 19 ديسمبر 2026: نفس مسار الإغلاق الواحد (إحصاء + بوابة أوزان + دروس + مسار القياس)
        learning.after_close(state, closed, today)
        snap = {"symbols": {sym: {"price": p} for sym, p in prices.items()}}
        state["markets"]["crypto"]["equity"] = broker.market_equity(state, "crypto", snap)
        log = state.setdefault("intraday_closed", [])
        for record in closed:
            log.append({"id": record["id"], "date": today, "ts": now.isoformat(), "symbol": record["symbol"],
                        "reason": record["exit_reason"], "pnl": round(record["pnl"], 2),
                        "r": round(record["r"], 2)})
        del log[:-50]
        state_mod.save(state, "live")
        return closed


def tick(now=None, force=False, fetch=None):
    """فحص واحد. يرجع ملخصاً صغيراً للواجهة، ولا يرمي استثناء على فشل الشبكة."""
    now = now or datetime.now(timezone.utc)
    doc = load()
    points = doc["points"]
    if not force and points:
        gap = (now - _parse(points[-1]["ts"])).total_seconds()
        if gap < MIN_GAP_SECONDS:
            return summary(doc, now, status="skipped", note="فحص حديث، لم أكرر")
    prices, errors = (fetch or fetch_prices)()
    if not prices:
        doc["last_error"] = "تعذر جلب الأسعار: " + "; ".join("%s: %s" % kv for kv in errors.items())
        doc["last_attempt"] = now.isoformat()
        save(doc)
        return summary(doc, now, status="failed", note=doc["last_error"])
    points.append({"ts": now.isoformat(), "prices": {k: round(v, 6) for k, v in prices.items()}})
    cutoff = now - timedelta(days=KEEP_DAYS)
    points[:] = [p for p in points if _parse(p["ts"]) >= cutoff]
    doc["last_error"] = ("أسعار ناقصة: " + "; ".join("%s: %s" % kv for kv in errors.items())) if errors else None
    doc["last_attempt"] = now.isoformat()
    save(doc)
    result = summary(doc, now, status="partial" if errors else "ok")
    try:
        closed = manage_open_crypto(prices, now=now)
    except (TimeoutError, OSError, ValueError, KeyError) as exc:
        closed = []
        result["note"] = "تعذرت مراجعة المراكز المفتوحة هذه المرة: %s" % str(exc)[:100]
    result["closed_intraday"] = [{"symbol": r["symbol"], "reason": r["exit_reason"],
                                  "pnl": round(r["pnl"], 2)} for r in closed]
    # فروق المنصات والعناوين العامة: عرض فقط، وأي فشل فيها لا يفسد فحص الأسعار
    try:
        if os.environ.get("TB_ARBITRAGE", "on").strip().lower() not in ("off", "0", "false"):
            arb = arbitrage.scan(now=now)
            best = None
            for row in arb["rows"]:
                if best is None or row["gross_pct"] > best["gross_pct"]:
                    best = row
            result["arbitrage"] = {"checked_at": arb["checked_at"], "best_gross": best,
                                   "errors": len(arb["errors"]), "paper_only": True}
    except Exception as exc:  # noqa: BLE001 - مراقبة عرضية لا توقف الفحص
        result["arbitrage"] = {"error": str(exc)[:100], "paper_only": True}
    try:
        wallet_result = wallets.tick()
        if wallet_result.get("configured"):
            result["wallets"] = {"count": len(wallet_result.get("results") or []),
                                 "errors": len(wallet_result.get("errors") or []),
                                 "results": [{"address": r["address"],
                                              "balance_btc": round((r.get("balance_sats") or 0) / 1e8, 8),
                                              "change_sats": r.get("change_sats")}
                                             for r in wallet_result.get("results") or []]}
    except Exception as exc:  # noqa: BLE001
        result["wallets"] = {"error": str(exc)[:100]}
    return result


def summary(doc, now, status="ok", note=None):
    points = doc.get("points", [])
    last = points[-1] if points else None
    out = {
        "status": status,
        "note": note or doc.get("last_error"),
        "last_ts": last["ts"] if last else None,
        "points": len(points),
        "since_ts": points[0]["ts"] if points else None,
        "coins": [],
        "paper_only": True,
    }
    for symbol in SYMBOLS:
        price = last["prices"].get(symbol) if last else None
        out["coins"].append({
            "symbol": symbol,
            "price": price,
            "h1": change_since(points, symbol, now, 1) if last else None,
            "h24": change_since(points, symbol, now, 24) if last else None,
        })
    return out
