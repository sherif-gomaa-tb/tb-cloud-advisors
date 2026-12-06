"""إعدادات نظام رجل الأعمال والمستشارين العشرة.

كل الأرقام هنا قابلة للتعديل من هذا الملف فقط، والتقرير اليومي يذكرها.
"""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
STATE_DIR = Path(os.environ.get("TB_STATE_DIR") or (ROOT / "state"))
REPORT_DIR = Path(os.environ.get("TB_REPORT_DIR") or (ROOT / "reports"))

VERSION = "0.8.5"

# ---------------------------------------------------------------------------
# الأسواق ورأس المال الافتراضي (محفظة ورقية بالكامل)
# ---------------------------------------------------------------------------
MARKETS = {
    "egx": {
        "name_ar": "البورصة المصرية",
        "currency": "EGP",
        "capital": 100000.0,
        # v0.8.1: مؤشر EGX30 لا يوفر سلسلة يومية في المصدر العام (سعر واحد فقط)،
        # والتداول على المؤشر غير ممكن أصلاً. لذلك نتابع أسهم قيادية مدرجة،
        # ببيانات يومية كاملة بالجنيه من نفس المصدر، والمؤشر يبقى مرجعاً في التقارير.
        "symbols": ["COMI.CA", "HRHO.CA", "ETEL.CA", "SWDY.CA", "TMGH.CA", "ABUK.CA",
                    "EAST.CA", "MFPC.CA", "SKPC.CA", "ORAS.CA", "JUFO.CA", "OCDI.CA"],
    },
    "global": {
        "name_ar": "الأسهم العالمية",
        "currency": "USD",
        "capital": 6000.0,
        "symbols": ["^SPX", "^NDX", "SPY", "QQQ"],
    },
    "crypto": {
        "name_ar": "العملات الرقمية",
        "currency": "USD",
        "capital": 4000.0,
        # v0.8.2: 100 زوجاً سائلاً بدل 16، بطلب المستخدم (ورقي فقط).
        # الاختيار: أعلى 100 زوج دولار على Coinbase بفوليوم 24 ساعة، مع الاحتفاظ بالـ16 القديمة.
        # كل زوج تحقّقنا أن المصدر يرجع له 60 شمعة يومية على الأقل. القائمة تُراجع دورياً.
        "symbols": [
                    "BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT", "ADAUSDT",
                    "LINKUSDT", "AVAXUSDT", "LTCUSDT", "DOTUSDT", "ATOMUSDT", "NEARUSDT",
                    "UNIUSDT", "AAVEUSDT", "BCHUSDT", "ETCUSDT", "HYPEUSDT", "SUIUSDT",
                    "STRKUSDT", "XLMUSDT", "TAOUSDT", "ALGOUSDT", "HBARUSDT", "QNTUSDT",
                    "PEPEUSDT", "ENAUSDT", "BNBUSDT", "ONDOUSDT", "LIGHTERUSDT", "ICPUSDT",
                    "PAXGUSDT", "ZROUSDT", "TRUMPUSDT", "MANTLEUSDT", "WLFIUSDT", "RENDERUSDT",
                    "MORPHOUSDT", "FARTCOINUSDT", "PENGUUSDT", "DRVUSDT", "CRVUSDT", "SHIBUSDT",
                    "WLDUSDT", "POLUSDT", "ARBUSDT", "FILUSDT", "EULUSDT", "OUSDT",
                    "DASHUSDT", "JASMYUSDT", "BONKUSDT", "GRTUSDT", "SUPERUSDT", "APTUSDT",
                    "TIAUSDT", "VETUSDT", "PYTHUSDT", "CVXUSDT", "XCNUSDT", "SEIUSDT",
                    "GRASSUSDT", "JITOSOLUSDT", "CROUSDT", "SKYUSDT", "OPUSDT", "SPKUSDT",
                    "LDOUSDT", "STXUSDT", "TRACUSDT", "RLCUSDT", "ETHFIUSDT", "ZKUSDT",
                    "PENDLEUSDT", "BILLUSDT", "TOSHIUSDT", "NMRUSDT", "SYRUPUSDT", "VTHOUSDT",
                    "REUSDT", "SENTUSDT", "KITEUSDT", "METUSDT", "JTOUSDT", "DBRUSDT",
                    "SAFEUSDT", "IRYSUSDT", "MEGAUSDT", "BERAUSDT", "FUN1USDT", "GFIUSDT",
                    "CHIPUSDT", "EDGEUSDT", "TRUSTUSDT", "ZAMAUSDT", "ZENUSDT", "XANUSDT",
                    "SIGNUSDT", "LCXUSDT", "SUSDT", "SKRUSDT"],
    },
}

