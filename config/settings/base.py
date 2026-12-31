"""Shared settings. All secrets come from environment variables (see .env.example)."""

import os
from datetime import timedelta
from pathlib import Path

import dj_database_url
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent.parent


def env(name: str, default: str | None = None) -> str | None:
    return os.environ.get(name, default)


def env_bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


SECRET_KEY = env("SECRET_KEY")
DEBUG = env_bool("DEBUG", False)
ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = env_list(
    "CSRF_TRUSTED_ORIGINS",
    ",".join(f"https://{h}" for h in ALLOWED_HOSTS if "." in h and h not in ("web",)),
)

INSTALLED_APPS = [
    "daphne",  # ASGI runserver (WebSocket notifications); must come before staticfiles
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # third party
    "rest_framework",
    "rest_framework_simplejwt",
    "rest_framework_simplejwt.token_blacklist",  # logout revokes the refresh token
    "django_filters",
    "drf_spectacular",
    "channels",
    # local
    "common",
    "apps.accounts",
    "apps.channels",
    "apps.contacts",
    "apps.conversations",
    "apps.groups",
    "apps.gifts",
    "apps.design",
    "apps.music",
    "apps.ai_engine",
    "apps.memory",
    "apps.permissions",
    "apps.dashboard",
    "apps.integrations.aiva",
    "apps.integrations.crs",
    "apps.billing",
    "apps.affiliate",
    "apps.kpi",
    "apps.knowledge",
    "apps.ops",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "common.api_input.RejectNulMiddleware",  # %00 in a query string -> 400, not a DB crash
    "whitenoise.middleware.WhiteNoiseMiddleware",  # serves the admin UI's static files
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.accounts.middleware.TenantMiddleware",
    # "Xem với tư cách khách" (operator): refuses every write made with such a token.
    "apps.accounts.impersonation.ImpersonationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

DATABASES = {
    "default": dj_database_url.parse(env("DATABASE_URL") or f"sqlite:///{BASE_DIR / 'db.sqlite3'}")
}
# PostgreSQL: a bounded connection pool per process (psycopg_pool). Under ASGI every request
# may run on a different thread, so persistent per-thread connections (CONN_MAX_AGE) pile up
# until PostgreSQL refuses clients; the Phase 5 load test hit exactly that. Size the pool so
# (web processes + worker processes) * DB_POOL_MAX_SIZE stays below max_connections.
if DATABASES["default"]["ENGINE"] == "django.db.backends.postgresql" and env_bool("DB_POOL", True):
    DATABASES["default"]["CONN_MAX_AGE"] = 0
    DATABASES["default"].setdefault("OPTIONS", {})["pool"] = {
        "min_size": int(env("DB_POOL_MIN_SIZE", "2")),
        "max_size": int(env("DB_POOL_MAX_SIZE", "10")),
        "timeout": float(env("DB_POOL_TIMEOUT_SECONDS", "10")),
    }
else:
    DATABASES["default"]["CONN_MAX_AGE"] = int(env("DB_CONN_MAX_AGE", "60"))

AUTH_USER_MODEL = "accounts.User"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "vi"
TIME_ZONE = "Asia/Ho_Chi_Minh"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
# Files customers upload (kho tri thức của họ). Without MEDIA_ROOT a FileField writes into
# whatever the working directory happens to be, so web, worker and beat would each keep their
# own copy and the file the customer uploaded would be missing when the gift is handed over.
MEDIA_URL = "media/"
MEDIA_ROOT = Path(env("MEDIA_ROOT", str(BASE_DIR / "media")))

# --- REST framework / JWT / OpenAPI -------------------------------------------------
REST_FRAMEWORK = {
    # Every JSON body of this API is an object; anything else is a 400 (common/api_input.py).
    "DEFAULT_PARSER_CLASSES": [
        "common.api_input.ObjectJSONParser",
        "rest_framework.parsers.FormParser",
        "rest_framework.parsers.MultiPartParser",
    ],
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["apps.accounts.rbac.IsTenantMember"],
    "DEFAULT_FILTER_BACKENDS": [
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
    ],
    "DEFAULT_PAGINATION_CLASS": "common.pagination.DefaultPagination",
    "PAGE_SIZE": 50,
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    # Scoped throttles on the public auth endpoints (Phase 5 security review, finding S1).
    # Counters live in the cache: use Redis (CACHE_BACKEND=redis) once there are several
    # processes, otherwise each process counts on its own.
    "DEFAULT_THROTTLE_RATES": {
        "auth_login": env("THROTTLE_AUTH_LOGIN", "10/min"),
        "auth_register": env("THROTTLE_AUTH_REGISTER", "5/hour"),
        # Resend the signup verification e-mail: per client IP and per target e-mail
        "auth_signup_resend": env("THROTTLE_SIGNUP_RESEND_IP", "10/hour"),
        "auth_signup_resend_email": env("THROTTLE_SIGNUP_RESEND_EMAIL", "3/hour"),
        "auth_signup_verify": env("THROTTLE_SIGNUP_VERIFY", "20/hour"),
        "plan_upgrade_request": env("THROTTLE_PLAN_UPGRADE_REQUEST", "5/hour"),
        # "Khách để lại số": test sends per user, and the customers' own tools per IP
        "lead_test": env("THROTTLE_LEAD_TEST", "10/hour"),
        "lead_api": env("THROTTLE_LEAD_API", "120/min"),
        "billing_checkout": env("THROTTLE_BILLING_CHECKOUT", "10/hour"),
        "affiliate_click": env("THROTTLE_AFFILIATE_CLICK", "30/hour"),
        "auth_change_password": env("THROTTLE_CHANGE_PASSWORD", "10/hour"),
        "auth_invite": env("THROTTLE_INVITE_ACCEPT", "30/hour"),
        "auth_refresh": env("THROTTLE_AUTH_REFRESH", "30/min"),
        # Forgot password: per client IP, per target e-mail, and for the set-new-password step
        "auth_password_reset": env("THROTTLE_PASSWORD_RESET_IP", "10/hour"),
        "auth_password_reset_email": env("THROTTLE_PASSWORD_RESET_EMAIL", "3/hour"),
        "auth_password_reset_confirm": env("THROTTLE_PASSWORD_RESET_CONFIRM", "20/hour"),
    },
}
# Reverse proxies in front of the app that append to X-Forwarded-For (Caddy in production = 1).
# 0 = ignore X-Forwarded-For entirely (direct exposure, local dev).
TRUSTED_PROXY_COUNT = int(env("TRUSTED_PROXY_COUNT", "0"))
REST_FRAMEWORK["NUM_PROXIES"] = TRUSTED_PROXY_COUNT or None

# "Xem với tư cách khách" (Quản trị nền tảng): how long one read-only look lasts, in minutes.
IMPERSONATION_MINUTES = int(env("IMPERSONATION_MINUTES", "30"))

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=int(env("JWT_ACCESS_MINUTES", "30"))),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=int(env("JWT_REFRESH_DAYS", "7"))),
    "SIGNING_KEY": env("JWT_SECRET_KEY") or SECRET_KEY,
    "AUTH_HEADER_TYPES": ("Bearer",),
}

# Public self-service signup (/api/auth/register/). Off by default: tenants are created by
# the operator and users join by invitation. Turn on only for a deliberate open trial.
SELF_SIGNUP_ENABLED = env_bool("SELF_SIGNUP_ENABLED", False)
# New self-signup accounts stay inactive until the owner clicks the link e-mailed to them.
SIGNUP_EMAIL_VERIFICATION = env_bool("SIGNUP_EMAIL_VERIFICATION", True)
# Lifetime of the signup verification link (seconds, default 3 days).
SIGNUP_VERIFY_TIMEOUT = int(env("SIGNUP_VERIFY_TIMEOUT_SECONDS", str(3 * 24 * 3600)))
# Who is told about new signups and Pro/Enterprise upgrade requests (empty = ERROR_EMAIL_TO).
SIGNUP_NOTIFY_EMAILS = env_list("SIGNUP_NOTIFY_EMAILS") or env_list("ERROR_EMAIL_TO")

# Caps on accounts actually created by self-signup (0 = no cap). The per-address one only
# works when TRUSTED_PROXY_COUNT lets the app see the visitor's real IP.
SIGNUP_MAX_PER_HOUR = int(env("SIGNUP_MAX_PER_HOUR", "30"))
SIGNUP_MAX_PER_IP_PER_DAY = int(env("SIGNUP_MAX_PER_IP_PER_DAY", "3"))

