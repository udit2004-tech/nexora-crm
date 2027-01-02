import os
import secrets
import sys
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

load_dotenv()
BASE_DIR = Path(__file__).resolve().parent.parent

def _env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")

# NX-04: fail closed. DEBUG is off unless explicitly enabled for local dev;
# production (DEBUG off) requires a strong unique SECRET_KEY and explicit
# ALLOWED_HOSTS. The test runner gets an ephemeral key so CI needs no secret.
DEBUG = _env_bool("DEBUG", False)
_RUNNING_TESTS = "test" in sys.argv
_KNOWN_DEV_KEYS = {"dev-secret-change-me-nexora", "change-me-in-production",
                   "change-me-to-a-long-random-secret"}
SECRET_KEY = os.environ.get("SECRET_KEY", "")
if not SECRET_KEY or SECRET_KEY in _KNOWN_DEV_KEYS or len(SECRET_KEY) < 32:
    if DEBUG or _RUNNING_TESTS:
        SECRET_KEY = SECRET_KEY if SECRET_KEY and SECRET_KEY not in _KNOWN_DEV_KEYS else secrets.token_urlsafe(48)
    else:
        raise ImproperlyConfigured(
            "SECRET_KEY must be set to a strong unique value (32+ chars) in production.")
ALLOWED_HOSTS = [h.strip() for h in os.environ.get("ALLOWED_HOSTS", "").split(",") if h.strip()]
if not ALLOWED_HOSTS:
    if DEBUG or _RUNNING_TESTS:
        ALLOWED_HOSTS = ["127.0.0.1", "localhost", "testserver"]
    else:
        raise ImproperlyConfigured(
            "ALLOWED_HOSTS must be set explicitly in production "
            "(e.g. nexoracrm.pythonanywhere.com).")
if os.environ.get("VERCEL"):
    ALLOWED_HOSTS += [".vercel.app"]
CSRF_TRUSTED_ORIGINS = [o.strip() for o in os.environ.get("CSRF_TRUSTED_ORIGINS", "").split(",") if o.strip()]
if os.environ.get("VERCEL"):
    CSRF_TRUSTED_ORIGINS += ["https://*.vercel.app"]

# Transport/cookie hardening: secure by default whenever DEBUG is off,
# each individually env-overridable for a documented reason only.
SESSION_COOKIE_SECURE = _env_bool("SESSION_COOKIE_SECURE", not DEBUG)
CSRF_COOKIE_SECURE = _env_bool("CSRF_COOKIE_SECURE", not DEBUG)
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SECURE_SSL_REDIRECT = _env_bool("SECURE_SSL_REDIRECT", not DEBUG and not _RUNNING_TESTS)
SECURE_HSTS_SECONDS = int(os.environ.get("SECURE_HSTS_SECONDS", "0" if DEBUG else "31536000"))
SECURE_HSTS_INCLUDE_SUBDOMAINS = _env_bool("SECURE_HSTS_INCLUDE_SUBDOMAINS", False)
SECURE_HSTS_PRELOAD = _env_bool("SECURE_HSTS_PRELOAD", False)
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
if _env_bool("TRUST_PROXY_SSL_HEADER", bool(os.environ.get("RENDER") or os.environ.get("VERCEL"))):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
TRUST_X_FORWARDED_FOR = _env_bool("TRUST_X_FORWARDED_FOR", False)
CONTENT_SECURITY_POLICY = os.environ.get("CONTENT_SECURITY_POLICY", (
    "default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
    "font-src 'self' data:; connect-src 'self'; object-src 'none'; "
    "base-uri 'self'; form-action 'self' https://wa.me; frame-ancestors 'none'"))
CSP_REPORT_ONLY = _env_bool("CSP_REPORT_ONLY", False)
WEBHOOK_ALLOW_PRIVATE = _env_bool("WEBHOOK_ALLOW_PRIVATE", False)
# NX-10 rate limits: action -> (max attempts, window seconds), env-tunable.
RATE_LIMITS = {
    "login": (int(os.environ.get("RATE_LIMIT_LOGIN", "10")), 300),
    "register": (int(os.environ.get("RATE_LIMIT_REGISTER", "10")), 3600),
    "capture": (int(os.environ.get("RATE_LIMIT_CAPTURE", "20")), 3600),
    "verify_resend": (int(os.environ.get("RATE_LIMIT_VERIFY_RESEND", "5")), 3600),
    "password_reset": (int(os.environ.get("RATE_LIMIT_PASSWORD_RESET", "5")), 3600),
}
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
INSTALLED_APPS = [
    "django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes",
    "django.contrib.sessions", "django.contrib.messages", "django.contrib.staticfiles",
    "rest_framework", "rest_framework.authtoken", "django_filters", "crm",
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
    "crm.middleware.TenantMiddleware",
    "crm.permissions.PermissionMiddleware",
    "crm.security.ContentSecurityPolicyMiddleware",
]
ROOT_URLCONF = "config.urls"
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [BASE_DIR / "crm" / "templates"], "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.debug", "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth", "django.contrib.messages.context_processors.messages",
        "crm.context_processors.nexora_context"]}}]
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"
# Database: SQLite local dev; PostgreSQL via DATABASE_URL
_db_url = os.environ.get("DATABASE_URL", "sqlite:///db.sqlite3")
if _db_url.startswith("postgres"):
    import urllib.parse as _u
    p = _u.urlparse(_db_url)
    DATABASES = {"default": {"ENGINE": "django.db.backends.postgresql",
        "NAME": p.path.lstrip("/"), "USER": p.username, "PASSWORD": p.password,
        "HOST": p.hostname, "PORT": p.port or 5432}}
