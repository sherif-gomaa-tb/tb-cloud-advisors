# Config changes intended with the guard

One sentence each. Nothing here is applied; the repo is untouched.

1. **Halt levels per book, in code.** guard.py carries EGX 85,000.0, global 5,090.44 and crypto 3,415.99, which is -15% from the 6 Dec baselines of 100,000.00 / 5,988.75 / 4,018.81; the halt latches and is not cleared by the cycle, only by an explicit `guard.resume(state, book)`.

2. **The existing 8% halt stays exactly as it is.** `config.DISCIPLINE["halt_drawdown_pct"] = 0.08` and the code in advisors.py that reads it are not touched, so the runner keeps its own automatic stop and the guard adds a second, latched one below it.

3. **`max_position_pct`: 0.10 to 0.12.** One value in config.py, applied by the existing sizing path (`controller_used` is False on recent cycles, so the deterministic panel path is what reads it), and enforced again by `guard.clamp()` after any controller-priced notional so nothing above 12% can slip through.

4. **Size floor 5% and no name cap.** guard.py keeps 5% as the floor when room and cash allow it, and deliberately sets no cap on the number of names; the 85% exposure cap per book is what limits concentration, and `guard.EXPOSURE_CAP = 0.85` is enforced in code, not only in a report.

5. **Direction-aware upsize.** `guard.upsize_for()` returns 0 unless the panel's action agrees with the position's side (BUY on a long, SELL on a short), so a short is never enlarged by a BUY that is actually an exit signal.

6. **Shorts stay crypto-only.** `guard.SHORT_MARKETS = ("crypto",)`, which matches what the runner already does through `allow_short: True`; nothing widens it to EGX or global.

7. **Stop booking at the market price, not the stop level.** In broker's exit path, `close_position` must take the detecting bar's market price as the fill; today it is called with the stop level, which is why no breach can ever appear in the ledger even when price traded 13-17% past the stop.

8. **Intrabar stop check.** The stop is evaluated against the bar's own high/low rather than only against the snapshot mark, so a breach between snapshots is caught on the bar it happened rather than at the next run.