# --- Free trial of a paid plan (apps/billing/trial.py) -------------------------------------
# Every new self-signup gets this many days of SIGNUP_TRIAL_TIER, once per tenant, no card and
# no automatic charge: when it ends the tenant goes back to the free Base plan. 0 = no trial.
SIGNUP_TRIAL_DAYS = int(env("SIGNUP_TRIAL_DAYS", "14"))
SIGNUP_TRIAL_TIER = env("SIGNUP_TRIAL_TIER", "pro")
if SIGNUP_TRIAL_DAYS < 0 or SIGNUP_TRIAL_TIER not in {"pro", "enterprise"}:
    raise ImproperlyConfigured("SIGNUP_TRIAL_DAYS must be >= 0, SIGNUP_TRIAL_TIER pro|enterprise")

# --- What customers see about the company behind the service --------------------------------
# Shown on the landing page, price list, help and legal pages. Empty values are simply not shown.
# The product's own name, as every customer-facing page, e-mail and notification spells it.
PRODUCT_NAME = env("PRODUCT_NAME", "Zalova")
# Defaults are the details AIVA GROUP already publishes on aitangtoc.com (approved 29/12/2026);
# an installation that is not ours overrides them in the environment.
SUPPORT_EMAIL = env("SUPPORT_EMAIL", "theson1505@gmail.com")
SUPPORT_PHONE = env("SUPPORT_PHONE", "0987 68 3080")
COMPANY_NAME = env("COMPANY_NAME", "HỌC VIỆN AI - AIVA GROUP")
COMPANY_ADDRESS = env(
    "COMPANY_ADDRESS",
    "Tầng 05, Tòa nhà Golden Field, 24 Nguyễn Cơ Thạch, Cầu Diễn, Từ Liêm, Hà Nội",
)
# The terms / privacy pages carry a "draft" banner until the owner of the service approved them.
# Approved by the service owner on 29/12/2026, so the banner is off unless an installation says so.
LEGAL_PAGES_APPROVED = env_bool("LEGAL_PAGES_APPROVED", True)

# --- Online payment (apps/billing, OnePay) ------------------------------------------------
# Off by default: Pro / Enterprise stay "request an upgrade, operator switches the tier".
BILLING_ENABLED = env_bool("BILLING_ENABLED", False)
# sandbox = OnePay test gateway (mtf.onepay.vn, public test merchant unless overridden; no real
# money). live = real gateway; needs the merchant credentials below and the GĐ's go-ahead.
ONEPAY_MODE = env("ONEPAY_MODE", "sandbox")
if ONEPAY_MODE not in {"sandbox", "live"}:
    raise ImproperlyConfigured("ONEPAY_MODE must be sandbox or live")
ONEPAY_PAYMENT_URL = env("ONEPAY_PAYMENT_URL", "")
ONEPAY_MERCHANT = env("ONEPAY_MERCHANT", "")
ONEPAY_ACCESS_CODE = env("ONEPAY_ACCESS_CODE", "")
ONEPAY_SECURE_SECRET = env("ONEPAY_SECURE_SECRET", "")
# In sandbox mode only these tenant slugs may check out (test cards must not hand out free
# paid plans on a public site). Empty = nobody.
BILLING_SANDBOX_TENANTS = env_list("BILLING_SANDBOX_TENANTS")
# Monthly prices in VND (what OnePay charges). Base is always free.
BILLING_PRICES_VND = {
    "basic": 0,
    "pro": int(env("BILLING_PRICE_PRO_VND", "499000")),
    "enterprise": int(env("BILLING_PRICE_ENTERPRISE_VND", "1199000")),
}
BILLING_MONTH_OPTIONS = tuple(int(m) for m in env_list("BILLING_MONTH_OPTIONS", "1,3,6,12"))
BILLING_PERIOD_DAYS = int(env("BILLING_PERIOD_DAYS", "30"))
# VAT already included in the prices above; taken out before a commission is computed.
BILLING_VAT_PERCENT = int(env("BILLING_VAT_PERCENT", "10"))

# --- Referral commission (apps/affiliate). Switched on in the Operator Console, not here ----
AFFILIATE_RATE_PERCENT = int(env("AFFILIATE_RATE_PERCENT", "10"))
AFFILIATE_WINDOW_MONTHS = int(env("AFFILIATE_WINDOW_MONTHS", "12"))  # from the signup
AFFILIATE_HOLD_DAYS = int(env("AFFILIATE_HOLD_DAYS", "14"))  # refund window
AFFILIATE_PAYOUT_DAY = int(env("AFFILIATE_PAYOUT_DAY", "15"))  # of the following month
AFFILIATE_COOKIE_DAYS = int(env("AFFILIATE_COOKIE_DAYS", "60"))
if not (0 <= AFFILIATE_RATE_PERCENT <= 50 and 1 <= AFFILIATE_PAYOUT_DAY <= 28):
    raise ImproperlyConfigured("AFFILIATE_RATE_PERCENT 0-50, AFFILIATE_PAYOUT_DAY 1-28")
# Days a paid plan keeps working after its period ends before falling back to Base.
BILLING_GRACE_DAYS = int(env("BILLING_GRACE_DAYS", "3"))
# Owner is e-mailed this many days before the paid period ends.
BILLING_REMIND_DAYS = int(env("BILLING_REMIND_DAYS", "3"))
# A checkout not paid within this time is marked expired (a late OnePay success still counts).
BILLING_ORDER_TTL_MINUTES = int(env("BILLING_ORDER_TTL_MINUTES", "60"))

# --- Online payment (apps/billing, SePay bank transfer) ----------------------------------
# Off by default. SePay watches our own ACB account for incoming transfers and posts a signed
# webhook; there is no sandbox mode (every transfer is real money), so this only turns on once
# the owner has linked the ACB account in SePay's dashboard and set the webhook secret below.
SEPAY_ENABLED = env_bool("SEPAY_ENABLED", False)
SEPAY_BANK_NAME = env("SEPAY_BANK_NAME", "ACB")
SEPAY_BANK_ACCOUNT = env("SEPAY_BANK_ACCOUNT", "")
SEPAY_BANK_HOLDER = env("SEPAY_BANK_HOLDER", "")
# HMAC-SHA256 secret configured for this webhook in the SePay dashboard (Webhooks > Create,
# authentication method "HMAC-SHA256"). Never commit the real value.
SEPAY_WEBHOOK_SECRET = env("SEPAY_WEBHOOK_SECRET", "")

SPECTACULAR_SETTINGS = {
    "TITLE": "Zalova API",
    "DESCRIPTION": "Multi-tenant API (Phase 3: AI engine).",
    "VERSION": "1.0.0-rc1",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
    "ENUM_NAME_OVERRIDES": {
        "ReplyPermissionEnum": "apps.contacts.models.ReplyPermission",
        "ContactReplyPermissionEnum": "apps.contacts.models.ContactReplyPermission",
        "DataOriginEnum": "common.models.DataOrigin",
        "ChannelStatusEnum": "apps.channels.models.Channel.Status",
        "PaymentOrderStatusEnum": "apps.billing.models.PaymentOrder.Status",
        "PaymentOrderProviderEnum": "apps.billing.models.PaymentOrder.Provider",
        "TenantLLMConfigProviderEnum": "apps.ai_engine.models.TenantLLMConfig.Provider",
    },
}

# --- Celery / Redis / Channels ----------------------------------------------------
REDIS_URL = env("REDIS_URL", "redis://localhost:6379/0")
# Shared cache (throttle counters, ...). locmem is per process: fine for dev and tests only.
CACHE_BACKEND = env("CACHE_BACKEND", "locmem")
if CACHE_BACKEND == "redis":
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": env("CACHE_REDIS_URL", REDIS_URL),
            "KEY_PREFIX": "zalo-ai",
        }
    }
else:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
CELERY_BROKER_URL = REDIS_URL
CELERY_RESULT_BACKEND = REDIS_URL
CELERY_TASK_ALWAYS_EAGER = env_bool("CELERY_TASK_ALWAYS_EAGER", False)
CELERY_TIMEZONE = TIME_ZONE
# Real-time notifications. Redis is needed as soon as web and workers are separate processes.
# An idle websocket blocks in BZPOPMIN for 5s (channels_redis brpop_timeout). redis-py 8 made
# the socket read timeout 5s by default too, so every idle connection failed with "Timeout
# reading from redis" and dropped. The read timeout must stay well above the blocking pop.
CHANNEL_REDIS_SOCKET_TIMEOUT = 20


