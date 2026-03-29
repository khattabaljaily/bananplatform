import json
from pathlib import Path
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
SECRETS_FILE = BASE_DIR / 'secrets.json'


def load_secrets() -> dict:
    try:
        with SECRETS_FILE.open(encoding='utf-8') as secrets_file:
            return json.load(secrets_file)
    except FileNotFoundError as exc:
        raise ImproperlyConfigured('Create secrets.json in the project root.') from exc


SECRETS = load_secrets()


def get_secret(key: str, default=None):
    if key in SECRETS:
        return SECRETS[key]
    if default is not None:
        return default
    raise ImproperlyConfigured(f'Missing "{key}" in secrets.json')



SECRET_KEY = get_secret('SECRET_KEY')
DEBUG = get_secret('DEBUG', False)
ALLOWED_HOSTS = get_secret('ALLOWED_HOSTS', [])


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
    _build_default_csrf_trusted_origins(ALLOWED_HOSTS)
)

if get_secret('USE_REVERSE_PROXY_SSL_HEADER', False):
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    USE_X_FORWARDED_HOST = True

CSRF_FAILURE_VIEW = 'apps.encryption_tool.views.api_csrf_failure'


INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'apps.accounts',
    'apps.qrtool',
    'apps.surveys',
    'apps.todo',
    'apps.encryption_tool',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.locale.LocaleMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'PROJECT.middleware.LoginRequiredMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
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
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'PROJECT.wsgi.application'

DATABASE_CONFIG = get_secret('DATABASE')

DATABASES = {
    'default': {
        'ENGINE': DATABASE_CONFIG.get('ENGINE', 'django.db.backends.mysql'),
        'NAME': DATABASE_CONFIG.get('NAME', 'thehub'),
        'USER': DATABASE_CONFIG.get('USER', 'root'),
        'PASSWORD': DATABASE_CONFIG.get('PASSWORD', ''),
        'HOST': DATABASE_CONFIG.get('HOST', 'localhost'),
        'PORT': DATABASE_CONFIG.get('PORT', '3306'),
    }
}


AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]


from django.utils.translation import gettext_lazy as _

LANGUAGE_CODE = 'ar'

LANGUAGES = [
    ('ar', _('Arabic')),
    ('en', _('English')),
]

LOCALE_PATHS = [
    BASE_DIR / 'locale',
]

TIME_ZONE = 'UTC'
USE_I18N = True
USE_L10N = True
USE_TZ = True
STATIC_URL = 'static/'

LOGIN_URL = 'accounts:login'
LOGIN_REDIRECT_URL = 'encryption_tool:home'
