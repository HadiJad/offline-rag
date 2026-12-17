"""Base Django settings shared by every deployment profile.

Runtime is fully offline: Hugging Face/Transformers hub access and common
telemetry switches are disabled before any ML library is imported.  All paths
are derived from ``BASE_DIR`` so the repository can be copied anywhere.
"""

from __future__ import annotations

import os
from pathlib import Path

from config.env import env_bool, env_float, env_int, env_list, env_str, load_env

BASE_DIR = Path(__file__).resolve().parents[2]

# Load .env before reading settings.  Real environment variables take priority.
load_env(BASE_DIR / ".env")

# ---------------------------------------------------------------------------
# Offline guarantees (must be set before torch/transformers/chromadb imports).
# ---------------------------------------------------------------------------
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
os.environ.setdefault("HF_DATASETS_OFFLINE", "1")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("HF_HUB_DISABLE_IMPLICIT_TOKEN", "1")
os.environ.setdefault("DO_NOT_TRACK", "1")
os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")
os.environ.setdefault("CHROMA_TELEMETRY_ENABLED", "False")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
DATA_DIR = Path(env_str("DATA_DIR", str(BASE_DIR / "data"))).expanduser()
MODELS_DIR = Path(env_str("MODELS_DIR", str(BASE_DIR / "models"))).expanduser()
UPLOAD_DIR = DATA_DIR / "uploads"
INDEX_DIR = DATA_DIR / "indexes"
OCR_CACHE_DIR = DATA_DIR / "ocr_cache"
LOG_DIR = Path(env_str("LOG_DIR", str(BASE_DIR / "logs"))).expanduser()
RUNTIME_SETTINGS_FILE = Path(
    env_str("RUNTIME_SETTINGS_FILE", str(DATA_DIR / "runtime_settings.json"))
).expanduser()
SUPERVISOR_PID_FILE = Path(
    env_str("SUPERVISOR_PID_FILE", str(DATA_DIR / "run" / "supervisor.pid"))
).expanduser()

for _directory in (
    DATA_DIR,
    MODELS_DIR,
    UPLOAD_DIR,
    INDEX_DIR,
    OCR_CACHE_DIR,
    LOG_DIR,
    SUPERVISOR_PID_FILE.parent,
):
    _directory.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# Core
# ---------------------------------------------------------------------------
SECRET_KEY = env_str("DJANGO_SECRET_KEY", "dev-only-insecure-key-change-me")
DEBUG = env_bool("DJANGO_DEBUG", False)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", ("127.0.0.1", "localhost", "[::1]"))

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "apps.documents",
    "apps.ingestion",
    "apps.nlp",
    "apps.retrieval",
    "apps.qa",
    "apps.llm",
    "apps.ui",
    "apps.evaluation",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # WhiteNoise serves collected static files directly from gunicorn, so the
    # local deployment needs no second HTTP server or CDN.
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    # Pick a default language from the client country when the visitor has not
    # chosen one explicitly.  Fully local: proxy headers or a local GeoIP DB.
    "apps.ui.middleware.CountryLanguageMiddleware",
    "apps.ui.middleware.RuntimePreferencesMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Local login + inactivity timeout for every non-public route.
    "apps.ui.middleware.SessionAccessMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates", BASE_DIR / "apps" / "ui" / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "django.template.context_processors.i18n",
                "apps.ui.context_processors.ui_context",
            ],
        },
    }
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# ---------------------------------------------------------------------------
# Database (SQLite by default; suitable for a single local user)
# ---------------------------------------------------------------------------
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": Path(env_str("DJANGO_DB_PATH", str(DATA_DIR / "db.sqlite3"))),
        "OPTIONS": {
            "timeout": env_int("SQLITE_TIMEOUT_SECONDS", 30),
            "init_command": "PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON;",
        },
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------------------
# Authentication / sessions
# ---------------------------------------------------------------------------
# The project ships with a local login page.  ``install.sh`` creates the
# initial administrator, and every non-public page/API requires a session.
LOGIN_URL = "ui:login"
LOGIN_REDIRECT_URL = "ui:home"
LOGOUT_REDIRECT_URL = "ui:login"
LOGIN_REQUIRED = env_bool("LOGIN_REQUIRED", True)
IDLE_SESSION_TIMEOUT_SECONDS = env_int("IDLE_SESSION_TIMEOUT_SECONDS", 900)
SESSION_COOKIE_AGE = env_int("SESSION_COOKIE_AGE", 7 * 24 * 60 * 60)
SESSION_SAVE_EVERY_REQUEST = True
SESSION_EXPIRE_AT_BROWSER_CLOSE = False
# Routes that stay reachable without a session (login/logout itself, health
# probes, static files, the local admin and the post-Exit page).
LOGIN_EXEMPT_PREFIXES = env_list(
    "LOGIN_EXEMPT_PREFIXES",
    (
        "/login/",
        "/logout/",
        "/language/",
        "/health/",
        "/admin/",
        "/static/",
        "/media/",
        "/favicon.ico",
        "/stopped/",
    ),
)

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_TRUSTED_ORIGINS = env_list(
    "DJANGO_CSRF_TRUSTED_ORIGINS",
    ("http://127.0.0.1", "http://localhost"),
)

