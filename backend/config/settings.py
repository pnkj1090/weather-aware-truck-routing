"""Django settings for the Weather-Aware Truck Routing backend."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Final

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR: Final[Path] = Path(__file__).resolve().parent.parent
ROOT_DIR: Final[Path] = BASE_DIR.parent

# Load environment variables from repository root first, then backend-specific .env if present.
load_dotenv(ROOT_DIR / ".env")
load_dotenv(BASE_DIR / ".env", override=True)


_TRUTHY_BOOL_VALUES: Final[frozenset[str]] = frozenset({"1", "true", "yes", "on"})
_FALSY_BOOL_VALUES: Final[frozenset[str]] = frozenset({"0", "false", "no", "off"})
_DEV_SECRET_KEY: Final[str] = "django-insecure-local-dev-only-change-in-production"
_DISALLOWED_PROD_SECRET_PLACEHOLDERS: Final[frozenset[str]] = frozenset(
    {
        _DEV_SECRET_KEY,
        "replace-with-a-secure-random-secret-key",
    }
)
_DEFAULT_LOCAL_HOSTS: Final[tuple[str, ...]] = ("localhost", "127.0.0.1")
_DEFAULT_CORS_ORIGINS: Final[tuple[str, ...]] = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
)


def _parse_bool(value: str | None, default: bool = False) -> bool:
    """Parse an environment boolean strictly when set, falling back only when unset/blank."""
    if value is None:
        return default
    normalized = value.strip().lower()
    if not normalized:
        return default
    if normalized in _TRUTHY_BOOL_VALUES:
        return True
    if normalized in _FALSY_BOOL_VALUES:
        return False
    raise ImproperlyConfigured("DJANGO_DEBUG must be a valid boolean value.")


def _parse_csv(value: str | None, default: list[str]) -> list[str]:
    if not value:
        return default
    items = [item.strip() for item in value.split(",") if item.strip()]
    return items if items else default


def _parse_positive_float(value: str | None, default: float) -> float:
    if not value:
        return default
    try:
        parsed = float(value.strip())
    except ValueError:
        return default
    return parsed if parsed > 0 else default


def _resolve_secret_key(raw_secret_key: str | None, *, debug: bool) -> str:
    """Resolve SECRET_KEY, permitting dev fallback only when DEBUG is True."""
    candidate = (raw_secret_key or "").strip()
    if debug:
        return candidate or _DEV_SECRET_KEY

    if (
        not candidate
        or candidate in _DISALLOWED_PROD_SECRET_PLACEHOLDERS
        or candidate.startswith("django-insecure-")
    ):
        raise ImproperlyConfigured(
            "DJANGO_SECRET_KEY must be explicitly set to a non-insecure secret when DJANGO_DEBUG is False."
        )
    return candidate


def _resolve_allowed_hosts(raw_allowed_hosts: str | None, *, debug: bool) -> list[str]:
    """Resolve ALLOWED_HOSTS safely without allowing silent wildcard access in production."""
    hosts = _parse_csv(raw_allowed_hosts, default=list(_DEFAULT_LOCAL_HOSTS))
    if not debug and "*" in hosts:
        raise ImproperlyConfigured(
            "DJANGO_ALLOWED_HOSTS must not contain wildcard '*' when DJANGO_DEBUG is False."
        )
    return hosts


def _resolve_cors_allowed_origins(raw_origins: str | None) -> list[str]:
    """Resolve CORS_ALLOWED_ORIGINS with safe local Vite defaults."""
    return _parse_csv(raw_origins, default=list(_DEFAULT_CORS_ORIGINS))


DEBUG: bool = _parse_bool(os.getenv("DJANGO_DEBUG"), default=True)

SECRET_KEY: str = _resolve_secret_key(os.getenv("DJANGO_SECRET_KEY"), debug=DEBUG)

ALLOWED_HOSTS: list[str] = _resolve_allowed_hosts(
    os.getenv("DJANGO_ALLOWED_HOSTS"),
    debug=DEBUG,
)

INSTALLED_APPS: list[str] = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "corsheaders",
    "rest_framework",
    "api",
]

MIDDLEWARE: list[str] = [
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF: str = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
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

WSGI_APPLICATION: str = "config.wsgi.application"
ASGI_APPLICATION: str = "config.asgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / os.getenv("DATABASE_NAME", "db.sqlite3"),
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE: str = "en-us"
TIME_ZONE: str = "UTC"
USE_I18N: bool = True
USE_TZ: bool = True

STATIC_URL: str = "static/"
DEFAULT_AUTO_FIELD: str = "django.db.models.BigAutoField"

# CORS configuration for local frontend development and production origins
CORS_ALLOWED_ORIGINS: list[str] = _resolve_cors_allowed_origins(
    os.getenv("CORS_ALLOWED_ORIGINS")
)

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.AllowAny",
    ],
}

# Backend-only external integration configuration
ORS_API_KEY: str = os.getenv("ORS_API_KEY", "").strip()
ORS_BASE_URL: str = os.getenv(
    "ORS_BASE_URL", "https://api.heigit.org"
).strip().rstrip("/")
ORS_REQUEST_TIMEOUT_SECONDS: float = _parse_positive_float(
    os.getenv("ORS_REQUEST_TIMEOUT_SECONDS"), default=15.0
)
OPEN_METEO_BASE_URL: str = os.getenv(
    "OPEN_METEO_BASE_URL", "https://api.open-meteo.com/v1"
).strip().rstrip("/")
OPEN_METEO_TIMEOUT_SECONDS: float = _parse_positive_float(
    os.getenv("OPEN_METEO_TIMEOUT_SECONDS"), default=15.0
)
OPEN_METEO_BATCH_SIZE: int = max(
    1, int(os.getenv("OPEN_METEO_BATCH_SIZE", "20") or "20")
)
WEATHER_CACHE_TTL_SECONDS: int = max(
    0, int(os.getenv("WEATHER_CACHE_TTL_SECONDS", "600") or "600")
)

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "weather-aware-truck-routing-cache",
    }
}

APP_VERSION: str = "0.1.0"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "standard": {
            "format": "%(asctime)s %(levelname)s [%(name)s] %(message)s",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "standard",
        },
    },
    "loggers": {
        "services": {
            "handlers": ["console"],
            "level": "INFO",
            "propagate": False,
        },
        "api": {
            "handlers": ["console"],
            "level": "INFO",
            "propagate": False,
        },
    },
}
