"""قياس مدخلات الخبراء قبل/بعد (19 ديسمبر 2026، المرحلة 4 (أ)).

قبل: كل خبير يقرأ نفس تسعة أرقام ونفس قاعدة الحسم.
بعد: كل خبير يقرأ بلوك يخص مهمته وقاعدة حسم تخص مهمته.

المهم: ده قياس **مدخلات**، لا قياس آراء. الآراء المسجلة في `closed[].opinions`
اتولدت من التعليمات القديمة، فمستحيل نعيد توليدها بالتعليمات الجديدة من غير
نداءات موديل حقيقية. الجزء الثاني من الملف بيقيس الاتفاق بين الخبراء على
الصفقات المسجلة، مقسوماً بنافذتين زمنيتين، عشان يتقاس قبل/بعد حقيقي بعد ما
الفلاج يشتغل حياة كام دورة.

التشغيل:
  python3 app/tools/measure_advisor_facts.py                # مدخلات + اتفاق المسجل
  python3 app/tools/measure_advisor_facts.py --since 2026-12-19
"""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tb import config, data, families, model_advisors  # noqa: E402

ADVISORS = ("crypto_majors", "altcoins", "technical", "fundamental", "macro",
            "trend", "meanrev", "volatility", "risk_expert", "skeptic")


def tokens(text):
    """أرقام النص: مقياس تقاطع البلوكات بين الخبير والآخر."""
    return set(re.findall(r"\d+(?:\.\d+)?", text or ""))


def jaccard(a, b):
    if not a and not b:
        return 1.0
    return len(a & b) / len(a | b)


def input_report(snapshot, state):
    print("## مدخلات الخبراء: قبل/بعد")
    print("")
    blocks = {}
    for advisor in ADVISORS:
        text = model_advisors._advisor_context(snapshot, state, "BTCUSDT", advisor)
        blocks[advisor] = text or ""
    shared = model_advisors._market_snapshot_text(snapshot, "BTCUSDT") or ""
    shared_tokens = tokens(shared)
    distinct = len(set(blocks.values()))
    print("- بلوكات مختلفة بين العشرة: **%d من %d** (قبل: 1 من 10)." % (distinct, len(ADVISORS)))
    pairs = [(a, b) for i, a in enumerate(ADVISORS) for b in ADVISORS[i + 1:]]
    before = 1.0
    after = sum(jaccard(tokens(blocks[a]), tokens(blocks[b])) for a, b in pairs) / len(pairs)
    print("- متوسط تشابه الأرقام بين أي خبيرين: قبل **%.2f**، بعد **%.2f** (1.00 = نفس البلوك حرفياً)."
          % (before, after))
    print("- متوسط تشابه بلوك كل خبير مع البلوك المشترك القديم: **%.2f**."
          % (sum(jaccard(tokens(blocks[a]), shared_tokens) for a in ADVISORS) / len(ADVISORS)))
    print("")
    print("| الخبير | قاعدة الحسم | أول سطر في بلوكه |")
    print("| --- | --- | --- |")
    for advisor in ADVISORS:
        first = (blocks[advisor].splitlines() or [""])
        second = first[1] if len(first) > 1 else ""
        print("| %s | %s | %s |" % (advisor, model_advisors.tie_break(advisor)[:60], second[:70]))
    print("")


def agreement_report(closed, since=None, until=None):
    rows = [trade for trade in closed if trade.get("opinions")
            and (since is None or (trade.get("closed") or "") >= since)
            and (until is None or (trade.get("closed") or "") <= until)]
    if not rows:
        print("لا صفقات في النافذة.")
        return
    total_pairs = agree_pairs = 0
    exact = compared = 0
    family_counts = []
    for trade in rows:
        values = {k: float(v) for k, v in trade["opinions"].items() if abs(float(v)) > 0.05}
        keys = sorted(values)
        for i, a in enumerate(keys):
            for b in keys[i + 1:]:
                total_pairs += 1
                if (values[a] >= 0) == (values[b] >= 0):
                    agree_pairs += 1
                compared += 1
                if abs(values[a] - values[b]) < 0.02:
                    exact += 1
        family_counts.append(len({families.family_of(k) for k in keys}))
    print("- صفقات في النافذة: %d، خبيران أو أكثر: %d" % (len(rows), sum(1 for c in family_counts if c)))
    print("- نفس الاتجاه بين أي خبيرين: **%.1f%%**" % (agree_pairs / total_pairs * 100 if total_pairs else 0))
    print("- آراء متطابقة تماماً (فرق أقل من 0.02): **%.1f%%**" % (exact / compared * 100 if compared else 0))
    print("- متوسط عدد العائلات في الصفقة: **%.2f**" % (sum(family_counts) / len(family_counts)))