SYMBOL_NAMES_AR = {
    "EGX30": "مؤشر البورصة المصرية",
    "COMI.CA": "البنك التجاري الدولي",
    "HRHO.CA": "المجموعة المالية هيرميس",
    "ETEL.CA": "المصرية للاتصالات",
    "SWDY.CA": "السويدي إليكتريك",
    "TMGH.CA": "طلعت مصطفى",
    "ABUK.CA": "أبو قير للأسمدة",
    "EAST.CA": "الشرقية إيسترن كومباني",
    "MFPC.CA": "موبكو",
    "SKPC.CA": "سيدي كرير للبتروكيماويات",
    "ORAS.CA": "أوراسكوم للإنشاء",
    "JUFO.CA": "جهينة",
    "OCDI.CA": "سوديك",
    "^SPX": "ستاندرد آند بورز 500",
    "^NDX": "ناسداك 100",
    "SPY": "صندوق SPY (يحاكي ستاندرد آند بورز)",
    "QQQ": "صندوق QQQ (يحاكي ناسداك)",
    "BTCUSDT": "البيتكوين",
    "ETHUSDT": "الإيثريوم",
    "SOLUSDT": "سولانا",
    "XRPUSDT": "إكس آر بي",
    "DOGEUSDT": "دوجكوين",
    "ADAUSDT": "كاردانو",
    "LINKUSDT": "تشين لينك",
    "AVAXUSDT": "أفالانش",
    "LTCUSDT": "لايتكوين",
    "DOTUSDT": "بولكادوت",
    "ATOMUSDT": "كوزموس",
    "NEARUSDT": "نير",
    "UNIUSDT": "يونيسواب",
    "AAVEUSDT": "آفي",
    "BCHUSDT": "بيتكوين كاش",
    "ETCUSDT": "إيثريوم كلاسيك",
    "HYPEUSDT": "هايب",
    "SUIUSDT": "سوي",
    "STRKUSDT": "ستارك نت",
    "XLMUSDT": "ستيلر",
    "TAOUSDT": "تاو",
    "ALGOUSDT": "ألجوراند",
    "HBARUSDT": "هيديرا",
    "QNTUSDT": "كوانت",
    "PEPEUSDT": "بيبي",
    "ENAUSDT": "إينا",
    "BNBUSDT": "بينانس كوين",
    "ONDOUSDT": "أوندو",
    "ICPUSDT": "إنترنت كمبيوتر",
    "PAXGUSDT": "باكس جولد",
    "ZROUSDT": "زيرو",
    "TRUMPUSDT": "ترامب",
    "MANTLEUSDT": "مانتل",
    "WLFIUSDT": "ورلد ليبرتي",
    "RENDERUSDT": "ريندر",
    "MORPHOUSDT": "مورفو",
    "FARTCOINUSDT": "فارتكوين",
    "PENGUUSDT": "بينغو",
    "CRVUSDT": "كيرف",
    "SHIBUSDT": "شيبا إينو",
    "WLDUSDT": "ورلدكوين",
    "POLUSDT": "بوليجون",
    "ARBUSDT": "أربيتروم",
    "FILUSDT": "فايلكوين",
    "DASHUSDT": "داش",
    "BONKUSDT": "بونك",
    "GRTUSDT": "ذا جراف",
    "APTUSDT": "أبتوس",
    "TIAUSDT": "سيليستيا",
    "VETUSDT": "في تشين",
    "PYTHUSDT": "بايث",
    "CVXUSDT": "كونفيكس",
    "SEIUSDT": "سي",
    "CROUSDT": "كريبتو دوت كوم",
    "OPUSDT": "أوبتيميزم",
    "LDOUSDT": "ليدو",
    "STXUSDT": "ستاكس",
    "ETHFIUSDT": "إيثرفاي",
    "PENDLEUSDT": "بندل",
    "ZKUSDT": "زيك سينك",
    "JTOUSDT": "جيتو",
    "BERAUSDT": "بيرا",
    "ZENUSDT": "زين",
    "SAFEUSDT": "سيف",
    "NMRUSDT": "نوميرا",
    "SUPERUSDT": "سوبر",
    "GRASSUSDT": "جراس",
    "SKYUSDT": "سكاي",
    "SUSDT": "سونيك",
    "SKRUSDT": "سيكر",
    "LIGHTERUSDT": "لايتر",
    "XCNUSDT": "أونيكس كوين",
    "JASMYUSDT": "جازمي",
    "TRACUSDT": "أوريجن تريل",
    "RLCUSDT": "آي إكس إل",
    "EULUSDT": "يولر",
    "GFIUSDT": "جولدفينش",
}

