"""
Django settings for the OJT Manager (ICT 07 Senior Project - Option C).

All secrets and environment-specific values come from the .env file in the
project root (see .env.example). The .env file is excluded from Git.
"""
import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent      # backend/
PROJECT_ROOT = BASE_DIR.parent                         # repository root
load_dotenv(PROJECT_ROOT / ".env")


def env_bool(name, default=False):
    return os.environ.get(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def env_list(name, default=""):
    return [v.strip() for v in os.environ.get(name, default).split(",") if v.strip()]


# --------------------------------------------------------------------------- core
DEBUG = env_bool("DEBUG", False)

SECRET_KEY = os.environ.get("SECRET_KEY", "")
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = "dev-only-insecure-key-do-not-use-in-production"
    else:
        raise ImproperlyConfigured("SECRET_KEY must be set in your .env file.")

ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS")

# --------------------------------------------------------------------------- Vercel
# Vercel sets VERCEL=1 and exposes the deployment hostnames (no scheme) in these variables.
ON_VERCEL = bool(os.environ.get("VERCEL"))
if ON_VERCEL:
    for _name in ("VERCEL_URL", "VERCEL_BRANCH_URL", "VERCEL_PROJECT_PRODUCTION_URL"):
        _host = os.environ.get(_name, "").strip()
        if _host:
            if _host not in ALLOWED_HOSTS:
                ALLOWED_HOSTS.append(_host)
            if f"https://{_host}" not in CSRF_TRUSTED_ORIGINS:
                CSRF_TRUSTED_ORIGINS.append(f"https://{_host}")
    # TLS is terminated by Vercel's edge; trust its forwarded protocol so Django sees HTTPS
    # (needed for secure cookies and the CSRF Origin check).
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "app",
]

# Order matters. AuditLog sits OUTSIDE RBAC so it can record the 401/403 responses
# that RBAC produces; RateLimit is outermost so abusive clients are cut off early.
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "app.middleware.RateLimitMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "app.middleware.AuditLogMiddleware",
    "app.middleware.RBACMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [PROJECT_ROOT / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

# --------------------------------------------------------------------------- database
DB_ENGINE = os.environ.get("DB_ENGINE", "sqlite").lower()
if DB_ENGINE in ("postgres", "postgresql", "mysql"):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql" if DB_ENGINE.startswith("postgres") else "django.db.backends.mysql",
            "NAME": os.environ.get("DB_NAME", "ojt_manager"),
            "USER": os.environ.get("DB_USER", ""),
            "PASSWORD": os.environ.get("DB_PASSWORD", ""),
            "HOST": os.environ.get("DB_HOST", "127.0.0.1"),
            "PORT": os.environ.get("DB_PORT", ""),
        }
    }
else:
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": PROJECT_ROOT / "db.sqlite3"}}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --------------------------------------------------------------------------- auth & security
AUTH_USER_MODEL = "app.User"
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "dashboard"

# PBKDF2-SHA256 with per-password random salt (Django default) is listed first.
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

_secure = env_bool("SECURE_COOKIES", not DEBUG)
SESSION_COOKIE_SECURE = _secure
CSRF_COOKIE_SECURE = _secure
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = True           # JS reads the token from a <meta> tag, not the cookie
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = 60 * 60 * 8      # 8 hours
CSRF_FAILURE_VIEW = "app.views.public.csrf_failure"
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", False)

TRUST_PROXY_HEADERS = env_bool("TRUST_PROXY_HEADERS", False)

# --------------------------------------------------------------------------- app settings
ADVISOR_INVITE_CODE = os.environ.get("ADVISOR_INVITE_CODE", "")
MAX_UPLOAD_SIZE_MB = int(os.environ.get("MAX_UPLOAD_SIZE_MB", "5"))
RATE_LIMIT_PER_MIN = int(os.environ.get("RATE_LIMIT_PER_MIN", "120"))
AUTH_RATE_LIMIT_PER_MIN = int(os.environ.get("AUTH_RATE_LIMIT_PER_MIN", "10"))

# Uploaded PDFs live OUTSIDE the static/URL space and are only served through the
# permission-checked /files/submissions/<id>/ view.
MEDIA_ROOT = PROJECT_ROOT / "media"
S3_BUCKET_NAME = os.environ.get("S3_BUCKET_NAME")
if S3_BUCKET_NAME:
    STORAGES = {
        "default": {
            "BACKEND": "storages.backends.s3.S3Storage",
            "OPTIONS": {
                "bucket_name": S3_BUCKET_NAME,
                "endpoint_url": os.environ.get("S3_ENDPOINT_URL"),
                "region_name": os.environ.get("S3_REGION_NAME"),
                "access_key": os.environ.get("S3_ACCESS_KEY_ID"),
                "secret_key": os.environ.get("S3_SECRET_ACCESS_KEY"),
                "addressing_style": "path",
                "default_acl": None,
                "file_overwrite": False,
            },
        },
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }

# Rate-limit counters. LocMem is per-process; use Redis/Memcached with multiple workers.
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

# --------------------------------------------------------------------------- i18n / static
LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Manila"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [PROJECT_ROOT / "static"]
STATIC_ROOT = PROJECT_ROOT / "staticfiles"
# Serve files straight from static/ and each app's static dir, so the site works even when no
# `collectstatic` step ran during the Vercel build. (Harmless if collectstatic did run.)
WHITENOISE_USE_FINDERS = True