def redis_channel_layers(url):
    host = {"address": url, "socket_timeout": CHANNEL_REDIS_SOCKET_TIMEOUT}
    return {
        "default": {
            "BACKEND": "channels_redis.core.RedisChannelLayer",
            "CONFIG": {"hosts": [host]},
        }
    }


if env("CHANNEL_LAYER", "redis") == "redis":
    CHANNEL_LAYERS = redis_channel_layers(REDIS_URL)
else:
    CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}

# --- Encryption of Zalo tokens / sessions ------------------------------------------
ENCRYPTION_KEY = env("ENCRYPTION_KEY")

# --- LLM (Anthropic via LLMProvider) ----------------------------------------------
LLM_PROVIDER = env("LLM_PROVIDER", "mock")
ANTHROPIC_API_KEY = env("ANTHROPIC_API_KEY", "")
LLM_MODEL_MAIN = env("LLM_MODEL_MAIN", "claude-sonnet-5-5")
LLM_MODEL_FAST = env("LLM_MODEL_FAST", "claude-haiku-5-5")
LLM_TIMEOUT_SECONDS = int(env("LLM_TIMEOUT_SECONDS", "60"))
# Re-run a request declined by Anthropic's safety classifiers on a fallback model.
LLM_REFUSAL_FALLBACK = env_bool("LLM_REFUSAL_FALLBACK", True)
# Cost plan 13/12/2026: chat replies on the main model run at effort low (was medium).
LLM_EFFORT_REPLY = env("LLM_EFFORT_REPLY", "low")
LLM_EFFORT_FAST = env("LLM_EFFORT_FAST", "low")
# Ceiling only (unused tokens are not billed); enough for a poem or song with its JSON.
LLM_REPLY_MAX_TOKENS = int(env("LLM_REPLY_MAX_TOKENS", "4000"))
# Model routing (apps/ai_engine/routing.py): simple chat turns go to LLM_MODEL_FAST.
AI_MODEL_ROUTING_ENABLED = env_bool("AI_MODEL_ROUTING_ENABLED", True)
# A pending message longer than this always goes to the main model.
AI_ROUTING_MAX_SIMPLE_CHARS = int(env("AI_ROUTING_MAX_SIMPLE_CHARS", "300"))
LLM_FAST_REPLY_MAX_TOKENS = int(env("LLM_FAST_REPLY_MAX_TOKENS", "2000"))
# Haiku 5.5 accepts thinking "disabled" at effort high or below: no thinking tokens billed.
LLM_FAST_REPLY_THINKING_OFF = env_bool("LLM_FAST_REPLY_THINKING_OFF", True)

# Bộ não Zalo Bot V5.25 (apps/ai_engine/brain524.py), loaded in layers, for these tenant ids
# only (comma separated). Empty = every tenant keeps the current brain.
AI_BRAIN_V524_TENANT_IDS = {int(x) for x in env_list("AI_BRAIN_V524_TENANT_IDS")}

# --- AI engine (Phase 3) --------------------------------------------------------------
# Platform-wide switch. false = no AI drafts or replies for any tenant (inbound still stored).
AI_ENGINE_ENABLED = env_bool("AI_ENGINE_ENABLED", True)
# Below this self-reported confidence an auto reply becomes a draft for approval.
AI_MIN_AUTO_CONFIDENCE = float(env("AI_MIN_AUTO_CONFIDENCE", "0.7"))
# Longest "try again in N seconds" an automatic reply waits out by itself (e.g. the personal
# channel's minimum gap between sends); a longer wait goes to a person as a draft.
AI_SEND_RETRY_MAX_DELAY_SECONDS = int(env("AI_SEND_RETRY_MAX_DELAY_SECONDS", "900"))
# Auto replies allowed per channel per hour / per conversation per 10 minutes.
AI_MAX_AUTO_REPLIES_PER_CHANNEL_HOUR = int(env("AI_MAX_AUTO_REPLIES_PER_CHANNEL_HOUR", "60"))
AI_MAX_AUTO_REPLIES_PER_CONVERSATION_10MIN = int(
    env("AI_MAX_AUTO_REPLIES_PER_CONVERSATION_10MIN", "5")
)
AI_MAX_REPLY_CHARS = int(env("AI_MAX_REPLY_CHARS", "1500"))
# Messages kept verbatim in the prompt (short-term memory window).
AI_SHORT_TERM_WINDOW = int(env("AI_SHORT_TERM_WINDOW", "30"))
# Of those, the latest N go into the reply prompt as turns; older ones are covered by the
# rolling summary and long-term memory (cost plan 13/12/2026). 0 = all of the window.
AI_PROMPT_HISTORY_MESSAGES = int(env("AI_PROMPT_HISTORY_MESSAGES", "16"))
AI_SHORT_TERM_TTL_HOURS = int(env("AI_SHORT_TERM_TTL_HOURS", "24"))
# Summarize / extract long-term facts every N new messages in a conversation.
AI_MEMORY_UPDATE_EVERY = int(env("AI_MEMORY_UPDATE_EVERY", "6"))
AI_LONG_TERM_IN_PROMPT = int(env("AI_LONG_TERM_IN_PROMPT", "10"))
# Emotional memory: 24h TTL; stored only when contact explicitly shares a feeling.
AI_EMOTIONAL_TTL_HOURS = int(env("AI_EMOTIONAL_TTL_HOURS", "24"))
# When staff reply by hand (in the app or in Zalo), the AI stays silent for this long.
HUMAN_TAKEOVER_AUTO_MINUTES = int(env("HUMAN_TAKEOVER_AUTO_MINUTES", "30"))

# --- Channels feature flags --------------------------------------------------------
ZALO_PERSONAL_UNOFFICIAL_ENABLED = env_bool("ZALO_PERSONAL_UNOFFICIAL_ENABLED", False)
# Personal Zalo (Phase 2b): kill switch for every tenant, sidecar, and send limits.
ZALO_PERSONAL_EMERGENCY_STOP = env_bool("ZALO_PERSONAL_EMERGENCY_STOP", False)
ZALO_PERSONAL_SIDECAR_URL = env("ZALO_PERSONAL_SIDECAR_URL", "http://zalo-personal:3100")
ZALO_PERSONAL_SIDECAR_SECRET = env("ZALO_PERSONAL_SIDECAR_SECRET", "")
ZALO_PERSONAL_SIGNATURE_TOLERANCE_SECONDS = int(
    env("ZALO_PERSONAL_SIGNATURE_TOLERANCE_SECONDS", "300")
)
ZALO_PERSONAL_SEND_WINDOW = env("ZALO_PERSONAL_SEND_WINDOW", "07:30-21:30")  # local time
ZALO_PERSONAL_MAX_PER_MINUTE = int(env("ZALO_PERSONAL_MAX_PER_MINUTE", "4"))
# Khoảng nghỉ ngẫu nhiên (giây) giữa hai tin trợ lý tự gửi vào cùng một nhóm; (0, 0) = tắt.
ZALO_GROUP_SEND_GAP_SECONDS = (
    int(env("ZALO_GROUP_SEND_GAP_MIN", "5")),
    int(env("ZALO_GROUP_SEND_GAP_MAX", "10")),
)
ZALO_PERSONAL_MAX_PER_HOUR = int(env("ZALO_PERSONAL_MAX_PER_HOUR", "40"))
ZALO_PERSONAL_MAX_PER_DAY = int(env("ZALO_PERSONAL_MAX_PER_DAY", "150"))
ZALO_PERSONAL_MAX_PER_CONTACT_PER_HOUR = int(env("ZALO_PERSONAL_MAX_PER_CONTACT_PER_HOUR", "10"))
ZALO_PERSONAL_MIN_GAP_SECONDS = int(env("ZALO_PERSONAL_MIN_GAP_SECONDS", "8"))
ZALO_PERSONAL_MIN_REPLY_DELAY_SECONDS = int(env("ZALO_PERSONAL_MIN_REPLY_DELAY_SECONDS", "2"))
ZALO_PERSONAL_MAX_REPLY_DELAY_SECONDS = int(env("ZALO_PERSONAL_MAX_REPLY_DELAY_SECONDS", "45"))
ZALO_PERSONAL_TYPING_CHARS_PER_SECOND = int(env("ZALO_PERSONAL_TYPING_CHARS_PER_SECOND", "6"))
ZALO_PERSONAL_REPLY_WINDOW_HOURS = int(env("ZALO_PERSONAL_REPLY_WINDOW_HOURS", "24"))
ZALO_PERSONAL_MAX_CONSECUTIVE_FAILURES = int(env("ZALO_PERSONAL_MAX_CONSECUTIVE_FAILURES", "3"))
# Keep-alive: every N seconds re-attach the session of each active personal channel that the
# sidecar lost (sidecar/Docker restart). 0 turns the check off (old behaviour).
ZALO_PERSONAL_SESSION_CHECK_SECONDS = int(env("ZALO_PERSONAL_SESSION_CHECK_SECONDS", "60"))
# A dropped connection (listener close 1006) reconnects by itself up to N times per hour before
# the channel stops; false = stop at once (old behaviour). Kicked/duplicate logins always stop.
ZALO_PERSONAL_AUTO_RECONNECT = env_bool("ZALO_PERSONAL_AUTO_RECONNECT", True)
ZALO_PERSONAL_MAX_RECONNECTS_PER_HOUR = int(env("ZALO_PERSONAL_MAX_RECONNECTS_PER_HOUR", "6"))

