"""Test profile: deterministic, fast, isolated from the real data directory."""

import tempfile
from pathlib import Path

from config.settings.base import *  # noqa: F401,F403

DEBUG = False
TESTING = True

_TEST_ROOT = Path(tempfile.mkdtemp(prefix="offline-rag-tests-"))
DATA_DIR = _TEST_ROOT / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
MEDIA_ROOT = UPLOAD_DIR
INDEX_DIR = DATA_DIR / "indexes"
OCR_CACHE_DIR = DATA_DIR / "ocr_cache"
EXTRACTION_STORE_DIR = INDEX_DIR / "extracted"
RETRIEVAL_FAISS_INDEX_PATH = INDEX_DIR / "faiss" / "chunks.faiss"
RUNTIME_SETTINGS_FILE = DATA_DIR / "runtime_settings.json"
SUPERVISOR_PID_FILE = DATA_DIR / "run" / "supervisor.pid"
STATIC_ROOT = _TEST_ROOT / "staticfiles"
for _directory in (
    DATA_DIR,
    UPLOAD_DIR,
    MEDIA_ROOT,
    INDEX_DIR,
    OCR_CACHE_DIR,
    EXTRACTION_STORE_DIR,
    RETRIEVAL_FAISS_INDEX_PATH.parent,
    SUPERVISOR_PID_FILE.parent,
    STATIC_ROOT,
):
    _directory.mkdir(parents=True, exist_ok=True)

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    }
}

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

# Tests exercise pages and APIs directly; login and IP-based language are
# covered by their own tests with both features enabled.
LOGIN_REQUIRED = False
IP_LANGUAGE_DETECTION = False
LANGUAGE_CODE = "en"

LOGGING["root"]["handlers"] = ["console"]  # noqa: F405
LOGGING["root"]["level"] = "WARNING"  # noqa: F405
