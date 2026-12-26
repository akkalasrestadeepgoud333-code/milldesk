"""MillDesk settings. Runs on one PC at the mill; other devices on the LAN connect to it."""
import os
import sys
from pathlib import Path

try:
    from .market_key import MARKET_KEY as _MARKET_KEY  # comes with the ZIP, never published on GitHub
except ImportError:
    _MARKET_KEY = ""

BASE_DIR = Path(__file__).resolve().parent.parent
VERSION = (BASE_DIR / "VERSION").read_text(encoding="utf-8").strip()

# A secret is generated once on first start and kept in a local file (never commit it).
_secret_file = BASE_DIR / ".secret_key"
if not _secret_file.exists():
    from django.core.management.utils import get_random_secret_key
    _secret_file.write_text(get_random_secret_key())
SECRET_KEY = os.environ.get("MILLDESK_SECRET", _secret_file.read_text().strip())

DEBUG = os.environ.get("MILLDESK_DEBUG", "0") == "1"
ALLOWED_HOSTS = ["*"]  # LAN use: reachable by the mill PC's IP address
CSRF_TRUSTED_ORIGINS = [o for o in os.environ.get("MILLDESK_ORIGINS", "").split(",") if o]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "mill",
    "owner",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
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
                "mill.context.mill_context",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# The demo must never message real people: see whatsapp_link().
MILLDESK_DEMO = os.environ.get("MILLDESK_DB") == "demo"
MARKET_KEY = "" if "test" in sys.argv else _MARKET_KEY  # tests never use the internet

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        # MILLDESK_DB=demo keeps demo data in a separate file from the real books.
        "NAME": BASE_DIR / "data" / f"{os.environ.get('MILLDESK_DB', 'milldesk')}.sqlite3",
        "OPTIONS": {
            "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;",
            "transaction_mode": "IMMEDIATE",
            "timeout": 20,
        },
    }
}
(BASE_DIR / "data").mkdir(exist_ok=True)
(BASE_DIR / "staticfiles").mkdir(exist_ok=True)

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 6}},
]

if sys.argv[1:2] == ["test"]:  # quick password hashing for automatic tests only; real logins keep the strong default
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

LANGUAGE_CODE = "en-in"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = False
USE_TZ = True
DATE_INPUT_FORMATS = ["%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"]

STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
WHITENOISE_USE_FINDERS = True

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "data" / "uploads"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
CSRF_FAILURE_VIEW = "config.errors.csrf"
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "home"
LOGOUT_REDIRECT_URL = "login"
SESSION_COOKIE_AGE = 60 * 60 * 12  # one working day

# When hosted online behind HTTPS (e.g. PythonAnywhere), set MILLDESK_HTTPS=1.
if os.environ.get("MILLDESK_HTTPS") == "1":
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = True
DATA_UPLOAD_MAX_NUMBER_FIELDS = 5000
FILE_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024
