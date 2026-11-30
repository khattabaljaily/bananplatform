import json
import os
import sys
from pathlib import Path
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
# One code base can run as several instances, each with its own database (Banan's edition has its own): the instance's
# secrets file is named by ENJAZ_SECRETS (default: secrets.json). See docs in My Companies/enjaz/09-Operating-Model/06.
SECRETS_FILE = Path(os.environ.get('ENJAZ_SECRETS') or BASE_DIR / 'secrets.json')


def load_secrets() -> dict:
    try:
        with SECRETS_FILE.open(encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError as exc:
        raise ImproperlyConfigured('Create secrets.json in the project root.') from exc


SECRETS = load_secrets()
if 'test' in sys.argv[1:2]:
    # The test suite checks the platform's own defaults, not this machine's deployment choices (language, country limit, OTP, uploads folder).
    for _key in ('LANGUAGE_CODE', 'INTERFACE_LANGUAGES', 'ALLOWED_COUNTRIES', 'REQUIRE_EMAIL_OTP', 'MEDIA_ROOT'):
        SECRETS.pop(_key, None)
    # The behaviour tests (refunds, jobs, uploads) are written in dollars; the riyal tests ask for QAR explicitly (credits/edition.in_currency).
    SECRETS['DEFAULT_CURRENCY'] = 'USD'


def get_secret(key: str, default=None):
    if key in SECRETS:
        return SECRETS[key]
    if default is not None:
        return default
    raise ImproperlyConfigured(f'Missing "{key}" in secrets.json')


SECRET_KEY = get_secret('SECRET_KEY')
DEBUG = get_secret('DEBUG', False)
ALLOWED_HOSTS = get_secret('ALLOWED_HOSTS', [])
SECRET_URL_PREFIX = get_secret('SECRET_URL_PREFIX')


def _build_default_csrf_trusted_origins(hosts):
    trusted_origins = []
    for host in hosts:
        host = str(host).strip()
        if not host or host == '*':
            continue
        if '://' in host:
            trusted_origins.append(host)
            continue
        if host.startswith('.'):
            host = f'*.{host[1:]}'
        trusted_origins.append(f'https://{host}')
        trusted_origins.append(f'http://{host}')
    return list(dict.fromkeys(trusted_origins))


CSRF_TRUSTED_ORIGINS = get_secret(
    'CSRF_TRUSTED_ORIGINS',
    _build_default_csrf_trusted_origins(ALLOWED_HOSTS),
)

if get_secret('USE_REVERSE_PROXY_SSL_HEADER', False):
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    USE_X_FORWARDED_HOST = True


INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    # ── project apps ───────────────────────────────────────────────
    'apps.core',
    'apps.accounts',
    'apps.cv_builder',
    'apps.contracts',
    'apps.credits',
    'apps.translator',
    'apps.summarizer',
    'apps.comparator',
    'apps.cv_analyzer',
    'apps.car_comparator',
    'apps.ocr_tools',
    'apps.pdf_cleaner',
    'enjaz_operators',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.locale.LocaleMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'PROJECT.middleware.GeoRestrictionMiddleware',
    'PROJECT.middleware.EmailVerificationMiddleware',
    'PROJECT.middleware.LoginRequiredMiddleware',
    'PROJECT.middleware.UserActivityMiddleware',
    'PROJECT.middleware.DocumentRetentionMiddleware',
]

ROOT_URLCONF = 'PROJECT.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.template.context_processors.i18n',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'apps.credits.context_processors.credits_context',
                'apps.core.context_processors.retention',
                'apps.core.context_processors.brand',
                'apps.core.context_processors.output_languages',
                'enjaz_operators.context_processors.operator',
            ],
        },
    },
]

WSGI_APPLICATION = 'PROJECT.wsgi.application'

DATABASE_CONFIG = get_secret('DATABASE')

DATABASES = {
    'default': {
        'ENGINE': DATABASE_CONFIG.get('ENGINE', 'django.db.backends.mysql'),
        'NAME': DATABASE_CONFIG.get('NAME', 'platform'),
        'USER': DATABASE_CONFIG.get('USER', 'root'),
        'PASSWORD': DATABASE_CONFIG.get('PASSWORD', ''),
        'HOST': DATABASE_CONFIG.get('HOST', 'localhost'),
        'PORT': DATABASE_CONFIG.get('PORT', '3306'),
        'OPTIONS': {
            'charset': 'utf8mb4',
        },
    }
}


AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator', 'OPTIONS': {'min_length': 8}},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# English is the default and the fallback for any string a language has not translated yet.
# The names are the languages' own names; right-to-left languages (ar, fa) are detected by Django.
LANGUAGE_CODE = get_secret('LANGUAGE_CODE', 'en')      # an instance may start in another language (Banan's: Arabic)
# Every language the platform can WRITE documents in (translation, summaries, PDFs: apps/core/languages.py).
ALL_LANGUAGES = [
    ('en', 'English'),
    ('ar', 'العربية'),
    ('tr', 'Türkçe'),
    ('de', 'Deutsch'),
    ('fr', 'Français'),
    ('es', 'Español'),
    ('pt', 'Português'),
    ('it', 'Italiano'),
    ('ru', 'Русский'),
    ('zh-hans', '简体中文'),
    ('ja', '日本語'),
    ('ko', '한국어'),
    ('hi', 'हिन्दी'),
    ('id', 'Bahasa Indonesia'),
    ('fa', 'فارسی'),
    ('am', 'አማርኛ'),
]
# The languages of the SCREENS (menu, translated interface): all of them, or only INTERFACE_LANGUAGES of the instance's secrets
# (Banan's edition: Arabic and English). Documents can still be written in every language of ALL_LANGUAGES.
_interface = get_secret('INTERFACE_LANGUAGES', [])
LANGUAGES = [lang for lang in ALL_LANGUAGES if lang[0] in _interface] if _interface else ALL_LANGUAGES
# Django ships no Amharic; register it so get_language_info and the language menu know its name.
from django.conf.locale import LANG_INFO
LANG_INFO.setdefault('am', {'bidi': False, 'code': 'am', 'name': 'Amharic', 'name_local': 'አማርኛ'})
LANGUAGE_COOKIE_AGE = 60 * 60 * 24 * 365
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True
LOCALE_PATHS = [
    BASE_DIR / 'locale',
]

STATIC_URL  = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_STORAGE = 'whitenoise.storage.CompressedManifestStaticFilesStorage'
MEDIA_URL   = 'media/'
MEDIA_ROOT  = Path(get_secret('MEDIA_ROOT', str(BASE_DIR / 'media')))      # an instance with its own database keeps its own uploads

# Uploaded documents, and the results made from them, are deleted after this many days
# (apps/core/retention.py; runs on its own about hourly and via `manage.py purge_documents`).
DOCUMENT_RETENTION_DAYS = 7
DOCUMENT_RETENTION_AUTORUN = 'test' not in sys.argv[1:2]     # tests call the purge directly

# Background jobs (apps/core/jobs.py). Empty: long AI jobs run inside the web request.
# Set e.g. "redis://127.0.0.1:6379/0" in secrets.json and run `manage.py run_jobs`.
RQ_REDIS_URL = get_secret('RQ_REDIS_URL', '')
# A job still "processing" after this long is treated as lost (worker died) and refunded.
JOB_STALE_MINUTES = 20

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# ── Authentication ─────────────────────────────────────────────
LOGIN_URL = 'accounts:login'
LOGIN_REDIRECT_URL = 'core:home'
SESSION_COOKIE_AGE = 60 * 60 * 24 * 30   # 30 days
SESSION_SAVE_EVERY_REQUEST = True

CSRF_FAILURE_VIEW = 'PROJECT.error_views.csrf_failure'

# ── Email ──────────────────────────────────────────────────────
_email_cfg     = get_secret('EMAIL', {})
_email_noreply = _email_cfg.get('NOREPLY', {})
EMAIL_BACKEND       = _email_cfg.get('EMAIL_BACKEND') or 'django.core.mail.backends.smtp.EmailBackend'
EMAIL_HOST          = _email_noreply.get('HOST', '')
EMAIL_PORT          = int(_email_noreply.get('PORT', 465))
EMAIL_HOST_USER     = _email_noreply.get('USER', '')
EMAIL_HOST_PASSWORD = _email_noreply.get('PASSWORD', '')
EMAIL_USE_SSL       = str(_email_cfg.get('EMAIL_USE_SSL', 'True')).lower() == 'true'
EMAIL_USE_TLS       = False
DEFAULT_FROM_EMAIL  = f"{_email_cfg.get('FROM_NAME') or 'ENJAZPLATFORM'} <{EMAIL_HOST_USER}>"