# ---------------------------------------------------------------------------
# Internationalisation
# ---------------------------------------------------------------------------
LANGUAGE_CODE = "en"
LANGUAGES = [("en", "English"), ("fa", "فارسی"), ("ar", "العربية")]
LOCALE_PATHS = [BASE_DIR / "locale"]
USE_I18N = True
USE_TZ = True
TIME_ZONE = env_str("DJANGO_TIME_ZONE", "UTC")

# Default language from the client's country.  No external request is made:
# a reverse proxy may provide the country in a header, or a local GeoLite2
# country database can be dropped in MODELS_DIR.  When the country is unknown,
# loopback/private (LAN) clients use LANGUAGE_DEFAULT_FOR_LOCAL_IP and public
# clients use LANGUAGE_DEFAULT_FOR_UNKNOWN_IP.  An explicit cookie always wins.
IP_LANGUAGE_DETECTION = env_bool("IP_LANGUAGE_DETECTION", True)
LANGUAGE_DEFAULT_FOR_LOCAL_IP = env_str("LANGUAGE_DEFAULT_FOR_LOCAL_IP", "fa")
LANGUAGE_DEFAULT_FOR_UNKNOWN_IP = env_str("LANGUAGE_DEFAULT_FOR_UNKNOWN_IP", "en")
COUNTRY_LANGUAGE_MAP = {
    "IR": "fa",
    "SA": "ar",
    "AE": "ar",
    "EG": "ar",
    "IQ": "ar",
    "JO": "ar",
    "KW": "ar",
    "QA": "ar",
    "BH": "ar",
    "OM": "ar",
    "YE": "ar",
    "SY": "ar",
    "LB": "ar",
    "PS": "ar",
    "LY": "ar",
    "TN": "ar",
    "DZ": "ar",
    "MA": "ar",
    "SD": "ar",
}
GEOIP_PATH = env_str("GEOIP_PATH", str(MODELS_DIR / "GeoLite2-Country.mmdb"))
COUNTRY_HEADER_NAMES = env_list(
    "COUNTRY_HEADER_NAMES",
    (
        "HTTP_CF_IPCOUNTRY",
        "HTTP_X_COUNTRY_CODE",
        "HTTP_X_GEOIP_COUNTRY",
        "HTTP_X_GEOIP_COUNTRY_CODE",
    ),
)

# ---------------------------------------------------------------------------
# Static and media files (all frontend assets are vendored locally)
# ---------------------------------------------------------------------------
STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "/media/"
MEDIA_ROOT = UPLOAD_DIR

# WhiteNoise: the collected STATIC_ROOT is authoritative under gunicorn.  Keep
# the browser cache short so `collectstatic` on every run.sh start is visible;
# ETag/Last-Modified still make revalidation cheap.  In DEBUG, also serve files
# from the static finders so a manual `runserver` needs no collectstatic.
WHITENOISE_MAX_AGE = env_int("WHITENOISE_MAX_AGE", 0)
WHITENOISE_AUTOREFRESH = env_bool("WHITENOISE_AUTOREFRESH", True)
WHITENOISE_USE_FINDERS = DEBUG

FILE_UPLOAD_MAX_MEMORY_SIZE = env_int("FILE_UPLOAD_MAX_MEMORY_SIZE", 2 * 1024 * 1024)
DATA_UPLOAD_MAX_MEMORY_SIZE = env_int("DATA_UPLOAD_MAX_MEMORY_SIZE", 512 * 1024 * 1024)
DATA_UPLOAD_MAX_NUMBER_FILES = env_int("DATA_UPLOAD_MAX_NUMBER_FILES", 50)
MAX_UPLOAD_SIZE = env_int("MAX_UPLOAD_SIZE", 200 * 1024 * 1024)
ALLOWED_UPLOAD_MIME_TYPES = env_list(
    "ALLOWED_UPLOAD_MIME_TYPES",
    (
        "application/pdf",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/epub+zip",
        "text/plain",
        "text/markdown",
        "text/csv",
        "text/html",
        "image/png",
        "image/jpeg",
        "image/tiff",
        "image/webp",
        "image/gif",
        "image/bmp",
    ),
)