# --- CRS lead connector (owner's CRM). Off by default; per-tenant settings in admin. -------
CRS_INTEGRATION_ENABLED = env_bool("CRS_INTEGRATION_ENABLED", False)
# Owner's CRS (adapter "external_leads"). The key lives only in the machine's .env.
CRS_EXTERNAL_LEADS_URL = env(
    "CRS_EXTERNAL_LEADS_URL", "https://aitangtoc.com/api/public/external-leads"
)
CRS_EXTERNAL_LEADS_KEY = env("CRS_EXTERNAL_LEADS_KEY", "")
# One CRS push + one owner notice per phone in this window; later messages only update the
# stored lead (07/12/2026: the same lead was pushed and announced three times).
CRS_LEAD_REPEAT_HOURS = int(env("CRS_LEAD_REPEAT_HOURS", "24"))
# "Khách để lại số": how long after a message with a phone number the safety net looks,
# so that the reply pipeline records it first (with the need the model understood).
LEAD_CAPTURE_DELAY_SECONDS = int(env("LEAD_CAPTURE_DELAY_SECONDS", "180"))
# Customers type their own CRS webhook address; private/internal addresses are refused.
CRS_WEBHOOK_ALLOW_PRIVATE = env_bool("CRS_WEBHOOK_ALLOW_PRIVATE", False)

# --- Zalobot pilot (website Zalo button -> in-house AI training consult -> CRS aitangtoc). ---
# Channels (ids) that answer the website's Zalobot button; empty = pilot rules nowhere.
ZALOBOT_CHANNEL_IDS = [int(x) for x in env("ZALOBOT_CHANNEL_IDS", "").split(",") if x.strip()]
# CRS endpoint of the pilot (adapter "zalobot") and its own key (not the external-leads key).
ZALOBOT_CRS_URL = env("ZALOBOT_CRS_URL", "https://aitangtoc.com/api/public/zalobot")
ZALOBOT_CRS_KEY = env("ZALOBOT_CRS_KEY", "")
# Approved documents the AI may send (empty = say sales will send them). Never invent a link.
ZALOBOT_DOC_OUTLINE_URL = env("ZALOBOT_DOC_OUTLINE_URL", "")
ZALOBOT_DOC_CHECKLIST_URL = env("ZALOBOT_DOC_CHECKLIST_URL", "")
# Verified B2B booking link; empty = the request waits for sales to confirm a time.
ZALOBOT_BOOKING_URL = env("ZALOBOT_BOOKING_URL", "")
# Pilot test run: Zalobot leads are held unless they are demo leads. Turn off to go live;
# it is separate from CRSSettings.test_mode so the tenant's other channels are not affected.
ZALOBOT_TEST_MODE = env_bool("ZALOBOT_TEST_MODE", True)
# After a handoff to sales the AI stays quiet in that chat for this many hours.
ZALOBOT_HANDOFF_PAUSE_HOURS = int(env("ZALOBOT_HANDOFF_PAUSE_HOURS", "72"))

# --- AIVA integration (off | sandbox | live) ---------------------------------------
AIVA_INTEGRATION_MODE = env("AIVA_INTEGRATION_MODE", "off")
if AIVA_INTEGRATION_MODE not in {"off", "sandbox", "live"}:
    raise ImproperlyConfigured("AIVA_INTEGRATION_MODE must be off, sandbox or live")
AIVA_BASE_URL = env("AIVA_BASE_URL", "")
AIVA_WEBHOOK_SECRET = env("AIVA_WEBHOOK_SECRET", "")
AIVA_SERVICE_TOKEN = env("AIVA_SERVICE_TOKEN", "")
AIVA_SIGNATURE_TOLERANCE_SECONDS = int(env("AIVA_SIGNATURE_TOLERANCE_SECONDS", "300"))
# Live = real customer data. Needs a separate owner approval (Kickoff 2.0 #3, Phase 6).
AIVA_LIVE_APPROVED = env_bool("AIVA_LIVE_APPROVED", False)
if AIVA_INTEGRATION_MODE == "live" and not AIVA_LIVE_APPROVED:
    raise ImproperlyConfigured(
        "AIVA_INTEGRATION_MODE=live needs owner approval: set AIVA_LIVE_APPROVED=true (Phase 6)"
    )
# Outbound (Zalo AI -> AIVA): http = signed webhooks to AIVA_BASE_URL; mock = in-process
# recorder for sandbox runs without a running AIVA (never allowed in live).
AIVA_CLIENT = env("AIVA_CLIENT", "http")
if AIVA_CLIENT not in {"http", "mock"}:
    raise ImproperlyConfigured("AIVA_CLIENT must be http or mock")
if AIVA_INTEGRATION_MODE == "live" and AIVA_CLIENT != "http":
    raise ImproperlyConfigured("AIVA_INTEGRATION_MODE=live needs AIVA_CLIENT=http")
# Reference of the director's written approval of live mode (e.g. "QĐ 12/2026 ngày 01/12").
# Written into the audit trail; the Phase 6 preflight fails without it.
AIVA_LIVE_APPROVAL_REF = env("AIVA_LIVE_APPROVAL_REF", "")
AIVA_EVENTS_PATH = env("AIVA_EVENTS_PATH", "/api/integration/zalo-ai/v1/events")
AIVA_HEALTH_PATH = env("AIVA_HEALTH_PATH", "/api/integration/zalo-ai/v1/health")
AIVA_OUTBOUND_TOKEN = env("AIVA_OUTBOUND_TOKEN", "")  # bearer token AIVA gave us (optional)
AIVA_HTTP_TIMEOUT_SECONDS = float(env("AIVA_HTTP_TIMEOUT_SECONDS", "10"))
# Inbound (AIVA -> Zalo AI): AIVA presents AIVA_SERVICE_TOKEN and signs with this secret.
AIVA_INBOUND_SECRET = env("AIVA_INBOUND_SECRET", "")
# Outbox delivery: exponential backoff base * 2^(attempt-1), capped; then dead-letter.
AIVA_OUTBOX_MAX_ATTEMPTS = int(env("AIVA_OUTBOX_MAX_ATTEMPTS", "8"))
AIVA_OUTBOX_BACKOFF_BASE_SECONDS = int(env("AIVA_OUTBOX_BACKOFF_BASE_SECONDS", "30"))
AIVA_OUTBOX_BACKOFF_MAX_SECONDS = int(env("AIVA_OUTBOX_BACKOFF_MAX_SECONDS", "3600"))
AIVA_OUTBOX_BATCH_SIZE = int(env("AIVA_OUTBOX_BATCH_SIZE", "50"))
# At most one conversation.summary per conversation per interval.
AIVA_SUMMARY_MIN_INTERVAL_MINUTES = int(env("AIVA_SUMMARY_MIN_INTERVAL_MINUTES", "60"))
# Long-term facts at or above this importance become profile.update_suggested for CRS.
AIVA_PROFILE_SUGGESTION_MIN_IMPORTANCE = int(env("AIVA_PROFILE_SUGGESTION_MIN_IMPORTANCE", "7"))

