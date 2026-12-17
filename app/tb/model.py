"""طبقة النموذج اللغوي: عميل قابل للتهيئة، ومخرجات منظمة يتم التحقق منها.

لا يوجد أي مفتاح داخل هذا الملف أو داخل المشروع. التهيئة تأتي من متغيرات البيئة فقط:

    TB_MODEL_API_KEY   مفتاح المزود (لا يُكتب في أي ملف داخل المشروع)
    TB_MODEL_BASE_URL  عنوان واجهة متوافقة مع OpenAI (افتراضياً api.openai.com/v1)
    TB_MODEL_NAME      اسم النموذج، مثل gpt-4.1-mini أو أي نموذج محلي
    TB_MODEL_ADVISORS  قائمة المستشارين الذين يستخدمون النموذج (اختياري)
    TB_MODEL_CONTROLLER 1 لتفعيل المراجع/المدير بالنموذج (اختياري)

بدون TB_MODEL_API_KEY وTB_MODEL_NAME يبقى البرنامج في وضع القواعد فقط، ويعلن ذلك صراحةً.
"""

import datetime
import email.utils
import json
import os
import random
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from . import config


class ModelError(Exception):
    """خطأ في التهيئة أو في استجابة النموذج."""


class RateLimitError(ModelError):
    """المزود طلب التمهل (HTTP 429). يوقف باقي استدعاءات هذا التشغيل ويعود البرنامج للقواعد.

    8 ديسمبر 2026: يحمل الآن مهلة المزود نفسه (هيدر Retry-After) إن أرسلها،
    فينتظر العميل المدة التي طلبها المزود بدل تخمين رقم ثابت."""

    def __init__(self, message, retry_after=None):
        super().__init__(message)
        self.retry_after = retry_after


class TransientError(ModelError):
    """المزود غير متاح مؤقتاً (5xx). يُعاد الطلب بعد انتظار بدل إسقاط الدفعة كلها.

    7 ديسمبر 2026: 45 استدعاءً من 59 رجع HTTP 503 من مزود النموذج، وكل 503 كان
    يُعامل كخطأ نهائي، فتسقط دفعة الـ25 رمزاً كاملة من غير محاولة ثانية."""


@dataclass
class ModelConfig:
    api_key: Optional[str] = None
    base_url: str = "https://api.openai.com/v1"
    model: Optional[str] = None
    timeout: int = 45
    temperature: float = 0.2
    advisors: List[str] = field(default_factory=list)
    controller: bool = False

    @property
    def configured(self):
        return bool(self.api_key and self.model)

    @property
    def status_ar(self):
        if self.configured:
            return "مهيأ: النموذج %s" % self.model
        missing = []
        if not self.api_key:
            missing.append("TB_MODEL_API_KEY")
        if not self.model:
            missing.append("TB_MODEL_NAME")
        return "غير مهيأ، ينقص: %s" % " و".join(missing)

    @classmethod
    def from_env(cls, env=None):
        env = env or os.environ
        advisors = [item.strip() for item in (env.get("TB_MODEL_ADVISORS") or "").split(",") if item.strip()]
        return cls(
            api_key=env.get("TB_MODEL_API_KEY") or None,
            base_url=(env.get("TB_MODEL_BASE_URL") or "https://api.openai.com/v1").rstrip("/"),
            model=env.get("TB_MODEL_NAME") or None,
            advisors=advisors,
            controller=(env.get("TB_MODEL_CONTROLLER") or "").strip() in ("1", "true", "yes"),
        )


def _parse_retry_after(value):
    """يقرأ هيدر Retry-After: ثوانٍ أو تاريخ HTTP، ويعيد ثواني الانتظار أو None."""
    if not value:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        seconds = float(text)
    except ValueError:
        try:
            when = email.utils.parsedate_to_datetime(text)
        except (TypeError, ValueError):
            return None
        if when is None:
            return None
        if when.tzinfo is None:
            when = when.replace(tzinfo=datetime.timezone.utc)
        seconds = (when - datetime.datetime.now(datetime.timezone.utc)).total_seconds()
    if seconds != seconds or seconds < 0:  # NaN أو مدة سالبة
        return 0.0
    return min(seconds, 3600.0)


def _http_transport(url, headers, payload, timeout):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            retry_after = _parse_retry_after(exc.headers.get("Retry-After") if exc.headers else None)
            raise RateLimitError(
                "المزود طلب التمهل (HTTP 429): حد الاستخدام المجاني أو معدل الطلبات",
                retry_after=retry_after,
            ) from exc
        if 500 <= exc.code < 600:
            raise TransientError("المزود غير متاح مؤقتاً (HTTP %s)" % exc.code) from exc
        raise ModelError("المزود رفض الطلب (HTTP %s)" % exc.code) from exc
    except urllib.error.URLError as exc:
        # 17 ديسمبر 2026: مهلة أثناء الاتصال تصل ملفوفة في URLError، فتُعامل كعابرة أيضاً.
        if isinstance(getattr(exc, "reason", None), TimeoutError):
            raise TransientError("انتهت مهلة الاتصال بالمزود (%s ثانية)" % timeout) from exc
        raise ModelError("تعذر الوصول إلى المزود: %s" % exc) from exc
    except TimeoutError as exc:
        # 17 ديسمبر 2026 (شريف عبر Main): المهلة صارت خطأً عابراً يُعاد مثل 5xx،
        # بدل إسقاط المستشار من أول مرة.
        raise TransientError("انتهت مهلة الرد من المزود (%s ثانية)" % timeout) from exc
    except OSError as exc:
        raise ModelError("انقطاع في الاتصال بالمزود: %s" % exc) from exc
    except ValueError as exc:
        raise ModelError("استجابة غير صالحة من المزود") from exc