def _primary_signal(snapshot, symbol, advisor_id, metrics):
    """الإشارة الأولى في قاعدة حسم الخبير، محسوبة من البلوك اللي هو بيقراه.

    وكيل (proxy) لقارئ يتبع قاعدته حرفياً: مقياس واحد لكل خبير، هو أول مقياس في
    TIE_BREAK. مش قياس لسلوك الموديل — ده قياس لتباعد **المعلومات** اللي كل خبير
    بيشوفها. الخبراء اللي قاعدتهم بتقول «مالكش اتجاه» (volatility/risk/skeptic)
    بيرجعوا 0 ويُستبعدوا من حساب الاتفاق.
    """
    r5, r20, r60 = metrics.get("r5"), metrics.get("r20"), metrics.get("r60")
    sma20 = metrics.get("sma20")
    price = metrics.get("price")
    if advisor_id == "trend":
        if r20 is not None and r60 is not None and (r20 >= 0) != (r60 >= 0):
            return (1 if r60 > 0 else -1)
        return None if r20 is None else (1 if r20 >= 0 else -1)
    if advisor_id == "meanrev":
        z = metrics.get("z")
        return None if z is None else (-1 if z >= 0 else 1)
    if advisor_id == "technical":
        return None if not sma20 else (1 if price >= sma20 else -1)
    if advisor_id == "fundamental":
        ratio = metrics.get("volume_ratio")
        if r20 is None or ratio is None or ratio < 1.0:
            return 0
        return 1 if r20 >= 0 else -1
    if advisor_id == "altcoins":
        ratio = metrics.get("volume_ratio")
        if r20 is None or ratio is None or ratio < 1.0:
            return 0
        return 1 if r20 >= 0 else -1
    if advisor_id == "crypto_majors":
        btc = metrics.get("btc_r20")
        return None if btc is None else (1 if btc >= 0 else -1)
    if advisor_id == "macro":
        breadth = metrics.get("breadth")
        return None if breadth is None else (1 if breadth >= 0.5 else -1)
    return 0


def metrics_for(snapshot, symbol, btc_r20, breadth):
    entry, closes, volumes = model_advisors._series(snapshot, symbol)
    if len(closes) < 25:
        return None
    sma20 = model_advisors.advisors.sma(closes, 20)
    spread = model_advisors._stdev(closes[-20:])
    known = [float(v) for v in volumes if v]
    ratio = (known[-1] / (sum(known[-10:]) / 10)) if len(known) >= 10 and sum(known[-10:]) else None
    return {
        "price": closes[-1],
        "sma20": sma20,
        "r5": model_advisors.advisors.pct_change(closes, 5),
        "r20": model_advisors.advisors.pct_change(closes, 20),
        "r60": model_advisors.advisors.pct_change(closes, 60),
        "z": ((closes[-1] - sma20) / spread) if sma20 and spread else None,
        "volume_ratio": ratio,
        "btc_r20": btc_r20,
        "breadth": breadth,
    }


def signal_report(snapshot, state):
    print("## تباعد الإشارات: القاعدة الموحدة القديمة مقابل قاعدة كل خبير")
    print("")
    _entry, btc_closes, _v = model_advisors._series(snapshot, "BTCUSDT")
    btc_r20 = model_advisors.advisors.pct_change(btc_closes, 20) if len(btc_closes) > 20 else None
    breadth, _median, _n = model_advisors._breadth(snapshot)
    directional = ("trend", "meanrev", "technical", "fundamental", "crypto_majors", "altcoins", "macro")
    symbols = sorted((snapshot or {}).get("symbols", {}))
    old_agree = old_pairs = new_agree = new_pairs = 0
    diverged = {advisor: 0 for advisor in directional}
    counted = 0
    for symbol in symbols:
        metrics = metrics_for(snapshot, symbol, btc_r20, breadth)
        if not metrics:
            continue
        counted += 1
        old = None if metrics["r20"] is None else (1 if metrics["r20"] >= 0 else -1)
        new = {advisor: _primary_signal(snapshot, symbol, advisor, metrics) for advisor in directional}
        for advisor, value in new.items():
            if value is not None and old is not None and value != old:
                diverged[advisor] += 1
        for i, a in enumerate(directional):
            for b in directional[i + 1:]:
                if old is None or new[a] is None or new[b] is None:
                    continue
                old_pairs += 1
                old_agree += 1 if old == old else 0
                new_pairs += 1
                new_agree += 1 if new[a] == new[b] else 0
    print("- رموز اتقاست: %d" % counted)
    print("- الاتفاق بين أي خبيرين بالقاعدة الموحدة القديمة: **100%%** (كلهم بيقروا نفس المقياس بالبناء) من %d زوج." % old_pairs)
    print("- الاتفاق بين أي خبيرين بأول مقياس في قاعدة كل خبير: **%.1f%%** من %d زوج."
          % (new_agree / new_pairs * 100 if new_pairs else 0, new_pairs))
    print("")
    print("| الخبير | رموز إشارته اختلفت عن القاعدة الموحدة |")
    print("| --- | --- |")
    for advisor in directional:
        print("| %s | %d من %d |" % (advisor, diverged[advisor], counted))
    print("")