# --- App behaviour -----------------------------------------------------------------
DEFAULT_AI_RESPONSE_DELAY_SECONDS = int(env("DEFAULT_AI_RESPONSE_DELAY_SECONDS", "3"))
APPROVAL_EXPIRY_HOURS = int(env("APPROVAL_EXPIRY_HOURS", "24"))
MAX_MEMORY_PER_CONTACT = int(env("MAX_MEMORY_PER_CONTACT", "100"))

# --- Alerting (production safety) --------------------------------------------------
# Minutes without a heartbeat before the app is considered down and an email is sent.
ALERT_DOWN_MINUTES = int(env("ALERT_DOWN_MINUTES", "5"))
# Minutes without a sidecar ping before personal Zalo is considered disconnected.
ALERT_PERSONAL_DISCONNECT_MINUTES = int(env("ALERT_PERSONAL_DISCONNECT_MINUTES", "10"))

# --- LLM 3-tier fallback -----------------------------------------------------------
# Tier-2: rule-based reply sent when the LLM fails; empty string disables tier-2.
LLM_FALLBACK_TIER2_ENABLED = env_bool("LLM_FALLBACK_TIER2_ENABLED", True)
# Tier-3: canned message sent to contact + email to owner when tier-2 also fails.
LLM_FALLBACK_TIER3_MSG = env(
    "LLM_FALLBACK_TIER3_MSG",
    "Anh/chị đợi em kiểm tra rồi trả lời sau ạ 🙏",
)
# Seconds to wait before each new try when a model call fails for a passing reason (network,
# overload, rate limit). The SDK already retries twice within seconds; these cover outages of
# up to a minute. Billing/key/bad-request errors are not retried. Empty = no extra tries.
AI_LLM_RETRY_DELAYS = env("AI_LLM_RETRY_DELAYS", "10,30")
# Hours to suppress duplicate LLM-down alerts for the same tenant.
LLM_ALERT_COOLDOWN_HOURS = int(env("LLM_ALERT_COOLDOWN_HOURS", "1"))

# --- Backup -------------------------------------------------------------------------
BACKUP_DIR = env("BACKUP_DIR", "../zalo-backups")
BACKUP_INTERVAL_HOURS = int(env("BACKUP_INTERVAL_HOURS", "24"))
BACKUP_KEEP = int(env("BACKUP_KEEP", "14"))