# The operating model (enjaz-operators): Enjaz develops the platform, an operator offers it to each user, chosen by the
# country given at registration (apps/accounts/operators.py). The operator's name, legal details, law and contact
# address in the footer, its card and the legal pages come from the package's register.
ENJAZ_OPERATORS = {'PRODUCT': 'enjazplatform', 'ACCOUNT': 'apps.accounts.operators.of_request'}

# The countries the platform serves (owner, 2026-11-30): the 22 members of the Arab League. Sign-up takes only these.
ARAB_COUNTRIES = ['AE', 'BH', 'DJ', 'DZ', 'EG', 'IQ', 'JO', 'KM', 'KW', 'LB', 'LY', 'MA', 'MR', 'OM', 'PS', 'QA', 'SA', 'SD', 'SO', 'SY', 'TN', 'YE']
SIGNUP_COUNTRIES = ARAB_COUNTRIES
# Limit this instance to visitors connecting from these countries (Cloudflare's CF-IPCountry); [] = no limit. "ARAB" stands
# for ARAB_COUNTRIES (Banan's secrets: ["ARAB"]).
ALLOWED_COUNTRIES = []
for _code in get_secret('ALLOWED_COUNTRIES', []):
    ALLOWED_COUNTRIES += ARAB_COUNTRIES if _code.upper() == 'ARAB' else [_code.upper()]

# Require a one-time code e-mailed to the address (sign-up, and existing users at their next visit) before the platform is used, and
# give the welcome balance only after it. Per instance: true in Banan's secrets (apps/accounts/otp.py).
REQUIRE_EMAIL_OTP = bool(get_secret('REQUIRE_EMAIL_OTP', False))
# Welcome balance of the Gulf edition (riyals, whole); the dollar edition keeps PointsConfig.new_user_gift.
GULF_WELCOME_GIFT_QAR = 10
OTP_TTL_MINUTES = 10
OTP_MAX_ATTEMPTS = 5
OTP_MAX_SENDS_PER_HOUR = 5
OTP_RESEND_SECONDS = 60

# Public support contact details (contact page). The legal pages use the address of the user's operator.

# Recipient for link-tracker visit notifications
LINK_TRACKER_NOTIFY_EMAIL = get_secret('LINK_TRACKER_NOTIFY_EMAIL', 'khattabaljaily@gmail.com')

# ── AI / DeepSeek ──────────────────────────────────────────────
DEEPSEEK_API_KEY = get_secret('DEEPSEEK_API_KEY', '')
DEEPSEEK_API_URL = 'https://api.deepseek.com/v1/chat/completions'
DEEPSEEK_MODEL   = 'deepseek-flash'   # text AND vision (image_url) – the whole platform runs on this one model
DEEPSEEK_THINKING = False          # thinking mode off: same quality on our tasks at ~5-10x fewer output tokens

# ── AI / Claude (document translator: formatted-PDF and premium tiers, apps/credits/claude.py) ──
# Add "ANTHROPIC_API_KEY" to secrets.json. Without it those two tiers are hidden and only the standard tier runs.
ANTHROPIC_API_KEY    = get_secret('ANTHROPIC_API_KEY', '')

# Vision (CV builder smart start): photos and scanned PDFs are read by DeepSeek directly with the same key
# (Tesseract OCR is unusable on Arabic and on phone photos). No extra key or provider needed.

# ── Speech-to-text (voice input in the CV builder) ─────────────
# Any OpenAI-compatible /audio/transcriptions provider. Leave STT_API_KEY empty to disable voice entirely
# (the microphone button is hidden). Set "STT_PROVIDER" ("openai" or "groq") and "STT_API_KEY" in secrets.json.
STT_PROVIDER = get_secret('STT_PROVIDER', '')
STT_API_KEY  = get_secret('STT_API_KEY', '')
STT_PROVIDERS = {
    'openai': {'url': 'https://api.openai.com/v1/audio/transcriptions', 'model': 'whisper-1'},
    'groq':   {'url': 'https://api.groq.com/openai/v1/audio/transcriptions', 'model': 'whisper-large-v3'},
}
# USD per audio minute, for internal margin tracking only. VERIFY against the provider's billing page.
STT_PRICING_USD_PER_MIN = {'whisper-1': 0.006, 'whisper-large-v3': 0.002}