def _balanced_json_object(text):
    """أول كائن JSON متوازن في النص، أو None.

    8 ديسمبر 2026: كان الاستخراج يأخذ من أول "{" إلى آخر "}" في النص، فأي كلام
    بعد الكائن فيه قوس، أو كائنين متتاليين، يُفسد التحليل ويُسقط الدفعة كلها.
    هنا نقف عند القوس الذي يُغلق الكائن الأول، ونتجاهل الأقواس داخل النصوص."""
    start = text.find("{")
    if start == -1:
        return None
    depth = 0
    in_string = False
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[start:index + 1]
    return None


def _without_trailing_commas(text):
    """يحذف الفاصلة الزائدة قبل قوس الإغلاق (‎,}‎ أو ‎,]‎)، وهي أشهر عيب في رد النموذج."""
    return re.sub(r",(\s*[}\]])", r"\1", text)


def extract_json(text):
    """يستخرج أول كائن JSON من نص النموذج، ويرفض ما ليس JSON."""
    if not isinstance(text, str) or not text.strip():
        raise ModelError("النموذج أرجع نصاً فارغاً")
    cleaned = text.strip()
    cleaned = re.sub(r"```(?:json|JSON)?", "", cleaned).strip()
    candidate = _balanced_json_object(cleaned)
    if candidate is None:
        start = cleaned.find("{")
        if start == -1:
            raise ModelError("النموذج لم يرجع كائن JSON")
        candidate = cleaned[start:]
    for attempt in (candidate, _without_trailing_commas(candidate)):
        try:
            return json.loads(attempt)
        except ValueError:
            continue
    raise ModelError("JSON غير صالح من النموذج")


