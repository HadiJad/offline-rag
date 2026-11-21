"""Test profile: deterministic, fast, isolated from the real data directory."""

import tempfile
from pathlib import Path

from config.settings.base import *  # noqa: F401,F403

DEBUG = False
TESTING = True

_TEST_ROOT = Path(tempfile.mkdtemp(prefix="offline-rag-tests-"))
DATA_DIR = _TEST_ROOT / "data"
MEDIA_ROOT = DATA_DIR / "uploads"
INDEX_DIR = DATA_DIR / "indexes"
OCR_CACHE_DIR = DATA_DIR / "ocr_cache"
for _directory in (DATA_DIR, MEDIA_ROOT, INDEX_DIR, OCR_CACHE_DIR):
    _directory.mkdir(parents=True, exist_ok=True)

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    }
}

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
LOGGING["root"]["handlers"] = ["console"]  # noqa: F405
LOGGING["root"]["level"] = "WARNING"  # noqa: F405