# ── Stripe (balance top-ups, apps/credits/payments.py) ─────────
# Add "STRIPE_SECRET_KEY" (sk_...) and "STRIPE_WEBHOOK_SECRET" (whsec_...) to secrets.json to enable online top-ups.
# Webhook endpoint to register in the Stripe dashboard: https://<your-domain>/credits/stripe/webhook/
#   events: checkout.session.completed, checkout.session.async_payment_succeeded,
#           checkout.session.async_payment_failed, checkout.session.expired, charge.refunded,
#           charge.dispute.created, charge.dispute.closed
STRIPE_SECRET_KEY     = get_secret('STRIPE_SECRET_KEY', '')
STRIPE_WEBHOOK_SECRET = get_secret('STRIPE_WEBHOOK_SECRET', '')
STRIPE_AUTOMATIC_TAX  = False                 # enable only after setting up Stripe Tax
TOPUP_PACKS_USD       = [5, 10, 25, 50]       # fixed packs (Stripe fixed fee makes anything below $5 not worth selling)
# Optional ready-made Stripe Payment Links, one per pack: "STRIPE_PAYMENT_LINKS": {"5": "https://buy.stripe.com/...", ...}
# When a pack has a link, the Add funds page sends the user there (with their id in client_reference_id) instead of
# creating a Checkout Session; the webhook then credits the matching pack (see payments.fulfill_session).
STRIPE_PAYMENT_LINKS  = {int(k): v for k, v in get_secret('STRIPE_PAYMENT_LINKS', {}).items()}
TOPUP_CURRENCY        = 'usd'

# The money of a request or account that names none: Banan's riyal.
DEFAULT_CURRENCY = get_secret('DEFAULT_CURRENCY', 'QAR')

# Gulf edition (Banan, Qatar riyal): its own price list in WHOLE riyals (at least 1), per unit of the service, or per dense
# page for the document services. A QAR balance counts thousandths of a riyal (apps/credits/edition.py). Costs stay the dollar ones
# (pricing.py), converted at the fixed rate QAR_PER_USD (the riyal is pegged to the dollar) and rounded up to a whole riyal.
QAR_PER_USD = 3.64
GULF_TOPUP_PACKS_QAR = [10, 25, 50, 100]
GULF_PRICES_QAR = {
    # 1 riyal: the short AI texts
    'headline': 1, 'summary': 1, 'exp_description': 1, 'proj_description': 1, 'skill_suggestions': 1, 'rewrite': 1,
    'coach_polish': 1, 'design_ai': 1,
    # 2 riyals: scoring, matching and reading a document
    'ats_score': 2, 'ats_improve': 2, 'jd_match': 2, 'skills_gap': 2, 'upload_cv': 2, 'intake_doc': 2,
    # 4 riyals: longer writing and photo reading
    'cover_letter': 4, 'interview_questions': 4, 'intake_vision': 4,
    # 5 riyals: a full resume translation, comparisons, the CV analysis, a voice note
    'translate_resume': 5, 'compare': 5, 'car_compare': 5, 'cv_analyze': 5, 'intake_voice': 5,
    # 10 riyals: a contract
    'generate_contract': 10,
    # document services: the price of a dense page
    'translate': 3, 'translate_pdf': 4, 'translate_premium': 6,
    'summarize': 5, 'summarize_pdf': 6, 'summarize_premium': 10,
    'ocr_extract': 1, 'pdf_to_word_cleaner': 1, 'pdf_cleaner_premium': 9,
}
TOPUP_MAX_PENDING_PER_HOUR = 5