class ModelClient:
    """عميل واحد لكل تشغيل. يحصي الاستدعاءات ويسجل الأخطاء بدل إسقاط التشغيل."""

    def __init__(self, model_config: ModelConfig, transport: Optional[Callable] = None):
        self.config = model_config
        self._transport = transport or _http_transport
        self.calls = 0
        self.failures: List[str] = []
        self.rate_limited = False
        self.max_calls = config.MODEL["max_calls_per_run"]
        self._last_call_at = 0.0
        self._sleep = time.sleep
        self._random = random.Random()

    @property
    def available(self):
        return self.config.configured

    def _pace(self):
        """يباعد بين الطلبات حتى لا يتجاوز معدل المزود المسموح.

        8 ديسمبر 2026: التباعد صار بفاصل ثابت + هامش عشوائي صغير، حتى لا تصطف
        الاستدعاءات على نفس اللحظة في نفس الحد. المتوسط يبقى هو الفاصل المضبوط،
        فلا تطول الدورة بلا داع."""
        gap = float(config.MODEL.get("min_call_interval_seconds") or 0)
        if gap <= 0:
            return
        jitter = float(config.MODEL.get("min_call_interval_jitter_seconds") or 0)
        target = gap + (self._random.uniform(0, jitter) if jitter > 0 else 0)
        wait = self._last_call_at + target - time.monotonic()
        if wait > 0:
            self._sleep(wait)
        self._last_call_at = time.monotonic()

    def complete_json(self, system_prompt, user_prompt):
        try:
            return self._complete_json(system_prompt, user_prompt)
        except ModelError as exc:
            if len(self.failures) < 50:
                self.failures.append(str(exc))
            raise

    def _complete_json(self, system_prompt, user_prompt):
        if not self.available:
            raise ModelError("النموذج غير مهيأ (%s)" % self.config.status_ar)
        if self.rate_limited:
            raise RateLimitError("تم إيقاف باقي استدعاءات هذا التشغيل بعد طلب التمهل من المزود (429)")
        if self.calls >= self.max_calls:
            raise ModelError("تم بلوغ حد استدعاءات النموذج في هذا التشغيل (%d)" % self.max_calls)

        payload = {
            "model": self.config.model,
            "temperature": self.config.temperature,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        headers = {
            "Content-Type": "application/json",
            "Authorization": "Bearer %s" % self.config.api_key,
        }
        url = "%s/chat/completions" % self.config.base_url
        attempts = 1 + max(0, int(config.MODEL.get("rate_limit_retries") or 0))
        backoff = float(config.MODEL.get("rate_limit_backoff_seconds") or 0)
        response = None
        for attempt in range(attempts):
            self._pace()
            self.calls += 1
            try:
                response = self._transport(url, headers, payload, self.config.timeout)
                break
            except (RateLimitError, TransientError) as exc:
                if attempt + 1 < attempts:
                    wait = backoff * (attempt + 1)
                    if isinstance(exc, TransientError):
                        wait = float(config.MODEL.get("transient_backoff_seconds") or backoff)
                    retry_after = getattr(exc, "retry_after", None)
                    if isinstance(exc, RateLimitError) and retry_after:
                        # 8 ديسمبر 2026: نحترم مهلة المزود إن أرسلها، بسقف يمنع انتظاراً طويلاً
                        # يستهلك مهلة الدورة (20 دقيقة على GitHub).
                        cap = float(config.MODEL.get("rate_limit_max_wait_seconds") or 0)
                        wanted = min(retry_after, cap) if cap > 0 else retry_after
                        wait = max(wait, wanted)
                    if wait > 0:
                        self._sleep(wait)
                    continue
                if isinstance(exc, RateLimitError):
                    self.rate_limited = True
                raise
            except TimeoutError as exc:
                # 17 ديسمبر 2026 (شريف عبر Main): المهلة تُعاد مثل الأخطاء العابرة،
                # وتبقى ModelError بعد نفاد المحاولات حتى يكمل المحرك بالقواعد فقط.
                if attempt + 1 < attempts:
                    wait = float(config.MODEL.get("transient_backoff_seconds") or 0)
                    if wait > 0:
                        self._sleep(wait)
                    continue
                raise ModelError("انتهت مهلة الرد من المزود (%s ثانية)" % self.config.timeout) from exc
        try:
            content = response["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ModelError("استجابة المزود بلا محتوى متوقع") from exc
        return extract_json(content)


# ---------------------------------------------------------------------------
# التحقق من المخرجات
# ---------------------------------------------------------------------------
ALLOWED_ACTIONS = {"BUY", "SELL", "HOLD"}


def _as_float(value, name):
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ModelError("قيمة %s ليست رقماً" % name) from exc
    if number != number:  # NaN
        raise ModelError("قيمة %s غير صالحة" % name)
    return number


def validate_opinion(payload, symbol, advisors_allowed):
    """يتحقق من رأي مستشار واحد. يرجع (stance, confidence, reason) أو يرفع ModelError."""
    if not isinstance(payload, dict):
        raise ModelError("رأي المستشار ليس كائناً")
    if payload.get("abstain"):
        reason = str(payload.get("reason") or "امتناع من النموذج").strip()
        return None, reason
    advisor = str(payload.get("advisor") or "").strip()
    if advisor and advisor not in advisors_allowed:
        raise ModelError("اسم مستشار غير معروف: %s" % advisor)
    stance = _as_float(payload.get("stance"), "stance")
    confidence = _as_float(payload.get("confidence"), "confidence")
    if not -1.0 <= stance <= 1.0:
        raise ModelError("الرأي خارج المدى المسموح")
    if not 0.0 <= confidence <= 1.0:
        raise ModelError("الثقة خارج المدى المسموح")
    reason = str(payload.get("reason") or "").strip()
    if len(reason) < 8:
        raise ModelError("سبب القرار قصير جداً أو مفقود")
    if len(reason) > 600:
        reason = reason[:600]
    return stance, confidence, reason


def validate_decision(payload, symbols_allowed):
    """يتحقق من قرار مدير واحد. يرجع dict منقّى أو يرفع ModelError."""
    if not isinstance(payload, dict):
        raise ModelError("القرار ليس كائناً")
    symbol = str(payload.get("symbol") or "").strip()
    if symbol not in symbols_allowed:
        raise ModelError("رمز غير مسموح في القرار: %s" % symbol)
    action = str(payload.get("action") or "").strip().upper()
    if action not in ALLOWED_ACTIONS:
        raise ModelError("إجراء غير مسموح: %s" % action)
    if action == "HOLD":
        return {"symbol": symbol, "action": "HOLD", "size_pct": 0.0, "stop_pct": 0.0,
                "reason": str(payload.get("reason") or "انتظار").strip()[:600]}

    size_pct = _as_float(payload.get("size_pct"), "size_pct")
    stop_pct = _as_float(payload.get("stop_pct"), "stop_pct")
    if not 0.0 < size_pct <= config.RISK["max_position_pct"] * 100:
        raise ModelError("حجم الصفقة خارج الحدود (%s%%)" % size_pct)
    if not config.RISK["min_stop_pct"] * 100 <= stop_pct <= config.RISK["max_stop_pct"] * 100:
        raise ModelError("وقف الخسارة خارج الحدود (%s%%)" % stop_pct)
    reason = str(payload.get("reason") or "").strip()
    if len(reason) < 8:
        raise ModelError("سبب القرار قصير جداً أو مفقود")
    return {"symbol": symbol, "action": action, "size_pct": size_pct / 100.0,
            "stop_pct": stop_pct / 100.0, "reason": reason[:600]}