else:
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": "/tmp/nexora.db" if os.environ.get("VERCEL") else BASE_DIR / "db.sqlite3"}}
# Redis / Celery: graceful fallback when Redis absent (tasks run eagerly in dev)
CELERY_BROKER_URL = os.environ.get("CELERY_BROKER_URL", "redis://127.0.0.1:6379/0")
CELERY_RESULT_BACKEND = CELERY_BROKER_URL
CELERY_TASK_ALWAYS_EAGER = True
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"}]
LANGUAGE_CODE = "en"
LANGUAGES = [("en", "English"), ("hi", "Hindi")]
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True
STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "crm" / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
            # CompressedStaticFilesStorage (no manifest): serves gzipped statics on
            # Render without requiring collectstatic before tests/first run.
            "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"}}
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LOGIN_URL = "/login/"
LOGIN_REDIRECT_URL = "/dashboard/"
LOGOUT_REDIRECT_URL = "/"
# P6-S-06: SMTP is environment-only; no credentials in code, no real-value
# defaults. Console backend is a DEBUG-only fallback: in production without
# SMTP, EMAIL_CONFIGURED is False and reset/verification say so honestly
# instead of pretending to send. Explicit SMTP backend with missing
# credentials fails closed at startup (production).
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = _env_bool("EMAIL_USE_TLS", True)
EMAIL_USE_SSL = _env_bool("EMAIL_USE_SSL", False)
EMAIL_TIMEOUT = int(os.environ.get("EMAIL_TIMEOUT", "30"))
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "NEXORA CRM <noreply@nexora.in>")
_SMTP_CONFIGURED = bool(EMAIL_HOST and EMAIL_HOST_USER and EMAIL_HOST_PASSWORD)
EMAIL_BACKEND = os.environ.get("EMAIL_BACKEND", (
    "django.core.mail.backends.smtp.EmailBackend" if _SMTP_CONFIGURED
    else "django.core.mail.backends.console.EmailBackend"))
if (EMAIL_BACKEND.endswith("smtp.EmailBackend") and not _SMTP_CONFIGURED
        and not DEBUG and not _RUNNING_TESTS):
    raise ImproperlyConfigured(
        "EMAIL_BACKEND is SMTP but EMAIL_HOST/EMAIL_HOST_USER/"
        "EMAIL_HOST_PASSWORD are not all set. Set them in the host "
        "environment (never in code), or unset EMAIL_BACKEND.")
EMAIL_CONFIGURED = EMAIL_BACKEND.endswith("smtp.EmailBackend") and _SMTP_CONFIGURED
# F-02 (Phase 6F.1): TLS and SSL are mutually exclusive. Reject the
# combination at startup instead of failing on first send. No test
# exemption: an invalid production configuration must never pass
# unnoticed (tests exercise this via subprocess settings import).
if EMAIL_USE_TLS and EMAIL_USE_SSL:
    raise ImproperlyConfigured(
        "EMAIL_USE_TLS and EMAIL_USE_SSL are mutually exclusive. "
        "Enable exactly one (TLS for port 587, SSL for port 465), "
        "or neither for an unencrypted local relay.")
# Verification is enforced only when mail can actually be delivered
# (or in DEBUG, where the console backend shows the link). Explicit
# EMAIL_VERIFICATION_REQUIRED=true/false overrides. Without a mail
# channel, new accounts are marked unverified but not locked out, and
# the UI says email is not configured.
EMAIL_VERIFICATION_REQUIRED = _env_bool(
    "EMAIL_VERIFICATION_REQUIRED", EMAIL_CONFIGURED or DEBUG)
EMAIL_VERIFICATION_MAX_AGE = int(os.environ.get("EMAIL_VERIFICATION_MAX_AGE", str(3 * 24 * 3600)))
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
        "rest_framework.authentication.TokenAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 20,
    "DEFAULT_FILTER_BACKENDS": ["django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter", "rest_framework.filters.OrderingFilter"],
}
# Honest integration status: providers are NOT_CONNECTED until keys are set in .env
SMS_PROVIDER = {"name": "Twilio (optional)", "configured": bool(os.environ.get("TWILIO_ACCOUNT_SID"))}
WHATSAPP_PROVIDER = {"name": "WhatsApp Business API (optional)", "configured": bool(os.environ.get("WHATSAPP_TOKEN"))}
CSRF_COOKIE_HTTPONLY = False  # JS forms read the token; SameSite=Lax + Secure in prod