# SADAD (Qatar) top-ups in riyals for QAR accounts (apps/credits/sadad.py). secrets.json: "SADAD_MERCHANT_ID", "SADAD_TEST_KEY",
# "SADAD_LIVE_KEY", and "SADAD_LIVE": true only on the live site. The domain sent as WEBSITE must be registered in SADAD's panel.
# Webhook to register in the panel (Payment Gateway → Webhook): https://<your-domain>/credits/sadad/webhook/
SADAD_MERCHANT_ID = str(get_secret('SADAD_MERCHANT_ID', ''))
SADAD_TEST_KEY    = get_secret('SADAD_TEST_KEY', '')
SADAD_LIVE_KEY    = get_secret('SADAD_LIVE_KEY', '')
SADAD_LIVE        = bool(get_secret('SADAD_LIVE', False))
SADAD_WEBSITE     = get_secret('SADAD_WEBSITE', 'bananplatform.com')

# ── Spend guards (apps/credits/guards.py) ──────────────────────
# Hard stop for what the platform can pay providers per calendar month. When reached, new AI work is refused
# with a friendly message until next month (raise it in secrets.json: "AI_MONTHLY_BUDGET_USD": 30).
AI_MONTHLY_BUDGET_USD  = float(get_secret('AI_MONTHLY_BUDGET_USD', 10))
AI_MAX_CALLS_PER_HOUR  = 120      # provider calls per user per hour
AI_MAX_REFUNDS_PER_DAY = 30       # refunded (failed) AI requests per user per day – refunds cost us the provider bill

# ── Pricing policy (apps/credits/pricing.py) ───────────────────
# A service's price can never be lower than:  worst-case provider cost
#   × (1 + FAILURE_ALLOWANCE)  – failed/retried calls we pay for but do not charge
#   × (1 + FEE_ALLOWANCE)      – payment-processor fees on top-ups
#   × (1 + MARGIN)             – profit
PRICING_FAILURE_ALLOWANCE = 0.10
PRICING_FEE_ALLOWANCE     = 0.10
PRICING_MARGIN            = 0.30
# Document services (translator, summarizer, OCR, PDF to Word) are run and priced by enjaz-docai (apps/credits/docai_bridge.py):
# the AI cost of a dense page comes from the shared cost list; the price is the one at which, after every cost, the net
# profit is `profit` x the total cost (owner 2026-11-03: half). card_fees: Stripe's $0.30 + 2.9% on the smallest pack ($5).
DOC_PRICE_RULES = {'profit': 0.5, 'failures': 0.10, 'card_fees': 0.09, 'tax': 0}
# Where the document services run. 'library': enjaz-docai runs inside this app (the original way). 'api': the work is sent
# to enjaz-docai-api (secrets.json "DOCAI_API": {"URL": ..., "KEY": ...}). Going back is changing this one value.
DOCAI_MODE = 'library' if 'test' in sys.argv[1:2] else get_secret('DOCAI_MODE', 'library')
DOCAI_API = get_secret('DOCAI_API', {})
DOCAI_POLL_SECONDS = 3
DOCAI_JOB_TIMEOUT_SECONDS = 13 * 60       # under the worker's 15 minutes (apps/core/jobs.py), so a late job fails and is refunded
LLM_DEFAULT_MAX_TOKENS    = 2000          # output cap for any LLM call made outside a priced service
ESTIMATE_CHARS_PER_TOKEN  = 2.5           # conservative (Arabic text); used to cap inputs before sending

# USD per 1M tokens, used only for internal cost/margin tracking (credits.AIUsage).
# VERIFY against the DeepSeek billing page and update when their pricing changes.
# 'cache_hit' applies to prompt tokens served from DeepSeek's context cache.
AI_PRICING_USD_PER_M = {
    # off-peak prices; DeepSeek charges `peak_multiplier` × during peak hours (see credits/usage.py).
    # Floors always assume the peak price, actual cost is recorded at the price in force when the call was made.
    'deepseek-flash': {'input': 0.15, 'cache_hit': 0.003, 'output': 0.60, 'peak_multiplier': 2},
    # Anthropic list prices. VERIFY against the Anthropic pricing page.
    'claude-haiku-5-5':  {'input': 0.10, 'cache_hit': 0.01, 'output': 0.50},
    'claude-opus-5-5':   {'input': 4.00, 'cache_hit': 0.20, 'output': 20.00},
}
# Peak windows (UTC, Mon–Fri) during which DeepSeek's price is multiplied.
DEEPSEEK_PEAK_HOURS_UTC = [(1, 4), (6, 10)]