# --- Logging, error mails, monitoring (Phase 5) -------------------------------------------
# LOG_FORMAT=json -> one JSON object per line (production); text otherwise.
LOG_FORMAT = env("LOG_FORMAT", "text")
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "json": {"()": "common.logging.JSONFormatter"},
        "text": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"},
    },
    "filters": {"require_debug_false": {"()": "django.utils.log.RequireDebugFalse"}},
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "json" if LOG_FORMAT == "json" else "text",
        },
        # Unhandled errors (HTTP 500) are mailed to ADMINS when SMTP is configured.
        "mail_admins": {
            "class": "django.utils.log.AdminEmailHandler",
            "level": "ERROR",
            "filters": ["require_debug_false"],
        },
    },
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", "INFO")},
    "loggers": {
        "django.request": {"handlers": ["console", "mail_admins"], "level": "ERROR"},
        "httpx": {"level": env("HTTPX_LOG_LEVEL", "WARNING")},
    },
}
ADMINS = [("Ops", addr) for addr in env_list("ERROR_EMAIL_TO")]
SERVER_EMAIL = env("SERVER_EMAIL", "zalo-ai@localhost")
EMAIL_BACKEND = (
    "django.core.mail.backends.smtp.EmailBackend"
    if env("EMAIL_HOST")
    else "django.core.mail.backends.console.EmailBackend"
)
EMAIL_HOST = env("EMAIL_HOST", "")
EMAIL_PORT = int(env("EMAIL_PORT", "587"))
EMAIL_HOST_USER = env("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
EMAIL_SUBJECT_PREFIX = f"[{PRODUCT_NAME}] "
# Sender of app e-mails (password reset, channel alerts). Many SMTP providers (Gmail, ...)
# only accept the authenticated account as sender, so fall back to EMAIL_HOST_USER.
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", "") or EMAIL_HOST_USER or SERVER_EMAIL
# Password reset links expire after this many seconds (30 minutes).
PASSWORD_RESET_TIMEOUT = int(env("PASSWORD_RESET_TIMEOUT_SECONDS", "1800"))
# Bearer token Prometheus presents on /metrics/. Empty = endpoint disabled (404).
METRICS_TOKEN = env("METRICS_TOKEN", "")
# Django admin lives here; use a non-obvious path in production (e.g. "quan-tri-7f3a/").
ADMIN_URL = env("ADMIN_URL", "admin/")
if not ADMIN_URL.endswith("/") or ADMIN_URL.startswith("/"):
    raise ImproperlyConfigured("ADMIN_URL must look like 'path/' (no leading slash)")

# --- Zalo channels (Phase 2) ---------------------------------------------------------
# mock = outbound calls go to the in-memory MockChannelProvider (dev/test default);
# real = official Zalo OA / Bot APIs. Webhooks are always verified with the real rules.
ZALO_CHANNEL_BACKEND = env("ZALO_CHANNEL_BACKEND", "mock")
if ZALO_CHANNEL_BACKEND not in {"mock", "real"}:
    raise ImproperlyConfigured("ZALO_CHANNEL_BACKEND must be mock or real")
# Public HTTPS base URL of this app (webhook + OAuth callback URLs are built from it).
PUBLIC_BASE_URL = env("PUBLIC_BASE_URL", "")
ZALO_HTTP_TIMEOUT_SECONDS = int(env("ZALO_HTTP_TIMEOUT_SECONDS", "10"))
# Zalo OA (one Zalo app at developers.zalo.me serves every tenant's OA)
ZALO_OA_APP_ID = env("ZALO_OA_APP_ID", "")
ZALO_OA_APP_SECRET = env("ZALO_OA_APP_SECRET", "")
# "OA Secret Key" from the app's Webhook page (signs X-ZEvent-Signature).
ZALO_OA_WEBHOOK_SECRET = env("ZALO_OA_WEBHOOK_SECRET", "")
ZALO_OA_OAUTH_URL = env("ZALO_OA_OAUTH_URL", "https://oauth.zaloapp.com/v4/oa")
ZALO_OA_API_URL = env("ZALO_OA_API_URL", "https://openapi.zalo.me")
ZALO_OA_OAUTH_REDIRECT_URI = env("ZALO_OA_OAUTH_REDIRECT_URI", "")
# Optional page to redirect to after OAuth (gets ?status=&message=&channel_id=).
# After OA consent, send the owner back to the channel list in the app (toast shows the result).
ZALO_OA_OAUTH_RESULT_URL = env("ZALO_OA_OAUTH_RESULT_URL", "/app/#/channels")
ZALO_OA_OAUTH_STATE_TTL_SECONDS = int(env("ZALO_OA_OAUTH_STATE_TTL_SECONDS", "600"))
ZALO_OA_DEFAULT_TOKEN_TTL_SECONDS = int(env("ZALO_OA_DEFAULT_TOKEN_TTL_SECONDS", "90000"))
ZALO_OA_TOKEN_REFRESH_MARGIN_SECONDS = int(env("ZALO_OA_TOKEN_REFRESH_MARGIN_SECONDS", "3600"))
ZALO_OA_SYNC_PAGE_SIZE = int(env("ZALO_OA_SYNC_PAGE_SIZE", "50"))
ZALO_OA_SYNC_MAX_CONTACTS = int(env("ZALO_OA_SYNC_MAX_CONTACTS", "5000"))
# Domain verification file /zalo_verifier<code>.html (Zalo developer console).
ZALO_SITE_VERIFICATION_CODE = env("ZALO_SITE_VERIFICATION_CODE", "")
# Zalo Bot Platform
ZALO_BOT_API_URL = env("ZALO_BOT_API_URL", "https://bot-api.zaloplatforms.com")
ZALO_BOT_POLL_TIMEOUT_SECONDS = int(env("ZALO_BOT_POLL_TIMEOUT_SECONDS", "10"))
ZALO_BOT_POLL_INTERVAL_SECONDS = int(env("ZALO_BOT_POLL_INTERVAL_SECONDS", "15"))

CELERY_BEAT_SCHEDULE = {
    "heartbeat": {"task": "common.tasks.heartbeat", "schedule": 60.0},
    # Sức khỏe hệ thống (V6.0 GĐ4): "channel down" urgent alerts.
    "ops-watch-channels": {"task": "apps.ops.tasks.watch_channels", "schedule": 300.0},
    "ai-expire-approvals": {
        "task": "apps.ai_engine.tasks.expire_approvals",
        "schedule": 300.0,
    },
    "zalo-oa-refresh-tokens": {
        "task": "apps.channels.tasks.refresh_expiring_oa_tokens",
        "schedule": 600.0,
    },
    "aiva-deliver-outbox": {
        "task": "apps.integrations.aiva.tasks.deliver_due_outbox",
        "schedule": 60.0,
    },
    "billing-housekeeping": {
        "task": "apps.billing.tasks.billing_housekeeping",
        "schedule": 3600.0,
    },
    "zalo-bot-poll": {
        "task": "apps.channels.tasks.poll_bot_channels",
        "schedule": float(ZALO_BOT_POLL_INTERVAL_SECONDS),
    },
}
if ZALO_PERSONAL_SESSION_CHECK_SECONDS > 0:
    CELERY_BEAT_SCHEDULE["zalo-personal-keep-sessions"] = {
        "task": "apps.channels.providers.personal_unofficial.tasks.ensure_personal_sessions",
        "schedule": float(ZALO_PERSONAL_SESSION_CHECK_SECONDS),
    }

CELERY_BEAT_SCHEDULE["alert-health-check"] = {
    "task": "common.tasks.alert_health_check",
    "schedule": 60.0,
}
CELERY_BEAT_SCHEDULE["ai-refresh-knowledge-sites"] = {
    "task": "apps.ai_engine.tasks.refresh_knowledge_sites",
    "schedule": 6 * 3600.0,
}
# --- Chương trình "Quà AI 9h Thứ Hai - Thứ Năm" cho nhóm B2B (16/12/2026) ---
# Giờ theo TIME_ZONE (Asia/Ho_Chi_Minh). Máy tắt đúng 9h thì bỏ lượt, báo chủ, không đăng bù.
GIFT_PROGRAMME_ENABLED = env("GIFT_PROGRAMME_ENABLED", "true").lower() == "true"
if GIFT_PROGRAMME_ENABLED:
    from celery.schedules import crontab as _gift_crontab

    CELERY_BEAT_SCHEDULE["gifts-post-tuesday"] = {
        "task": "apps.gifts.tasks.post_gift_tuesday",
        "schedule": _gift_crontab(minute=0, hour=9, day_of_week=2),
    }
    CELERY_BEAT_SCHEDULE["gifts-post-thursday"] = {
        "task": "apps.gifts.tasks.post_gift_thursday",
        "schedule": _gift_crontab(minute=0, hour=9, day_of_week=4),
    }
    CELERY_BEAT_SCHEDULE["gifts-post-saturday"] = {
        "task": "apps.gifts.tasks.post_gift_saturday",
        "schedule": _gift_crontab(minute=0, hour=9, day_of_week=6),
    }
    # 9h20 mỗi ngày: rà lượt đã qua ngày mà chưa đăng rồi báo chủ, để một lượt lỡ không trôi
    # qua trong im lặng như thứ Bảy 19/12/2026 (máy tắt cả ngày, không ai được báo).
    CELERY_BEAT_SCHEDULE["gifts-sweep-missed"] = {
        "task": "apps.gifts.tasks.sweep_missed_slots",
        "schedule": _gift_crontab(minute=20, hour=9),
    }
    # 15h chiều thứ Hai: nhắn anh link duyệt cả 3 bài của chính tuần đó.
    CELERY_BEAT_SCHEDULE["gifts-weekly-approval"] = {
        "task": "apps.gifts.tasks.prepare_weekly_approval",
        "schedule": _gift_crontab(minute=0, hour=15, day_of_week=1),
    }

# Gửi kèm CHÍNH FILE quà (.html) trong tin riêng, không chỉ gửi link (16/12/2026). Chưa có
# bản sao trong ứng dụng thì tải một lần từ Drive rồi lưu lại; tắt cờ này khi máy không ra
# được Drive và quà luôn được nạp sẵn bằng ``manage.py import_gift_files``.
GIFT_FILE_FETCH_FROM_DRIVE = env("GIFT_FILE_FETCH_FROM_DRIVE", "true").lower() == "true"
# Khách cảm ơn sau khi nhận quà: thả tim + một câu chốt rồi khép cuộc trò chuyện riêng lại.
GIFT_CLOSE_AFTER_THANKS = env("GIFT_CLOSE_AFTER_THANKS", "true").lower() == "true"

CELERY_BEAT_SCHEDULE["knowledge-refresh-sources"] = {
    "task": "apps.knowledge.tasks.refresh_knowledge_sources",
    "schedule": 24 * 3600.0,
}
CELERY_BEAT_SCHEDULE["memory-purge-emotional"] = {
    "task": "apps.memory.tasks.purge_expired_emotional_task",
    "schedule": 3600.0,
}

# --- Vision: let the model look at photos contacts send (and read text in them) ---
AI_VISION_ENABLED = env("AI_VISION_ENABLED", "true").lower() == "true"
AI_VISION_MAX_IMAGES = int(env("AI_VISION_MAX_IMAGES", "5"))
AI_VISION_MAX_BYTES = int(env("AI_VISION_MAX_BYTES", str(5 * 1024 * 1024)))
AI_VISION_HOST_SUFFIXES = [
    h.strip().lower()
    for h in env("AI_VISION_HOST_SUFFIXES", "zdn.vn,zadn.vn,zalo.me,zaloapp.com,zalo.vn").split(",")
    if h.strip()
]
# --- Video: watch videos contacts send (frames via ffmpeg + speech via apps.ai_engine.speech).
# Off, or when anything fails, the old "thả tim" (❤️) is sent instead.
AI_VIDEO_ENABLED = env("AI_VIDEO_ENABLED", "true").lower() == "true"
AI_VIDEO_MAX_BYTES = int(env("AI_VIDEO_MAX_BYTES", str(50 * 1024 * 1024)))
AI_VIDEO_FRAMES = int(env("AI_VIDEO_FRAMES", "6"))
AI_VIDEO_FRAME_WIDTH = int(env("AI_VIDEO_FRAME_WIDTH", "768"))
AI_VIDEO_AUDIO_MAX_SECONDS = int(env("AI_VIDEO_AUDIO_MAX_SECONDS", "180"))
AI_VIDEO_TRANSCRIPT_MAX_CHARS = int(env("AI_VIDEO_TRANSCRIPT_MAX_CHARS", "3000"))
AI_VIDEO_MAX_PER_TURN = int(env("AI_VIDEO_MAX_PER_TURN", "2"))
# --- Speech to text: the AI "listens" to voice messages (apps/ai_engine/speech.py) ---
# Groq-hosted Whisper large-v3, ~$0.111 per hour of audio. No key = voice is not transcribed
# and the AI asks the contact to type instead (old behaviour). "mock" for tests/demo.
STT_ENABLED = env("STT_ENABLED", "true").lower() == "true"
STT_BACKEND = env("STT_BACKEND", "groq").lower()
GROQ_API_KEY = env("GROQ_API_KEY", "")
STT_MODEL = env("STT_MODEL", "whisper-large-v3")
STT_LANGUAGE = env("STT_LANGUAGE", "vi")
STT_MAX_BYTES = int(env("STT_MAX_BYTES", str(20 * 1024 * 1024)))
STT_MAX_CHARS = int(env("STT_MAX_CHARS", "4000"))
STT_MAX_PER_REPLY = int(env("STT_MAX_PER_REPLY", "5"))
STT_TIMEOUT_SECONDS = float(env("STT_TIMEOUT_SECONDS", "30"))
# A poem in a reply is checked in code (syllables, level tones, rhymes) and the model is asked
# once to fix one that breaks lục bát / thất ngôn / ngũ ngôn (apps/ai_engine/poetry.py).
AI_POEM_CHECK_ENABLED = env("AI_POEM_CHECK_ENABLED", "true").lower() == "true"
# Bộ não V5.0 Phần 6.5: the code cleans markdown/long dashes/system labels from every reply
# and asks the model once to rewrite a chat reply over 5 lines, 90 words or 1 question.
AI_FORMAT_CHECK_ENABLED = env_bool("AI_FORMAT_CHECK_ENABLED", True)
# Bộ não V5.0 Phần 5.2.4: on a consultant channel, once a customer is in conversation the
# randomised "human" delay is capped so a lead is not lost waiting minutes. 0 = no cap.
# V5.13 raised it from 15 s to 60 s so a long reply can take its natural typing time.
AI_CONSULTANT_MAX_DELAY_SECONDS = int(env("AI_CONSULTANT_MAX_DELAY_SECONDS", "60"))
# V5.13 (anh Sơn 16/12/2026 "gửi quá nhanh"): the wait follows the length of the reply, like
# a person typing it: a short read (READ_MIN-MAX), then CHARS_PER_SECOND with +/- JITTER.
# Heavy work (picture, poem, song, video, web lookup) adds HEAVY_EXTRA_MIN-MAX. "Typing..."
# shows for the whole wait. False = the V5.9 ranges below.
AI_PERSONAL_REPLY_PACE_BY_LENGTH = env_bool("AI_PERSONAL_REPLY_PACE_BY_LENGTH", True)
AI_PERSONAL_REPLY_READ_MIN_SECONDS = float(env("AI_PERSONAL_REPLY_READ_MIN_SECONDS", "2"))
AI_PERSONAL_REPLY_READ_MAX_SECONDS = float(env("AI_PERSONAL_REPLY_READ_MAX_SECONDS", "4"))
AI_PERSONAL_REPLY_CHARS_PER_SECOND = float(env("AI_PERSONAL_REPLY_CHARS_PER_SECOND", "5"))
AI_PERSONAL_REPLY_JITTER = float(env("AI_PERSONAL_REPLY_JITTER", "0.2"))
AI_PERSONAL_REPLY_MAX_SECONDS = int(env("AI_PERSONAL_REPLY_MAX_SECONDS", "60"))
AI_PERSONAL_REPLY_HEAVY_EXTRA_MIN_SECONDS = float(
    env("AI_PERSONAL_REPLY_HEAVY_EXTRA_MIN_SECONDS", "8")
)
AI_PERSONAL_REPLY_HEAVY_EXTRA_MAX_SECONDS = float(
    env("AI_PERSONAL_REPLY_HEAVY_EXTRA_MAX_SECONDS", "20")
)
AI_PERSONAL_REPLY_HEAVY_MAX_SECONDS = int(env("AI_PERSONAL_REPLY_HEAVY_MAX_SECONDS", "90"))
# After the draft is ready the customer still sees "typing..." for at least this share of the
# typing time (a slow model never makes a long reply pop out at once).
AI_PERSONAL_REPLY_TYPING_AFTER_DRAFT_SHARE = float(
    env("AI_PERSONAL_REPLY_TYPING_AFTER_DRAFT_SHARE", "0.6")
)
# V5.9 (owner 13/12/2026 "thời gian phản hồi khá lâu"): ranges cut from 5-10 s / 2-5 min /
# stranger 20 s to 3-6 s / 8-15 s / 5 s, measured from the contact's message (model time
# counts towards it), and the floor after the draft from 5 s to 2 s.
# Personal Zalo, V4.5 (bộ não mục 5.1 hàng 8): the reply goes out after a randomised delay
# instead of a fixed second; "typing..." is shown before it for as long as the reply would
# take to type. AI_PERSONAL_REPLY_AT_SECONDS > 0 is a legacy override that fixes the delay
# (as V1/PR#28 did at 60s) and disables the ranges below.
AI_PERSONAL_REPLY_AT_SECONDS = int(env("AI_PERSONAL_REPLY_AT_SECONDS", "0"))
AI_PERSONAL_REPLY_SINGLE_MIN_SECONDS = int(env("AI_PERSONAL_REPLY_SINGLE_MIN_SECONDS", "3"))
AI_PERSONAL_REPLY_SINGLE_MAX_SECONDS = int(env("AI_PERSONAL_REPLY_SINGLE_MAX_SECONDS", "6"))
AI_PERSONAL_REPLY_THOUGHT_MIN_SECONDS = int(env("AI_PERSONAL_REPLY_THOUGHT_MIN_SECONDS", "8"))
AI_PERSONAL_REPLY_THOUGHT_MAX_SECONDS = int(env("AI_PERSONAL_REPLY_THOUGHT_MAX_SECONDS", "15"))
AI_PERSONAL_REPLY_STRANGER_MIN_SECONDS = int(env("AI_PERSONAL_REPLY_STRANGER_MIN_SECONDS", "5"))
# A reply longer than this many characters is treated as "needed more thought".
AI_PERSONAL_REPLY_THOUGHT_CHAR_THRESHOLD = int(
    env("AI_PERSONAL_REPLY_THOUGHT_CHAR_THRESHOLD", "80")
)
# Zalo hides "typing..." a few seconds after the last signal: refresh it every N seconds.
ZALO_PERSONAL_TYPING_PULSE_SECONDS = int(env("ZALO_PERSONAL_TYPING_PULSE_SECONDS", "4"))
# Personal Zalo: the model may add one Zalo sticker (by keyword) after a reply.
AI_STICKERS_ENABLED = env("AI_STICKERS_ENABLED", "true").lower() == "true"

# --- Image design (apps/design): cards, poem pictures, illustrations sent on personal Zalo ---
# The model asks for an image in its reply JSON; the picture is drawn by Cloudflare Workers AI
# (FLUX) when CLOUDFLARE_ACCOUNT_ID + CLOUDFLARE_AI_API_TOKEN are set, otherwise by a free
# built-in template (gradient). Vietnamese text is always drawn by the app, never by the model.
AI_IMAGE_ENABLED = env_bool("AI_IMAGE_ENABLED", True)
CLOUDFLARE_ACCOUNT_ID = env("CLOUDFLARE_ACCOUNT_ID", "")
CLOUDFLARE_AI_API_TOKEN = env("CLOUDFLARE_AI_API_TOKEN", "")
AI_IMAGE_MODEL = env("AI_IMAGE_MODEL", "@cf/black-forest-labs/flux-1-schnell")
AI_IMAGE_TIMEOUT_SECONDS = float(env("AI_IMAGE_TIMEOUT_SECONDS", "60"))
# Daily caps (local day). 0 = no image at all for that scope.
AI_IMAGE_DAILY_LIMIT_PER_TENANT = int(env("AI_IMAGE_DAILY_LIMIT_PER_TENANT", "30"))
AI_IMAGE_DAILY_LIMIT_PER_CONTACT = int(env("AI_IMAGE_DAILY_LIMIT_PER_CONTACT", "3"))
# How many of the contact's own photos one design may hold (bộ não V5.3).
AI_IMAGE_MAX_PHOTOS = int(env("AI_IMAGE_MAX_PHOTOS", "4"))

# Bộ não V5.5: the AI looks public facts up on the web itself (apps/ai_engine/websearch.py).
AI_WEB_SEARCH_ENABLED = env("AI_WEB_SEARCH_ENABLED", "true").lower() in ("1", "true", "yes")
# Bộ não V5.6 (anh Sơn 08/12, phương án A): the lookup runs on the cheap model (Haiku 5.5,
# ~$0.013-0.025 a lookup instead of ~$0.11 on Sonnet), at most 2 searches; the reply itself is
# still written by the main model.
AI_WEB_SEARCH_MODEL = env("AI_WEB_SEARCH_MODEL", "claude-haiku-5-5")
AI_WEB_SEARCH_MAX_USES = int(env("AI_WEB_SEARCH_MAX_USES", "2"))
AI_WEB_SEARCH_DAILY_LIMIT = int(env("AI_WEB_SEARCH_DAILY_LIMIT", "40"))
# Per contact per day, so one chat cannot burn the tenant's lookups.
AI_WEB_SEARCH_CONTACT_DAILY_LIMIT = int(env("AI_WEB_SEARCH_CONTACT_DAILY_LIMIT", "5"))
# Per tenant per calendar month, by plan ("tier:count,..."; a missing tier uses basic).
AI_WEB_SEARCH_MONTHLY_LIMITS = {
    k.strip(): int(v)
    for k, v in (
        item.split(":", 1)
        for item in env("AI_WEB_SEARCH_MONTHLY_LIMITS", "basic:100,pro:500,enterprise:2000").split(
            ","
        )
        if ":" in item
    )
}
# Stable facts are kept 7 days; prices, news, weather, schedules only 6 hours.
AI_WEB_SEARCH_CACHE_SECONDS = int(env("AI_WEB_SEARCH_CACHE_SECONDS", str(7 * 24 * 3600)))
AI_WEB_SEARCH_FRESH_CACHE_SECONDS = int(env("AI_WEB_SEARCH_FRESH_CACHE_SECONDS", str(6 * 3600)))
# "Nothing found" is kept 1 hour only, so the same question can be searched again later.
AI_WEB_SEARCH_MISS_CACHE_SECONDS = int(env("AI_WEB_SEARCH_MISS_CACHE_SECONDS", "3600"))
# The owner's own website (Cài đặt > Trợ lý AI), read weekly into the owner knowledge.
AI_KNOWLEDGE_SITE_MAX_CHARS = int(env("AI_KNOWLEDGE_SITE_MAX_CHARS", "6000"))
AI_KNOWLEDGE_SITE_REFRESH_DAYS = int(env("AI_KNOWLEDGE_SITE_REFRESH_DAYS", "7"))
# Khóa Google API chỉ-đọc, để liệt kê thư mục Drive khách đã chia sẻ công khai (Kho tri thức).
# Bỏ trống thì nguồn Drive báo cho khách biết và họ tải file lên thay.
GOOGLE_API_KEY = env("GOOGLE_API_KEY", "")
AI_WEB_SEARCH_MAX_QUERY_CHARS = int(env("AI_WEB_SEARCH_MAX_QUERY_CHARS", "200"))
# Fonts with Vietnamese glyphs (Dockerfile installs fonts-dejavu-core).
AI_IMAGE_FONT_BOLD = env(
    "AI_IMAGE_FONT_BOLD", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
)
AI_IMAGE_FONT_TEXT = env("AI_IMAGE_FONT_TEXT", "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf")
# Bộ não V5.3 poster look: calligraphy title + italic serif poem, bundled (SIL OFL 1.1) with
# full Vietnamese glyphs; the DejaVu fonts above stay the fallback.
AI_IMAGE_FONT_TITLE = env(
    "AI_IMAGE_FONT_TITLE", str(BASE_DIR / "apps" / "design" / "fonts" / "DancingScript-Bold.ttf")
)
AI_IMAGE_FONT_POEM = env(
    "AI_IMAGE_FONT_POEM", str(BASE_DIR / "apps" / "design" / "fonts" / "Lora-MediumItalic.ttf")
)
# --- Songwriting (apps/music): lyrics + chords always; a recorded mp3 on personal Zalo ---
# Recording uses the official Eleven Music API when ELEVENLABS_API_KEY is set (about 0.15 USD
# per minute of music; commercial use needs a paid ElevenLabs plan). No key = text only.
AI_MUSIC_ENABLED = env_bool("AI_MUSIC_ENABLED", True)
AI_MUSIC_BACKEND = env("AI_MUSIC_BACKEND", "elevenlabs")  # elevenlabs | mock | off
ELEVENLABS_API_KEY = env("ELEVENLABS_API_KEY", "")
AI_MUSIC_MODEL = env("AI_MUSIC_MODEL", "music_v1")
AI_MUSIC_SECONDS = int(env("AI_MUSIC_SECONDS", "75"))  # length of one recorded song
AI_MUSIC_TIMEOUT_SECONDS = float(env("AI_MUSIC_TIMEOUT_SECONDS", "240"))
# Daily caps (local day). 0 = no recording at all for that scope.
AI_MUSIC_DAILY_LIMIT_PER_TENANT = int(env("AI_MUSIC_DAILY_LIMIT_PER_TENANT", "10"))
AI_MUSIC_DAILY_LIMIT_PER_CONTACT = int(env("AI_MUSIC_DAILY_LIMIT_PER_CONTACT", "2"))

# --- Two machines, one active (cold standby; common/cluster.py, docs/VAN_HANH_2_MAY.md) ---
# Off by default: one machine, everything runs as before. Each machine keeps its OWN database
# (owner's choice 03/12/2026: no rented/shared database). The active machine backs up every
# few minutes into a folder both machines see; the standby restores the newest backup when it
# takes over.
CLUSTER_ENABLED = env_bool("CLUSTER_ENABLED", False)
CLUSTER_NODE_NAME = (env("CLUSTER_NODE_NAME", "") or os.environ.get("HOSTNAME", "") or "node")[:100]
# False when the name above fell back to the container hostname: the operator screen then
# says "Máy này" instead of showing a hash nobody can read.
CLUSTER_NODE_NAME_SET = bool(env("CLUSTER_NODE_NAME", ""))
# The main machine (SONNGUYEN) takes over quickly; the standby waits longer so a short
# restart of the main machine does not trigger a switch.
CLUSTER_PREFERRED = env_bool("CLUSTER_PREFERRED", False)
CLUSTER_FAILOVER_AFTER_SECONDS = int(
    env("CLUSTER_FAILOVER_AFTER_SECONDS", "") or ("30" if CLUSTER_PREFERRED else "300")
)
# The active machine steps down when the public site has not answered as itself for this long
# (its internet is down): it must not keep the Zalo session while the other machine takes over.
CLUSTER_SELF_DEMOTE_AFTER_SECONDS = int(env("CLUSTER_SELF_DEMOTE_AFTER_SECONDS", "120"))
# Public status page (through Cloudflare). HTTP 530 there = no machine is serving.
CLUSTER_PUBLIC_STATUS_URL = env(
    "CLUSTER_PUBLIC_STATUS_URL", "https://appzalo.aitangtoc.com/cluster/status/"
)
# This machine's web; while it does not answer, this machine never becomes / stays active.
CLUSTER_HEALTH_URL = env("CLUSTER_HEALTH_URL", "")
CLUSTER_LEASE_SECONDS = int(env("CLUSTER_LEASE_SECONDS", "30"))
CLUSTER_RENEW_SECONDS = int(env("CLUSTER_RENEW_SECONDS", "5"))
# Backups both machines see (BACKUP_DIR mounted here) and the folder shared with the backup
# container, which performs restores on request.
CLUSTER_BACKUP_DIR = env("CLUSTER_BACKUP_DIR", "/backups")
CLUSTER_STATE_DIR = env("CLUSTER_STATE_DIR", "/cluster")
CLUSTER_RESTORE_TIMEOUT_SECONDS = int(env("CLUSTER_RESTORE_TIMEOUT_SECONDS", "900"))
if CLUSTER_ENABLED and CLUSTER_RENEW_SECONDS * 3 > CLUSTER_LEASE_SECONDS:
    raise ImproperlyConfigured("CLUSTER_LEASE_SECONDS must be at least 3x CLUSTER_RENEW_SECONDS")

# --- V6.0 phase 3: customers & value -------------------------------------------------
# Copies of AI-made pictures/songs kept for the dashboard library (bigger ones are not kept).
DESIGN_LIBRARY_MAX_BYTES = int(env("DESIGN_LIBRARY_MAX_BYTES", str(2 * 1024 * 1024)))
MUSIC_LIBRARY_MAX_BYTES = int(env("MUSIC_LIBRARY_MAX_BYTES", str(8 * 1024 * 1024)))
# "Giá trị tháng này": minutes a person would spend on one reply the AI sent for them. An
# assumption shown next to the estimate, never a measured number.
VALUE_MINUTES_PER_AI_REPLY = float(env("VALUE_MINUTES_PER_AI_REPLY", "2"))
# Weekly value email to each tenant owner, Monday 08:00 (TIME_ZONE). Off: no email at all.
WEEKLY_VALUE_EMAIL_ENABLED = env_bool("WEEKLY_VALUE_EMAIL_ENABLED", True)
if WEEKLY_VALUE_EMAIL_ENABLED:
    from celery.schedules import crontab

    CELERY_BEAT_SCHEDULE["dashboard-weekly-value-email"] = {
        "task": "apps.dashboard.tasks.send_weekly_value_emails",
        "schedule": crontab(minute=0, hour=8, day_of_week=1),
    }