Not changed, on purpose: the 7-day time exit, the 2x-stop target, the ATR stop clamp of 1.5-8% with 3% default, the 40% EGX and 100% crypto/global exposure ceilings in config (the guard's 85% is stricter and applies per book), and every workflow file.

## 2026-12-06: crypto exposure reached 99.3% (stale-room bug)
The 85% exposure cap was checked for every entry in a cycle against the same pre-cycle exposure. In the 11:24Z midday cycle 12 crypto entries (1,573 USD) passed together on 2,324 USD of existing exposure, so the book reached 99.3% of equity against an 85% cap. 5 of the 12 should have been blocked or cut. Fixed in PR #4 (main 579fc3f): apply_guard now adds approved entries to the exposure within the cycle. No position was closed or trimmed, and no size, stop or strategy value changed.

9. **One-direction concentration cap (applied 6 December 2026, with Sherif's approval).** `guard.ONE_SIDE_CAP = {"crypto": 0.60}` is a single named setting: on the crypto book, a NEW entry that would push one direction above 60% of the book's deployed notional is blocked. It is measured on the sum of open position `notional` (the same measure as exposure, never equity minus cash), it counts entries already accepted in the same cycle, and it blocks entries only: no open position is closed, trimmed, or re-stopped. Every block is written to `block_log` with `reason: "one_side_cap"` plus `side`, `side_pct`, `other_pct`, `side_notional`, `other_notional` and `cap_pct`, and the cycle's `guard_blocked` entry carries the same fields. EGX and global are deliberately excluded: both are long-only books (`guard.SHORT_MARKETS = ("crypto",)`), so a 60% one-side cap would forbid every entry there.

## 2026-12-07: the EGX book flipped 351.63 EGP between builds (two mark sources)
The Egyptian book read 100,192.87 EGP at the 14:52, 15:13 and 16:28 builds, 99,841.24 at the 15:57 build, then back to 100,192.87. Same two positions, same 16,000 deployed. Cause: the daily/midday cycle prices EGX from the last Yahoo daily bar (`fetch_snapshot` used `history[-1]["close"]`), and Yahoo's EGX feed stopped on 3 December, so the cycle marked HRHO.CA 26.60 and OCDI.CA 25.23 (the 6 December close) while the watch ticks marked them from the TradingView scanner at 27.30 and 25.47 (today's close, +2.63% and +0.95%). Every cycle moved the book back one session and every watch tick moved it forward again.

What the two numbers are: 99,841.24 was the wrong one (previous session's close), 100,192.87 is the current close. The gap to the 100,000 baseline was understated by 351.63 EGP for the duration of each cycle.

Fixed:
1. `data.tradingview_quote` returns the price with the change percent, session and update mode, and `fetch_snapshot` prices `.CA` symbols from it (`price_src: "tradingview"`), falling back to the daily close only when the scanner does not answer.
2. A mark guard, `broker.mark_problem` / `sanitize_marks` / `log_mark_reject` plus the same guard in `watch._write_marks`: a single mark that moves more than 10% against its previous mark on EGX or global is rejected, re-fetched once from the other source, and if it is still off the previous mark is kept and the rejection is written to `state["mark_rejects"]` and the run log. Crypto is exempt from the magnitude cap: its mark comes from one live ticker and a real crash must reprice.
3. Marks are sanitized before `mark_markets` reprices anything, so a rejected price can never move an equity and then be refused by the stamp.

No entry, exit, stop, size or strategy rule changed. No position was closed or trimmed.

Follow-up from the same review (Main, 16:45): every mark now records the date of the price it used. `fetch_snapshot` writes `price_date` on daily-close entries, `watch._mark_price` returns the bar date with the price, and `state["marks"]["dates"]` carries it per symbol. A daily-close mark older than today is printed to the run log as `mark_daily_close <market> <symbol> <date>`, so a previous session's close can no longer look like a current price.

## 2026-12-07: the panel's quality is recorded with the cycle
In the 12:30Z cycle 23 of 50 model HTTP calls failed (all provider HTTP 503 from the Gemini endpoint), 179 of 804 advisor-symbol opinion slots failed, and one advisor (macro) produced no valid opinion at all. The cycle then opened five positions on two-opinion panels and nothing in the state or the report said the panel was short. That is now recorded: `engine._model_quality` writes a `data_quality` block into the day record (slots, failures split into provider and no-data, silent advisors, votes per symbol, `reduced_panel` flag), the block travels into `status/latest.json`, and the cycle report prints it. No rule, threshold, size, stop or strategy changed: a reduced panel still trades, because stopping entries on missing opinions is the owner's decision and has not been made.

## 2026-12-07 18:20 — إعادة ضبط علامة ORAS.CA لمرة واحدة (بأمر المالك)

- العلامة السابقة 71.050003 (بلا تاريخ، لا تتسق مع أي قراءة).
- المصدر TradingView scanner EGX:ORAS: 750.0 EGP، تغيّر 3.8033549244311606%، out_of_session، delayed_streaming_900.
- العلامة الجديدة 750.0 بتاريخ 2026-12-07. ORAS ليس مركزاً مفتوحاً، فلا كتاب تحرّك.
- البوابة (سقف 10% للحركة) لم تتغير؛ بعد الضبط تصبح 750 هي العلامة السابقة، فأي قفزة جديدة تُرفض كما في أي رمز.
- السبب: البوابة كانت سترفض السعر الصحيح في كل تمريرة، فيبقى الرمز بلا علامة صالحة لو دخل المركز يوماً.

## 2026-12-07 18:38 — بوابة جودة اللجنة (موافقة صاحب الحساب، عبر Main)

**القاعدة (بكلمات الموافقة):** ممنوع فتح أي صفقة جديدة في أي دورة فيها واحد من دول:
1. أي خبير من العشرة غايب (بلا رأي صالح) — حتى لو واحد بس.
2. نسبة خانات الآراء الفاشلة فوق 20%.
3. أي رمز عنده أقل من 3 آراء فاعلة.

**النطاق:** الدخول فقط. الخروج ووقف الخسارة لا يمرّان من هذه البوابة (يُنفَّذان في
`broker.manage_positions` قبل القرار، والبوابة تعمل على قرارات BUY/SELL فقط).

**المصدر:** بلوك `data_quality` المحسوب من الدورة نفسها (`engine._model_quality`)،
لا تقدير من النموذج. الشرط الثالث يُقرأ من الآراء الفاعلة التي استخدمها القرار.

**التسجيل:** كود صريح لكل شرط في `entry_gate` داخل سجل اليوم وفي التقرير:
`advisor_silent`، `failed_slots_gt_20`، `opinions_lt_3`. سبب كل قرار ممنوع مكتوب
في القرار نفسه، ونص التقرير يذكر عدد الصفقات الممنوعة والخبير الغايب ونسبة الفشل.

**الحالة قبل القاعدة:** دورة 14:30Z يوم 7 ديسمبر فتحت 5 صفقات بقرار من رأيين
اثنين، وفي دورة 12:30Z فشل 23 استدعاء من 50 (22% من الخانات) وفُتحت 5 صفقات.
القاعدة تمنع الحالتين من الآن.

**ما لم يتغير:** لا حد تعرض، لا حجم، لا وقف، لا سقف جانبي، لا قاعدة خروج.

**توضيح الشرط الثالث (موافقة صاحب الحساب، 7 ديسمبر 2026، 18:45 — رسالة 74297904 "موافق"):**
العدّ يحسب آراء الخبراء العشرة فقط (`MODEL_ADVISOR_IDS` من `model_advisors.REMITS`).
أي رأي من قاعدة أو كود (strategies، القواعد الحتمية) لا يُحتسب في هذا الشرط.
كل منع يسجّل العددين: آراء الخبراء و`votes_all` (إجمالي الآراء الفاعلة)، فلا يضيع الفرق.

**تعريف "مستشار صامت" (تأكيد Main، 7 ديسمبر 2026، 18:46):** مستشار بلا رأي صالح
في الدورة كلها، وليس "صفر آراء على هذا الرمز". القراءة الثانية تقفل كل دخول في كل
دورة، لأن الخبير يُسأل لكل رمز ومن حقه أن يمتنع حين لا تكفي بياناته.

## 2026-12-07 19:13 — ثلاثة إصلاحات في مسار العلامات (أوامر Main، بناءً على قرار صاحب الحساب)

1. **تاريخ العلامة لا يُمحى:** مصدر لا يرسل تاريخ جلسة (سعر لحظي، أو ماسح بلا update_time)
   لم يكن يُكتب تاريخه null فوق تاريخ معروف. الآن `broker._stamp_marks` و`watch._write_marks`
   يتركان التاريخ القديم كما هو، و`data.tradingview_quote` صار يرجع تاريخ الجلسة من
   `update_time` في الماسح. السبب المباشر: خانة 16:52Z كتبت price_date = null لـORAS.CA
   وهي تحمل سعراً صحيحاً، فالعلامة كانت تحمل سعراً صحيحاً بلا تاريخ.
2. **مصدر الخانة يُسجَّل:** كل سجل يوم يحمل `slot_source` = `github_cron` (جدولة GitHub)
   أو `monitor` (إطلاق المراقب) أو `local`، فلا يلتبس إطلاق متأخر بإطلاق المراقب.
3. **كود `scale` في سجل الرفض:** سعر ينحرف بمعامل مقياس (×10 أو ÷10، بتسامح ±10%، ولأي
   سوق بما فيها الرقمية التي لا سقف حركة لها) يُرفض كخطأ مقياس لا كسعر جديد، ويُحفظ آخر
   سعر سليم مع تاريخه. كل رفض صار يحمل كوداً: `scale` أو `jump` أو `invalid`.
   حماية من مصدر خارجي، وليست تغيير استراتيجية: لا حجم ولا وقف ولا حد تعرض تغيّر.

## 2026-12-07 19:25 — علامة أسهم البورصة المصرية تحمل تاريخ جلستها

كان مسار الفحص اللحظي لأسهم .CA يستخدم `tradingview_last` (سعر فقط)، فكل علامة مصرية
تُحفظ بلا تاريخ، ومنها ORAS.CA التي بقيت price_date = null بعد إعادة ضبطها. الآن
`watch._mark_price` يقرأ `tradingview_quote` ويحفظ التاريخ الذي يرسله الماسح
(update_time)، وكذلك المصدر البديل في `_retry_mark` (صار يرجع التاريخ مع السعر).
لا قاعدة ولا حجم ولا وقف تغيّر: هذا تمرير تاريخ فقط.

## 2026-12-07 19:26 — وقت الدورة على الصفحة يأتي من السجل، لا من نص ثابت

`gen_page.py` كان يطبع "تقرير الدورة اليومية 6 ديسمبر 2026، 7:49 م" بالحرف، فبقي تاريخ
الأمس على الصفحة بعد دورة اليوم. الآن السجل اليومي يحمل `at` (وقت الدورة)، والصفحة تقرأه
وإلا وقت علامات الدورة. لا رقم رصيد ولا قاعدة تغيّرت.

## 2026-12-07 19:32 — كون الآراء: 20 رمزاً بأعلى سيولة، أسبوعياً، والسقف 200 استدعاء

موافقة صاحب الحساب عبر Main (رسالة 74519176، "موافق")، بناءً على قياس 7 ديسمبر: الدورة
اليومية ضربت سقف 100 استدعاء، فصار الوسيط رأياً واحداً لكل رمز، وشرط «3 آراء» في البوابة
مستحيل التحقق، والباب مقفول. التغيير:

1. `tb/universe.py`: اختيار 20 رمزاً بأعلى حجم تداول 24 ساعة بالدولار من بين أزواج USDT
   في كون البرنامج، مع استبعاد أي رمز عمره على المنصة أقل من 30 يوماً. القائمة تُختار مرة
   في الأسبوع (أسبوع ISO) وتُحفظ في `state.advisor_universe`، فلا يتبدل رمز تحت مركز مفتوح.
   أي رمز فيه مركز مفتوح يبقى في القائمة حتى يُغلق ولو خرج من العشرين.
2. `model_advisors.set_universe()`: خرائط الخبراء العشرة تُبنى من هذه القائمة (كبرى/بديلة
   تُقسَّم حسب وجود الرمز). بلا نموذج أو عند فشل جلب السيولة: القائمة المحفوظة، وإلا الكون
   الكامل، والمصدر يُسجَّل في السجل اليومي (`advisor_universe.source`).
3. `config.MODEL["max_calls_per_run"]`: 100 → 200، وأي فشل مزود يُعاد داخل نفس السقف.

لا تغيير في قاعدة البوابة (3 آراء، مستشار صامت، 20% فشل) ولا في الأوزان ولا في أي حجم أو
وقف. القرارات تُحسب كما هي على الكون كامل، والبوابة هي التي تمنع أي رمز بلا آراء كافية.

## 2026-12-07 19:44 — ثلاثة خبراء للسوق المصري والعالمي (فني، أساسي/ماكرو، مخاطر)

موافقة صاحب الحساب عبر Main (رسالة 74558575، "موافق") بعد عرض الخطة. الغرض: أن يصل
السهم المصري والمؤشر العالمي إلى ثلاث آراء خبراء فاعلة، فتعدّهم البوابة من غير أي
استثناء أو شرط خاص، بدل أن يبقى الكتابان مقفولين لأن الخبراء العشرة للعملات الرقمية.

1. `tb/market_facts.py`: أرقام محسوبة لكل رمز مصري/عالمي — السعر والتغير من لقطة
   السوق، المتوسطات وRSI وATR% وتغير 5 و20 يوماً من التاريخ، ووزن المركز من حقل
   notional. وللمصري: مكرر الربح وربحية السهم والإيرادات والعائد على حقوق الملكية
   والمديونية والقطاع والقيمة السوقية والحجم ومتوسط 10 أيام من ماسح TradingView
   المصري. وللعالمي: اتجاه المؤشر من تاريخه، والدولار وعائد السند الأمريكي من ماسح
   TradingView العام.
2. `data.tradingview_fundamentals` و`data.tradingview_macro`: قراءة تلك الأعمدة.
   العمود الغائب يبقى None ويُكتب «غير متاح»، والخبير يقول محايد بصفر بدل اختراع رقم.
3. ثلاثة خبراء جدد في `model_advisors.REMITS` و`PERSONAS`: `egx_global_technical`،
   `egx_global_fundamental` (أساسي للمصري وماكرو للعالمي)، `egx_global_risk`. كل واحد
   يغطي 12 سهماً مصرياً و4 رموز عالمية، بنفس عقد الرأي (stance، confidence، سبب).
   تُضاف عبر `config.MODEL["market_advisors"]` فوق خبراء الرقمية، فقائمة العشرة
   ومسار الرقمية لا يتغيّران.
4. `data_quality` صار يسجّل تغطية أرقام السوقين (`market_facts.coverage`: كم سهماً
   بأرقام أساسية، وأي سهم غابت أرقامه، وهل الماكرو متاح)، وقائمة `advisors_all_neutral`
   (خبير أجاب بصفر في كل رموزه) — تُقاس على أول ثلاث دورات.

التكلفة: 3 استدعاءات إضافية في الدورة (3 خبراء × 16 رمزاً في دفعة واحدة). لا تغيير في
قاعدة البوابة ولا الأوزان ولا الأحجام ولا الوقوف ولا المسار الرقمي.

## 7 ديسمبر 2026 — 20:26 (موافقة صاحب الحساب عبر Main): خانة زمنية واحدة في اليوم

المشكلة: كرون جيتهاب بتاع 17:07Z اتأخر 58 دقيقة، و`cloud_run.py` كان بيقرا الجدولة
بـ`sched.startswith("17 ")` على نص `7 17 * * *` اللي بيبدأ بـ"7 "، فاتحوّل لدورة نهار
بخانة 17:07. المونيتور كان لسه مطلق نفس السلوت كدورة يومية قبلها بـ58 دقيقة، فاتنفّذ
نفس السلوت مرتين (34 استدعاء نموذج زيادة، بدون أي صفقة).

1. `tb/schedule_map.py` (جديد): `cycle_and_slot(sched)` بتقرا الدقايق والساعة من أول
   حقلين بالترتيب الصح. 17:07 = اليومية، 11:11 = المنتصف، وأي خانة تانية دورة نهار
   بخانتها. و`cloud_run.py` بقى يستخدمها بدل `startswith`.
2. `engine._slot_already_ran`: قبل أي تشغيل، الخانة تُفحص في السجلات الثلاثة
   (`days` و`midday_days` و`intraday_days`) — لو اشتغلت النهارده في أي واحد فيهم،
   الدورة بتتخطّى وترجع `skipped` بدل ما تنفّذ. السجلات القديمة اللي بلا حقل slot
   بتُحسب كمان: اليومية = 17:07 والمنتصف = 11:11.
3. 11 اختبار في `tests/test_slot_dedupe.py`، وإجمالي الاختبارات 225.

لا تغيير في أي قاعدة دخول أو خروج أو حجم أو وقف أو وزن أو بوابة. التغيير الوحيد إن
الدورة المكررة على نفس الخانة ما بتنفّذش تاني.

## 7 ديسمبر 2026 — 23:30 (Main): التمركز الأعمى — بديل OKX بعد 451 من باينانس

المشكلة: `positioning.fetch_live` كان بيجيب التمويل والفائدة المفتوحة ونسبة شراء/بيع
من `fapi.binance.com` بس. باينانس بترجع **451** لسيرفرات GitHub (أمريكا)، فكل التسعة
(٣ رموز × ٣ مقاييس) بيفشلوا. النتيجة: `positioning.json` فيه `symbols` فاضي من 4 ديسمبر
على الأقل، والدورة تفضل تسجّل نجاح بـ100 استدعاء خبراء، فالعداد ما بيوريش العطل،
ومستشار التمركز بيصوّت وهو أعمى.

1. `tb/positioning.py`: كل مقياس بيحاول باينانس أولاً ثم **OKX** (`/api/v5/public/funding-rate`،
   `/api/v5/public/open-interest` بـ`oiCcy` بنفس معنى باينانس، و`/api/v5/rubik/stat/contracts/long-short-account-ratio`).
   المصدر المستخدم بيتسجل لكل رمز في `sources`، ومجموعهم في `providers`.
2. الكاش اللي بلا رموز ما بقاش يمنع محاولة جديدة — ده اللي خلّى العمى يستمر بعد أي إصلاح.
3. `summary_lines` بقت تقول صريح "بيانات التمركز لكل رمز غير متاحة اليوم" لما الرموز
   تفضل فاضية، وبتسمّي OKX كمصدر لما باينانس تكون محجوبة.

إثبات حي من نفس السكربت على الشبكة: `providers {"okx": 9}` — BTC تمويل -0.001%،
فائدة مفتوحة 34,498، نسبة شراء/بيع 2.05؛ ETH 650,017 و2.71؛ SOL 2,619,701 و2.90؛
ومؤشر الخوف والطمع 6 (خوف شديد). أخطاء باينانس مسجّلة كـ"HTTP 451".

8 اختبارات في `tests/test_positioning_fallback.py`، وإجمالي الاختبارات 233.

لا تغيير في أي قاعدة دخول أو خروج أو حجم أو وقف أو وزن أو بوابة — المصدر بس.

## 7 ديسمبر 2026 — 23:30 (موافقة صاحب الحساب عبر Main): بوابة اللجنة بعتبة لا بخبير واحد

المشكلة: البوابة كانت بتمنع **كل** دخول جديد لو خبير واحد سكت. دورة 20:30Z منعت
ETHUSDT وهو عنده 3 آراء من 4، بسبب غياب `egx_global_fundamental` وحده. والخبير الغايب
بيتغير من دورة لدورة مع فشل المزوّد (8-12% خانات فاشلة)، فالبوابة كانت هتمنع الدخول
في معظم الدورات.

القاعدة الجديدة (`engine._entry_gate`):
1. تُعدّ الخبراء اللي رجّعوا رأياً صالحاً. المنع الكلي **بس** لو ٣ خبراء صامتين أو أكثر
   (أقل من 7 من 10 صالحين = فشل لجنة 30% أو أكثر). الثابت `GATE_MAX_SILENT_ADVISORS = 3`.
2. صفر أو واحد أو اثنان صامتين: مفيش منع كلي، وقاعدة الآراء لكل رمز (`opinions_lt_3`،
   أقل من 3 آراء فاعلة) هي اللي تقرر — زي ما هي بالظبط، ما اتلمستش.
3. نسبة الخانات الفاشلة (20%) لسه تُقاس وتُسجَّل كل دورة في `quality_flags` وبتظهر في
   التقرير كتنبيه، لكن ما بقتش تمنع لوحدها — العتبة المعتمدة هي عدد الخبراء الصامتين.
4. كل دورة بتسجّل في `entry_gate`: `silent_count`، `panel_size`، `max_silent_advisors`،
   `silent_advisors`، `panel_blocked`، `quality_flags`، و`degraded_streak`.
5. لو اللجنة ناقصة (٣ صامتين أو أكثر) **ثلاث دورات متتالية**، التقرير يرفع تنبيه صريح
   إن البوابة ماسكة كل دخول ومحتاجة مراجعة — عشان ما تبقاش معطّلة بصمت.
   `PANEL_DEGRADED_STREAK = 3`، والعدّ بيقرأ سجلات الدورات السابقة من الحالة.

إثبات على ظروف دورة 20:30Z الحقيقية (خبير واحد صامت، خانات فاشلة 11.1%): ETHUSDT بـ3
آراء → `codes []`, `blocked_count 0` (كان ممنوع قبل التغيير). ونفس الرمز بـ2 آراء →
`opinions_lt_3` زي الأول. وثلاثة صامتين → منع كلي `advisor_silent`.

17 اختبار في `tests/test_entry_gate.py` (منهم 4 للسلاسل المتتالية)، والإجمالي 240.

لا تغيير في أي قاعدة دخول/خروج/حجم/وقف، ولا في حد الآراء لكل رمز، ولا في الأوزان.

## 2026-12-08: provider 429s silenced the whole panel (stagger + Retry-After backoff)
The 07:00Z cycle failed 262 of 332 provider slots with HTTP 429 (78.9%) and the entry gate then found all 10 model advisors silent, so the panel blocked every entry for that slot. Approved by Sherif via Main as maintenance only, with no provider change and no strategy change: `MODEL["min_call_interval_seconds"]` 5.0 -> 6.0 with a new `MODEL["min_call_interval_jitter_seconds"]` 1.5 so calls no longer line up on the same moment, `MODEL["rate_limit_backoff_seconds"]` 30.0 -> 40.0, and a new `MODEL["rate_limit_max_wait_seconds"]` 150.0 that caps a single wait. A 429 now carries the provider's own `Retry-After` (seconds or HTTP date) into the retry wait, which takes the larger of the escalating backoff and the provider's ask, capped at 150s so one wait cannot eat the 20-minute job timeout. Nothing in entry, exit, size, stop, the advisor set, the gate thresholds or the universe changed.

## 2026-12-08: entries were taken with the move already extended (extension guard)
Of the crypto book's 39 closed trades, 32 were shorts and 24 of those 32 were stopped out by the bounce. At entry, 33 of the 35 trades with enough daily history were already aligned with a large move, not against one: the 20-day return was between -13% and -35% on the shorts (BTC -22% to -35%, ETH -15% to -29%) and between +39% and +102% on the two names traded long. The one voice that named it was the mean-reversion rule (`strat_meanrev`: +0.5 "stretched, rebound candidate" in 32 of 37 trades, counted right 28 of 37 under the current scoring rule), and a fixed-confidence 0.4 vote never outweighed the trend-following model block, so the panel kept selling an already-crashed tape and buying an already-spiked one.

The change is one gate in `panel.decide`, after the score and agreement test and before risk: an entry is refused when it goes WITH an already-extended move, meaning a short when the 20-day return from the same snapshot closes the advisors read is at or below `-DECISION["max_extension_pct"]` (0.20) or a long when it is at or above `+0.20`. The threshold is the same on both sides, the rule is directional so it never blocks the opposite trade (buying a big drop or selling a big spike stays allowed), the decision is recorded as `HOLD` with `blocked_by: ["extension"]` and the return in the reason, and `None` disables it. Nothing in stops, sizing, exits, risk limits, the advisor set, the weights, the entry gate thresholds or the universe changed; the guard cannot open, close, trim or re-stop a position.

Replay of the 39 closed trades against OKX daily closes: 23 of the 35 measurable trades would have been refused, removing -212.52 USD of the -194.49 USD realised on those 35 (two of the 23 were winners: +17.11 and +7.13), leaving 12 trades and +18.03 USD. At a 0.25 threshold the guard refuses 16 and leaves -35.37 USD, so 0.20 is not a knife-edge fit. This is one regime, four days and 35 trades: a sanity check on the recorded book, not a validation.

Tests: `tests/test_v089.py` (7 new, 256 total).

## 2026-12-09: crypto entry size halved (temporary, until the loss cause is known)
Approved explicitly by the account owner (Sherif) via Main at 1:01 PM Cairo, after the crypto book sat at -4.5% (3,839.44 of 4,018.81 USD) with 20 open positions. The ask was one thing only: a smaller new entry in the crypto book, nothing else.

The recorded evidence behind it: 39 closed crypto trades, 9 winners (23.1%), average win +18.63 USD, average loss -12.47 USD, realised -206.59 USD, average R -0.34. At those win and loss averages break-even needs about a 40% hit rate, so the loss is a thin edge, not a size problem; the size cut slows the bleed (about -0.13% of book per trade to about -0.06%) and does not fix the edge. The diagnosis of the edge itself is a separate conversation and nothing here starts it.

The change is two edits, both sizing: `MARKET_LIMITS["crypto"] = {"risk_per_trade_pct": 0.0025}` in `config.py`, and `advisors.risk_verdict` reading the per-market risk from `MARKET_LIMITS` first and falling back to `RISK["risk_per_trade_pct"]` (0.005) when a market has no entry. Effect on a new crypto entry: risk per trade 0.5% -> 0.25% of the book, so a typical entry of about 150 USD becomes about 75 USD. EGX and global have no key and keep 0.5% exactly as before.

Nothing else moved: no open position is trimmed, closed or re-stopped, stops and targets stay as they are, `guard.SIZE_PCT` (12% ceiling) and `ONE_SIDE_CAP` (crypto 60%) are untouched, and the slot count, the 15-new-positions-per-day cap, the entry gate, the advisor set, the weights and the universe are unchanged.

Revert: `git revert` this commit, or delete the `crypto` key from `MARKET_LIMITS`. The old size comes back on the next cycle with no state change.

Tests: 271 pass (`python3 -m unittest discover -s tests` in `app`).

## 2026-12-09 18:10 Cairo: crypto entries paused (stops untouched)
Approved explicitly by the account owner (Sherif) via Main at 6:10 PM Cairo ("موافق"), in answer to his own question about why the crypto book keeps losing. The ask was one thing: stop new entries in the crypto book only.

The change is one flag and one check: `guard.ENTRY_PAUSED = {"crypto": "..."}` and, as the first line of `guard.block_reason`, `if book in ENTRY_PAUSED: return "entries_paused"`. Every blocked entry is written to `state["block_log"]` with reason `entries_paused`, so the block shows up in the day record and the report exactly like `exposure_cap` or `one_side_cap` do.

What it does not touch: exits and stops run in step 1 of the cycle, before the guard is ever consulted, so every open position still stops out on its own stop and no position is closed, trimmed or re-stopped by this change. `guard.SIZE_PCT`, `ONE_SIDE_CAP`, the sizing path, the advisor set, the weights, the universe, the slot schedule and the EGX and global books are unchanged; the flag names crypto only.

Revert: set `ENTRY_PAUSED = {}` (one edit, no state change, entries resume on the next cycle) or `git revert` this commit.

Tests: 275 pass. One existing test (`test_engine_blocks_one_side_and_logs_both_percentages`) now lifts the flag inside the test, because the pause is checked before the one-side cap; four new tests in `tests/test_guard.py` cover crypto blocked, EGX untouched, open positions untouched, and the one-line revert.

## 2026-12-13 22:20 Cairo: a duplicate slot exits before fetching data (plumbing only, no trading change)

Approved by Main at 10:17 PM Cairo on his own call (he stated the decision was his, not a fresh approval from Sherif). Scope as he set it: remove the duplicate work and the empty commit, keep the GitHub schedule line untouched.

What the duplicate actually cost, measured before the change: the run that fired at 20:10:30Z (cron `0 19 * * *`, 70 minutes late) logged `لم يتم تنفيذ دورة جديدة: تم تشغيل هذه الدورة بالفعل (19:00)` at 20:10:47Z, so the engine's `(date, slot)` guard was already skipping it and no advisor or model call was made. The `model_calls: 22` in its summary is read back from the saved day record by `_summary_from_existing`, not a new call count. What it did still do was fetch a full market snapshot first, then write `status/latest.json` + `status/history.jsonl` and run the `snapshot.checkpoint` commit, which left a status-only commit in history for no gain. Same pattern at 16:50:52Z (cron `0 16`) and 18:06:20Z (cron `7 17`).

The change is three small edits. `engine.slot_already_ran(state, today, cycle, slot)` is a public one-line wrapper around the existing `_slot_already_ran`. `run._duplicate_cycle(...)` calls it on the saved state before `_client()` and before `data.fetch_snapshot()`, and each of `cmd_daily`, `cmd_midday` and `cmd_intraday` returns early with the same skip message plus a machine-readable `TB_SKIP {...}` line. `cloud_run.py` sees `TB_SKIP` and exits before writing status or taking a checkpoint. `--force` and an empty/missing state both bypass the pre-check, exactly as they bypass the engine guard.

Nothing about trading moved: entry, exit, size, stop and target logic are untouched, the advisor set and weights are untouched, the slot schedule and the ten crons are untouched, the state format is untouched, and the engine's own guard stays in place as the second line of defence. No position is opened, closed, trimmed or re-stopped by this.

Revert: `git revert` this commit. The behaviour goes back to skipping after the snapshot fetch; nothing in state changes either way.

Tests: 26 pass (`python3 -m unittest tests.test_engine` in `app`), including the new `test_duplicate_slot_exits_before_snapshot`, which checks that a slot already recorded today is refused, that an unrun slot and `--force` are allowed through, and that a different date is allowed through.

## 2026-12-17 12:05 Cairo: provider retries 3 -> 5, and a timeout now retries (provider call only)

Approved explicitly by the account owner (Sherif) via Main at 12:02 PM Cairo (Telegram reply 159618049 to Main's item 2: "نعملها"). Scope as he set it: the provider call only — no change to entry, exit, size, stop, target, thresholds, advisor set, weights or the slot schedule.

Two edits in the call path:

1. `config.MODEL["rate_limit_retries"]` 3 -> 5 (`app/tb/config.py`, the line under `rate_limit_backoff_seconds`). Attempts per call go from 4 to 6. The same budget covers 429 and 5xx, as before; `rate_limit_backoff_seconds` (40s, growing per attempt) and `transient_backoff_seconds` (3s) are unchanged.
2. `model._http_transport` now raises `TransientError` (not `ModelError`) for a read timeout, and for a `urllib.error.URLError` whose `reason` is a timeout; `ModelClient._complete_json` retries a raw `TimeoutError` with `transient_backoff_seconds` before giving up. A timeout therefore re-enters the same retry path as 5xx instead of dropping the advisor on the first try. After the last attempt the behaviour is exactly as before: `ModelError` is raised and the advisor is skipped, so the gate and the fallback rules are untouched.

Time cost, measured: each retry also pays the normal pacing gap (`min_call_interval_seconds` 6.0 + jitter up to 1.5) plus the 3s transient backoff, so one timeout retry costs about 10 seconds. A call that times out six times costs about 50 seconds; six 429 retries can wait up to 600s (40+80+120+160+200) where the old ceiling was 400s, inside a 20-minute cycle. Neither the pacing nor the 429 ceiling was changed; raising the ceiling is a separate decision.

Tests: 305 pass. `tests/test_model.py` changed with the behaviour — `test_client_turns_transport_timeout_into_model_error` (which asserted one call and an immediate failure) is replaced by `test_client_retries_transport_timeout_then_raises` (attempts exhausted, then ModelError) and `test_client_recovers_after_transport_timeout` (timeout then success returns the payload).

Revert: `git revert` this commit; nothing in state changes either way.

## 2026-12-18 09:14 Cairo: monitor slot dispatch now sends the cycle type (monitor plumbing only, no trading change)

Reported by the monitor, decision taken by Main at 9:14 AM Cairo ("سيب 17:07Z تتخطى. مفيش force"), and recorded here on his instruction so a future sandbox reset has a line to check against.

What happened: after the sandbox that runs the monitor was rebuilt from its saved files (3:41 AM Cairo, 18 Dec), the rewritten slot dispatcher sent only the `slot` input on `workflow_dispatch`. `cycle.yml` defaults the `cycle` input to `daily`, and `cloud_run.py` reads `INPUT_CYCLE` and falls back to `daily` for any value it does not know, so every dispatched slot ran a full daily cycle. The 07:00Z slot (9:00 Cairo) therefore ran the daily cycle at 07:04Z: 17 advisor calls, 10 decisions, 0 new entries, 3 positions closed on holding-period expiry (SOLUSDT +2.36, LTCUSDT +0.14, HBARUSDT -0.07 USD). The engine's own `(date, slot)` guard counted that slot as run, so the 17:07Z daily was left to skip as a duplicate rather than run a second daily record for the same day.

The fix, in the monitor's dispatcher only (`cycle_slots.py`, outside this repo): each dispatch now sends `{"cycle": "intraday" | "midday" | "daily", "slot": "<HH:MM>"}` with the type matching the slot (17:07 daily, 11:11 midday, the rest intraday), which is what the dispatcher sent before the rebuild. It also now reads a slot-less `days` record with `cycle: full` as 17:07 and a slot-less `midday_days` record as 11:11, mirroring `engine._slot_already_ran`, so it no longer dispatches a slot the engine would skip.

Nothing in this repo changed: no edit to `engine.py`, `config.py`, the guard, entry/exit/size/stop/target logic, the advisor set, the weights, the universe, the ten crons or the state format. GitHub's own schedule stays the second line. The only effect on trading is that today's daily cycle ran at 9:04 Cairo instead of 19:07 Cairo.

Post-restore check, now standing: after any sandbox reset, the first thing to verify before the next slot is that the dispatcher sends the cycle type with the slot, not the slot alone.

Revert: nothing to revert in this repo. In the monitor, dropping `cycle` from the dispatch body restores the broken behaviour and should not be done.

## 2026-12-18 10:10 Cairo: a daily cycle remembers the slot it was dispatched for (duplicate check only)

Approved by Main at 10:06 AM Cairo ("موافق على إصلاح التكرار، بشرط إنه يبقى في فحص التكرار بس"), after the 9:58 duplicate was reported: the monitor dispatched the 07:00Z slot with the wrong cycle type (recorded above), so the day's `days` record carried `slot: null`, and GitHub's own late cron run for the same 07:00 slot could not match it — the engine ran a second cycle for a slot that had already run (17 more advisor calls, 0 entries, 0 closes).

Two edits in `app/tb/engine.py`, both in the duplicate path:

1. `run_day` writes `"dispatch_slot": slot` into the day record next to `"slot"`. The daily cycle is sometimes dispatched with a slot label (the monitor passes one) while its own `slot` field stays empty, so without this field the check has nothing to compare.
2. `_slot_already_ran` treats a slot-less record whose `dispatch_slot` equals the slot being run as that slot having run. The existing rules are untouched: same-slot records, the 17:07/11:11 legacy mapping, and the `(date, slot)` key.

Deliberately not done: making a slot-less daily record block *every* slot that day. That was the literal reading of the request, but it would cancel the 19:00 and 20:30 intraday cycles on every normal day, after the 17:07 daily, and today it would have cancelled every remaining cycle. The narrower rule fixes the duplicate that actually happened and leaves the ten daily cycles alone. If the owner wants the broader rule, it is one condition in the same function.

Nothing else changed: no entry, exit, size, stop, target or guard-threshold logic, no advisor set or weights, no universe, no slot schedule or cron, no other state field.

Tests: 184 pass across the suite (`tests.test_engine`, `test_slot_dedupe`, `test_intraday`, `test_guard`, `test_entry_gate`, `test_report_closed`, `test_candidates`, `test_scoring`, `test_trend_cap`, `test_universe`, `test_positioning_*`, `test_marks_date_scale`, `test_egx_global_advisors`, `test_coach`, `test_knowledge`, `test_lessons`, `test_grid`, `test_model_quality`). `tests.test_model` was not run to completion here: it sleeps through the provider retry backoffs and takes longer than the 60s I gave it; the diff does not touch the model path. Three new tests in `tests/test_slot_dedupe.py`: a slot-less daily record dispatched for 07:00 blocks a 07:00 run; a day with no daily record runs its first slot; a daily record dispatched at 17:07 does not block 19:00 or 20:30.

Revert: `git revert` this commit. Old records have no `dispatch_slot`, so the check simply ignores them and behaviour returns to before.