def decision_report(snapshot, state):
    """أثر تغيير المدخلات على القرارات: محاكاة قارئ ميكانيكي، مش الموديل.

    لكل خبير: الدرجة = إشارته الأولى × ثقة ثابتة. نشغّل المجلس مرتين على نفس
    الرموز: مرة بالقاعدة الموحدة القديمة (كل الخبراء = توقيع عائد 20 يوماً)،
    ومرة بقاعدة كل خبير. الفرق بينهما هو أثر **المدخلات** وحده، مش أثر الموديل.
    """
    from tb import broker, panel

    _entry, btc_closes, _v = model_advisors._series(snapshot, "BTCUSDT")
    btc_r20 = model_advisors.advisors.pct_change(btc_closes, 20) if len(btc_closes) > 20 else None
    breadth, _median, _n = model_advisors._breadth(snapshot)
    directional = ("trend", "meanrev", "technical", "fundamental", "crypto_majors", "altcoins", "macro")
    old_opinions, new_opinions = {}, {}
    for symbol in sorted((snapshot or {}).get("symbols", {})):
        metrics = metrics_for(snapshot, symbol, btc_r20, breadth)
        if not metrics:
            continue
        old_sign = None if metrics["r20"] is None else (1 if metrics["r20"] >= 0 else -1)
        for advisor in directional:
            new_sign = _primary_signal(snapshot, symbol, advisor, metrics)
            old_opinions.setdefault(advisor, []).append(
                model_advisors.advisors.Opinion(advisor, symbol, (old_sign or 0) * 0.6, 0.7, ""))
            new_opinions.setdefault(advisor, []).append(
                model_advisors.advisors.Opinion(advisor, symbol, (new_sign or 0) * 0.6, 0.7, ""))

    def run(opinions):
        book = broker.new_state("2026-12-01")
        decisions = panel.decide(snapshot, book, opinions, "2026-12-19")
        return {d.symbol: d for d in decisions}

    before = run(old_opinions)
    after = run(new_opinions)
    common = sorted(set(before) & set(after))
    changed = [symbol for symbol in common if before[symbol].action != after[symbol].action]
    mean_before = sum(abs(before[s].net_score) for s in common) / len(common) if common else 0.0
    mean_after = sum(abs(after[s].net_score) for s in common) / len(common) if common else 0.0
    entries_before = sum(1 for s in common if before[s].action in ("BUY", "SELL"))
    entries_after = sum(1 for s in common if after[s].action in ("BUY", "SELL"))

    print("## أثر المدخلات على القرارات (محاكاة قارئ ميكانيكي)")
    print("")
    print("| المقياس | القاعدة الموحدة القديمة | قاعدة كل خبير |")
    print("| --- | --- | --- |")
    print("| رموز اتخذت قرار دخول | %d من %d | %d من %d |" % (entries_before, len(common), entries_after, len(common)))
    print("| متوسط |الدرجة| | %.3f | %.3f |" % (mean_before, mean_after))
    print("")
    print("- قرارات اتغيرت: **%d من %d**%s" % (
        len(changed), len(common),
        (" — " + "، ".join("%s (%s→%s)" % (s, before[s].action, after[s].action) for s in changed[:10])) if changed else ""))
    print("")


def main():
    since = None
    until = None
    snapshot_path = None
    args = sys.argv[1:]
    for index, arg in enumerate(args):
        if arg == "--since":
            since = args[index + 1]
        elif arg == "--until":
            until = args[index + 1]
        elif arg == "--snapshot":
            snapshot_path = args[index + 1]
    if snapshot_path:
        snapshot = json.loads(Path(snapshot_path).read_text(encoding="utf-8"))
    else:
        snapshot = data.sample_snapshot(data.sample_length() - 1)
    state = json.loads((ROOT.parent / "state" / "live.json").read_text(encoding="utf-8"))
    print("# مدخلات الخبراء وقواعد الحسم — قياس قبل/بعد (المرحلة 4 (أ))")
    print("")
    print("> الرموز من %s. القياس ده على **المدخلات والإشارة الأولى**، مش على آراء الموديل:"
          " الآراء المسجلة اتولدت من التعليمات القديمة، وتوليد آراء جديدة محتاج نداءات موديل حقيقية." %
          (snapshot_path or "بيانات العينة"))
    print("")
    input_report(snapshot, state)
    signal_report(snapshot, state)
    decision_report(snapshot, state)
    print("## اتفاق الخبراء على الصفقات المسجلة%s"
          % ((" من %s" % since) if since else ""))
    print("")
    agreement_report(state.get("closed") or [], since, until)
    return 0


if __name__ == "__main__":
    sys.exit(main())
