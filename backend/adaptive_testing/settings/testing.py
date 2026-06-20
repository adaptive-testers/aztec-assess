"""
Testing settings for adaptive_testing project.

This module contains settings specifically for running tests.
"""

from .base import *  # noqa: F403, F401

# Use in-memory SQLite database for faster tests
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    }
}

# Disable migrations for faster tests
class DisableMigrations:
    def __contains__(self, item: str) -> bool:
        return True

    def __getitem__(self, item: str) -> None:
        return None

MIGRATION_MODULES = DisableMigrations()

# Disable password hashing for faster tests
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.MD5PasswordHasher",
]

# Disable logging during tests
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {
        "null": {
            "class": "logging.NullHandler",
        },
    },
    "root": {
        "handlers": ["null"],
    },
}

# Disable CORS for tests
CORS_ALLOW_ALL_ORIGINS = True

# Keep auth/signup behavior deterministic in tests regardless of local env flags.
SIGNUP_ALLOWLIST_ENABLED = False
STUDENT_MODE_ONLY = False

# Keep cookie assertions deterministic in tests regardless of local env values.
COOKIE_SAMESITE = "Lax"
COOKIE_SECURE = False
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False

# Use console email backend for tests
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"

# Disable debug toolbar and other development tools
DEBUG = False

# Use a test secret key
SECRET_KEY = "test-secret-key-for-testing-only"

# Disable cache during tests
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.dummy.DummyCache",
    }
}

# Keep rate-limit deterministic for test suite unless explicitly enabled per test.
QUESTION_GENERATION_RATE_LIMIT_ENABLED = False