# ---------------------------------------------------------------------------
# إدارة المخاطر
# ---------------------------------------------------------------------------
RISK = {
    "risk_per_trade_pct": 0.005,  # 0.5% من رأس مال السوق لكل صفقة (وتيرة أوسع بمخاطرة أصغر)
    "max_position_pct": 0.12,     # أقصى حجم اسمي للصفقة 12% من رأس المال
    "max_exposure_pct": 1.00,     # v0.7.2: أقصى تعرض اسمي إجمالي 100% من رأس مال السوق (كان 60%). ورقي فقط
    "default_stop_pct": 0.03,     # وقف خسارة افتراضي 3%
    "reward_multiple": 2.0,       # الهدف ضعف الوقف
    "max_holding_days": 7,        # أقصى مدة احتفاظ أسبوع واحد
    "min_stop_pct": 0.01,
    "max_stop_pct": 0.08,
}

# v0.8.1: سقف تعرض خاص بسوق واحد. البورصة المصرية تبدأ أهدأ (40% من حسابها)
# بعد شهور من التوقف، وباقي الأسواق تبقى على السقف العام في RISK.
MARKET_LIMITS = {
    "egx": {"max_exposure_pct": 0.40},
}

# ---------------------------------------------------------------------------
# الانضباط
# ---------------------------------------------------------------------------
DISCIPLINE = {
    "max_new_positions_per_day": 15,  # v0.7.2: رُفع من 5 إلى 15 بطلب المستخدم (ورقي فقط). السقف يسمح بصفقات أكثر ولا يخلق إشارات.
    "max_consecutive_losses": 2,
    "cool_off_days": 3,
    "halt_drawdown_pct": 0.08,
}

# ---------------------------------------------------------------------------
# قرار المجلس
# ---------------------------------------------------------------------------
DECISION = {
    "min_net_score": 0.20,   # أقل درجة صافية لفتح صفقة (خُفّضت قليلاً ضمن وتيرة أوسع)
    "min_agreement": 0.40,   # أقل نسبة اتفاق بين المستشارين
    "min_votes": 2,          # أقل عدد آراء فاعلة لاتخاذ قرار
    "allow_short": True,     # السماح بمراكز قصيرة ورقية (محاكاة فقط)
}

# ---------------------------------------------------------------------------
# التعلم: تحديث أوزان المستشارين من نتائج الصفقات المغلقة
# ---------------------------------------------------------------------------
LEARNING = {
    "eta": 0.05,
    "min_weight": 0.40,
    "max_weight": 2.50,
}

# ---------------------------------------------------------------------------
# شبكة النطاق (v0.8.5): دفتر منفصل تماماً. لا تغيّر أي قاعدة أو كتاب أو سقف قائم.
# معطّلة افتراضياً: الاختبار التاريخي على 350 يوماً و100 عملة كان خسارة واضحة (صافي سالب)،
# وقاعدة المستخدم أن التشغيل الحي لا يبدأ إلا إذا لم يكن الاختبار خسارة واضحة.
# ---------------------------------------------------------------------------
GRID = {
    "enabled": False,
    "band_days": 30,          # نطاق من آخر 30 إغلاقاً يومياً
    "levels": 10,             # 10 مستويات متساوية
    "alloc_per_coin": 40.0,   # 1% من كتاب العملات الرقمية (4000 دولار)؛ الوحدة = 4 دولارات
    "max_ratio": 2.0,         # يُرفض إن زاد أعلى/أدنى عن 2.0
    "min_inside": 0.80,       # ويجب أن يقضي السعر 80% من المدة داخل النطاق
    "break_drop": 0.03,       # كسر النطاق: إغلاق أقل من الأدنى بـ3%
    "backtest_days": 350,
}


FEES = {"fee_pct": 0.001, "slippage_pct": 0.0005}