# ---------------------------------------------------------------------------
# Project configuration (all overridable through .env)
# ---------------------------------------------------------------------------
OFFLINE_MODE = True
HOST = env_str("APP_HOST", "127.0.0.1")
PORT = env_int("APP_PORT", 8000)

# The UI Exit button only signals the run.sh supervisor (M11).  The endpoint is
# POST + CSRF protected and additionally accepts loopback clients only.
EXIT_SIGNAL_DELAY_SECONDS = env_float("EXIT_SIGNAL_DELAY_SECONDS", 0.35)
EXIT_ALLOWED_REMOTE_ADDRS = env_list(
    "EXIT_ALLOWED_REMOTE_ADDRS", ("127.0.0.1", "::1")
)

LLM_PROFILE = env_str("LLM_PROFILE", "small")
LLM_BACKEND = env_str("LLM_BACKEND", "llama_cpp")
LLM_MODEL_DIR = env_str("LLM_MODEL_DIR", str(MODELS_DIR / "llm"))
LLM_MODEL_PATH = env_str("LLM_MODEL_PATH", "")
LLM_MODEL_PATH_SMALL = env_str("LLM_MODEL_PATH_SMALL", "")
LLM_MODEL_PATH_MEDIUM = env_str("LLM_MODEL_PATH_MEDIUM", "")
LLM_MODEL_PATH_LARGE = env_str("LLM_MODEL_PATH_LARGE", "")
LLM_CONTEXT_SIZE = env_int("LLM_CONTEXT_SIZE", 4096)
LLM_THREADS = env_int("LLM_THREADS", max(1, (os.cpu_count() or 2) // 2))
LLM_TEMPERATURE = env_str("LLM_TEMPERATURE", "0.0")
LLM_TOP_P = env_str("LLM_TOP_P", "0.95")
LLM_REPEAT_PENALTY = env_str("LLM_REPEAT_PENALTY", "1.05")
LLM_MAX_TOKENS = env_int("LLM_MAX_TOKENS", 768)
LLM_SEED = env_int("LLM_SEED", -1)
LLM_GPU_LAYERS = env_int("LLM_GPU_LAYERS", 0)
LLM_BATCH_SIZE = env_int("LLM_BATCH_SIZE", 512)
LLM_CHAT_FORMAT = env_str("LLM_CHAT_FORMAT", "auto")
LLM_STOP_SEQUENCES = env_list("LLM_STOP_SEQUENCES", ("<|im_end|>",))
LLM_VERBOSE = env_bool("LLM_VERBOSE", False)
# Optional user-selected local model file (relative to the model directory).
LLM_LOCAL_MODEL = env_str("LLM_LOCAL_MODEL", "")

# Optional OpenAI-compatible online provider (disabled by default; offline
# remains the default). The API key is stored only in the owner-only runtime
# settings overlay and is never rendered back to the browser.
ONLINE_LLM_ENABLED = env_bool("ONLINE_LLM_ENABLED", False)
ONLINE_LLM_PROVIDER = env_str("ONLINE_LLM_PROVIDER", "")
ONLINE_LLM_BASE_URL = env_str("ONLINE_LLM_BASE_URL", "")
ONLINE_LLM_API_KEY = env_str("ONLINE_LLM_API_KEY", "")
ONLINE_LLM_MODEL = env_str("ONLINE_LLM_MODEL", "")
ONLINE_LLM_TIMEOUT = env_int("ONLINE_LLM_TIMEOUT", 60)

# Grounded QA / conversation / exam handling
QA_PROMPT_VERSION = env_str("QA_PROMPT_VERSION", "v1")
QA_MAX_HISTORY_TURNS = env_int("QA_MAX_HISTORY_TURNS", 6)
QA_HISTORY_CHARS = env_int("QA_HISTORY_CHARS", 3600)
QA_STRICT_VERIFICATION = env_bool("QA_STRICT_VERIFICATION", True)
QA_MAX_VERIFICATION_RETRIES = env_int("QA_MAX_VERIFICATION_RETRIES", 1)
QA_REQUIRE_SENTENCE_CITATIONS = env_bool("QA_REQUIRE_SENTENCE_CITATIONS", False)
QA_QUOTE_MIN_CHARS = env_int("QA_QUOTE_MIN_CHARS", 8)
QA_EXAM_ENABLED = env_bool("QA_EXAM_ENABLED", True)
QA_EXAM_TOP_K = env_int("QA_EXAM_TOP_K", 10)
QA_EXAM_MATCH_THRESHOLD = env_str("QA_EXAM_MATCH_THRESHOLD", "0.90")
QA_MAX_CONTEXT_SOURCES = env_int("QA_MAX_CONTEXT_SOURCES", 6)
QA_CONTEXT_SAFETY_TOKENS = env_int("QA_CONTEXT_SAFETY_TOKENS", 128)
# 0 = derive the evidence budget from LLM_CONTEXT_SIZE and LLM_MAX_TOKENS.
QA_CONTEXT_MAX_TOKENS = env_int("QA_CONTEXT_MAX_TOKENS", 0)
QA_DIRECT_MODE_ENABLED = env_bool("QA_DIRECT_MODE_ENABLED", True)
QA_MODEL_ONLY_MODE = env_bool("QA_MODEL_ONLY_MODE", False)
QA_REWRITE_MAX_TOKENS = env_int("QA_REWRITE_MAX_TOKENS", 96)
QA_REWRITE_MAX_CHARS = env_int("QA_REWRITE_MAX_CHARS", 320)

EMBEDDING_MODEL_PATH = env_str(
    "EMBEDDING_MODEL_PATH", str(MODELS_DIR / "bge-m3")
)
RERANKER_MODEL_PATH = env_str(
    "RERANKER_MODEL_PATH", str(MODELS_DIR / "bge-reranker-v2-m3")
)

# Retrieval / indexes. `auto` uses the local model only when it is installed;
# it never substitutes the deterministic hash backend.
RETRIEVAL_EMBEDDING_BACKEND = env_str("RETRIEVAL_EMBEDDING_BACKEND", "auto")
RETRIEVAL_HASH_DIMENSION = env_int("RETRIEVAL_HASH_DIMENSION", 384)
RETRIEVAL_DEVICE = env_str("RETRIEVAL_DEVICE", "cpu")
RETRIEVAL_EMBEDDING_BATCH_SIZE = env_int("RETRIEVAL_EMBEDDING_BATCH_SIZE", 16)
RETRIEVAL_RERANKER_BACKEND = env_str("RETRIEVAL_RERANKER_BACKEND", "auto")
RETRIEVAL_RERANKER_BATCH_SIZE = env_int("RETRIEVAL_RERANKER_BATCH_SIZE", 16)
RETRIEVAL_RERANKER_MAX_LENGTH = env_int("RETRIEVAL_RERANKER_MAX_LENGTH", 1024)
RETRIEVAL_FAISS_INDEX_PATH = env_str(
    "RETRIEVAL_FAISS_INDEX_PATH", str(INDEX_DIR / "faiss" / "chunks.faiss")
)
Path(RETRIEVAL_FAISS_INDEX_PATH).expanduser().parent.mkdir(parents=True, exist_ok=True)
RETRIEVAL_TOP_K = env_int("RETRIEVAL_TOP_K", 20)
RETRIEVAL_RERANK_TOP_K = env_int("RETRIEVAL_RERANK_TOP_K", 8)
RETRIEVAL_RERANK_CANDIDATES = env_int("RETRIEVAL_RERANK_CANDIDATES", 40)
RETRIEVAL_MIN_SCORE = env_str("RETRIEVAL_MIN_SCORE", "0.0")
RETRIEVAL_RRF_K = env_int("RETRIEVAL_RRF_K", 60)
RETRIEVAL_DENSE_WEIGHT = env_str("RETRIEVAL_DENSE_WEIGHT", "1.0")
RETRIEVAL_LEXICAL_WEIGHT = env_str("RETRIEVAL_LEXICAL_WEIGHT", "1.0")
RETRIEVAL_MAX_QUERY_VARIANTS = env_int("RETRIEVAL_MAX_QUERY_VARIANTS", 12)
RETRIEVAL_MIN_COVERAGE = env_str("RETRIEVAL_MIN_COVERAGE", "0.30")
RETRIEVAL_CONFIDENCE_THRESHOLD = env_str(
    "RETRIEVAL_CONFIDENCE_THRESHOLD", "0.35"
)
RETRIEVAL_MIN_HITS = env_int("RETRIEVAL_MIN_HITS", 1)
RETRIEVAL_CONTEXT_MAX_TOKENS = env_int("RETRIEVAL_CONTEXT_MAX_TOKENS", 3000)
CHUNK_TARGET_TOKENS = env_int("CHUNK_TARGET_TOKENS", 500)
CHUNK_MAX_TOKENS = env_int("CHUNK_MAX_TOKENS", 650)
CHUNK_MIN_TOKENS = env_int("CHUNK_MIN_TOKENS", 60)
CHUNK_OVERLAP_RATIO = env_str("CHUNK_OVERLAP_RATIO", "0.12")
CHUNK_PARENT_TARGET_TOKENS = env_int("CHUNK_PARENT_TARGET_TOKENS", 1400)
CHUNK_QUESTION_MAX_TOKENS = env_int("CHUNK_QUESTION_MAX_TOKENS", 1200)
CHUNK_INCLUDE_HEADINGS = env_bool("CHUNK_INCLUDE_HEADINGS", True)
CHUNK_TOKENIZER_PATH = env_str("CHUNK_TOKENIZER_PATH", "")

OCR_LANGUAGES = env_str("OCR_LANGUAGES", "fas+ara+eng")
OCR_DPI = env_int("OCR_DPI", 300)
OCR_MIN_CONFIDENCE = env_int("OCR_MIN_CONFIDENCE", 55)
OCR_ENABLED = env_bool("OCR_ENABLED", True)
OCR_EMBEDDED_IMAGES = env_bool("OCR_EMBEDDED_IMAGES", True)
OCR_MIN_IMAGE_WIDTH = env_int("OCR_MIN_IMAGE_WIDTH", 80)
OCR_MIN_IMAGE_HEIGHT = env_int("OCR_MIN_IMAGE_HEIGHT", 40)
OCR_MIN_IMAGE_BYTES = env_int("OCR_MIN_IMAGE_BYTES", 1024)
OCR_PAGE_PSM = env_int("OCR_PAGE_PSM", 3)
OCR_IMAGE_PSM = env_int("OCR_IMAGE_PSM", 6)
OCR_AUTO_ROTATE = env_bool("OCR_AUTO_ROTATE", True)
OCR_BINARIZE = env_bool("OCR_BINARIZE", False)
OCR_MAX_IMAGE_PIXELS = env_int("OCR_MAX_IMAGE_PIXELS", 40_000_000)

# Extraction quality / structure
PDF_TEXT_QUALITY_THRESHOLD = env_float("PDF_TEXT_QUALITY_THRESHOLD", 0.55)
PDF_REPAIR_REVERSAL = env_bool("PDF_REPAIR_REVERSAL", True)
PDF_OCR_FALLBACK = env_bool("PDF_OCR_FALLBACK", True)
PDF_MAX_PAGES = env_int("PDF_MAX_PAGES", 0)
TABLE_ROWS_PER_BLOCK = env_int("TABLE_ROWS_PER_BLOCK", 40)
EXTRACTION_REPAIR_PERSIAN_SPACING = env_bool(
    "EXTRACTION_REPAIR_PERSIAN_SPACING", False
)
EXTRACTION_LANGUAGE_MIN_CHARS = env_int("EXTRACTION_LANGUAGE_MIN_CHARS", 12)
EXTRACTION_MAX_REPORT_PAGES = env_int("EXTRACTION_MAX_REPORT_PAGES", 500)
EXTRACTION_STORE_DIR = Path(
    env_str("EXTRACTION_STORE_DIR", str(INDEX_DIR / "extracted"))
).expanduser()
EXTRACTION_STORE_DIR.mkdir(parents=True, exist_ok=True)

# Background ingestion jobs (DB-backed queue; no Redis)
JOB_MAX_ATTEMPTS = env_int("JOB_MAX_ATTEMPTS", 3)
JOB_RETRY_BACKOFF_SECONDS = env_int("JOB_RETRY_BACKOFF_SECONDS", 30)
JOB_RETRY_BACKOFF_MAX_SECONDS = env_int("JOB_RETRY_BACKOFF_MAX_SECONDS", 600)
JOB_STALE_SECONDS = env_int("JOB_STALE_SECONDS", 1800)
JOB_POLL_INTERVAL = env_float("JOB_POLL_INTERVAL", 1.0)

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "{asctime} {levelname} {name} {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
        "file": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": str(LOG_DIR / "app.log"),
            "maxBytes": 5 * 1024 * 1024,
            "backupCount": 3,
            "formatter": "verbose",
            "encoding": "utf-8",
        },
    },
    "root": {
        "handlers": ["console", "file"],
        "level": env_str("LOG_LEVEL", "INFO"),
    },
    "loggers": {
        "django.request": {
            "handlers": ["console", "file"],
            "level": "WARNING",
            "propagate": False,
        },
        "apps": {
            "handlers": ["console", "file"],
            "level": env_str("APP_LOG_LEVEL", "INFO"),
            "propagate": False,
        },
    },
}

MESSAGE_STORAGE = "django.contrib.messages.storage.session.SessionStorage"