# ---------------------------------------------------------------------------
# طبقة النموذج اللغوي (اختيارية بالكامل، وتُهيأ من متغيرات البيئة فقط)
# ---------------------------------------------------------------------------
MODEL = {
    # v0.8.2: 100 عملة × 10 خبراء تُقسَّم دفعات (batch_symbols) حتى لا يتجاوز الرد حدود المزود.
    # 10 خبراء × 4 دفعات = 40 استدعاءً في الدورة كحد أقصى، والسقف 60.
    # v0.8.3: المزود المجاني يسمح بعدد محدود من الطلبات في الدقيقة، فنتقدم بخطوة ثابتة
    # ونعيد المحاولة عند 429 بدل إسقاط باقي الدورة.
    "max_calls_per_run": 60,
    "batch_symbols": 25,
    "min_call_interval_seconds": 5.0,
    "rate_limit_retries": 2,
    "rate_limit_backoff_seconds": 30.0,
    "default_advisors": ["crypto_majors", "altcoins", "technical", "fundamental", "macro",
                         "trend", "meanrev", "volatility", "risk_expert", "skeptic"],
}

# ---------------------------------------------------------------------------
# صلاحية البيانات
# ---------------------------------------------------------------------------
DATA = {
    "max_age_days": 4,   # أي رمز آخر شمعة له أقدم من ذلك يعتبر قديماً ويمتنع مستشاره
}

# v0.8.1: عشرة خبراء للعملات الرقمية (الأول إلى الخامس يحتفظون بمعرّفاتهم القديمة ليبقى تاريخهم)،
# ثم خبيران للبورصة المصرية والأسهم العالمية (أُعيدا للعمل)، ثم ثلاثة ضوابط بالكود فقط
# (المخاطر والانضباط والمراجع) لها الفيتو.
ADVISORS = [
    ("crypto_majors", "خبير البيتكوين والعملات الكبيرة"),
    ("altcoins", "خبير العملات البديلة"),
    ("technical", "خبير التحليل الفني"),
    ("fundamental", "خبير هيكل السوق والسيولة"),
    ("macro", "خبير الماكرو وشهية المخاطرة"),
    ("trend", "خبير متابعة الاتجاه"),
    ("meanrev", "خبير الارتداد وعكس الإفراط"),
    ("volatility", "خبير التذبذب وحجم الصفقة"),
    ("risk_expert", "خبير المخاطر (استشاري)"),
    ("skeptic", "المشكك (استشاري)"),
    ("egx", "خبير البورصة المصرية"),
    ("global", "خبير الأسهم العالمية"),
    ("risk", "ضابط المخاطر (كود)"),
    ("discipline", "ضابط الانضباط (كود)"),
    ("reviewer", "المراجع (كود)"),
]

ADVISOR_NAMES_AR = dict(ADVISORS)

# المستشارون أصحاب رأي في اتجاه السوق (الباقي ضوابط ومراجعة)
DIRECTIONAL = {"crypto_majors", "altcoins", "technical", "fundamental", "macro", "trend", "meanrev", "volatility",
               "egx", "global"}


# ---------------------------------------------------------------------------
# ساعات السوق الحقيقية (بتوقيت القاهرة) — لا قرار على سوق خارج نافذتها
# ---------------------------------------------------------------------------
MARKET_TZ = "Africa/Cairo"

SESSIONS = {
    # الأحد إلى الخميس، 10:00 إلى 14:30 بتوقيت القاهرة
    "egx": {"open": "10:00", "close": "14:30", "days": (6, 0, 1, 2, 3), "grace_hours": 3},
    # الاثنين إلى الجمعة، 16:30 إلى 23:00 بتوقيت القاهرة (جلسة نيويورك)
    "global": {"open": "16:30", "close": "23:00", "days": (0, 1, 2, 3, 4), "grace_hours": 3},
    # العملات الرقمية تعمل 24 ساعة
    "crypto": {"open": "00:00", "close": "23:59", "days": (0, 1, 2, 3, 4, 5, 6), "grace_hours": 1, "always": True},
}

# أي سوق يشارك في أي دورة: دورة منتصف اليوم تخدم الرقمية والبورصة المصرية (جلستها مفتوحة)،
# ودورة المساء تخدم الرقمية والأسهم العالمية (جلستها مفتوحة) والبورصة المصرية لو ما زالت في نافذتها.
CYCLE_MARKETS = {
    "midday": ("crypto", "egx"),
    "full": ("crypto", "global", "egx"),
}
