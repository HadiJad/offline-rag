# Configuration reference

All settings are environment variables, loaded from `.env` (existing process
environment wins). Defaults are safe for a local single-user install.

| Variable | Default | Description |
|---|---|---|
| `DJANGO_SETTINGS_MODULE` | `config.settings.dev` | Settings profile: `dev`, `prod`, `test` |
| `DJANGO_SECRET_KEY` | dev placeholder | **Required** for `prod`; long random string |
| `DJANGO_DEBUG` | `0` (base) / `1` (dev) | Debug mode |
| `DJANGO_ALLOWED_HOSTS` | `127.0.0.1,localhost,[::1]` | Comma-separated hosts |
| `DJANGO_TIME_ZONE` | `UTC` | Django time zone |
| `DJANGO_DB_PATH` | `./data/db.sqlite3` | SQLite file path |
| `MAX_UPLOAD_SIZE` | `209715200` (200 MiB) | Maximum accepted upload bytes |
| `ALLOWED_UPLOAD_MIME_TYPES` | PDF/DOCX/PPTX/XLSX/EPUB/text/CSV/HTML/images | Comma-separated content-sniffed MIME allow-list |
| `DATA_DIR` | `./data` | Uploads, indexes, OCR cache, DB |
| `MODELS_DIR` | `./models` | Local model files (gitignored) |
| `LOG_DIR` | `./logs` | Rotating log files |
| `LLM_PROFILE` | `small` | `small`, `medium`, `large` |
| `LLM_BACKEND` | `llama_cpp` | `LLMBackend` implementation |
| `LLM_MODEL_PATH` | empty | Explicit GGUF path; empty = profile default |
| `LLM_CONTEXT_SIZE` | `4096` | Context window tokens |
| `LLM_THREADS` | half of CPUs | CPU threads |
| `LLM_TEMPERATURE` | `0.0` | Generation temperature (grounding) |
| `LLM_GPU_LAYERS` | `0` | Layers offloaded to GPU; 0 = CPU |
| `EMBEDDING_MODEL_PATH` | `./models/bge-m3` | Local embedding model directory |
| `RERANKER_MODEL_PATH` | `./models/bge-reranker-v2-m3` | Local reranker directory |
| `RETRIEVAL_TOP_K` | `20` | Dense/lexical candidate count |
| `RETRIEVAL_RERANK_TOP_K` | `8` | Chunks kept after reranking |
| `RETRIEVAL_MIN_SCORE` | `0.0` | Evidence sufficiency threshold (tuned in M12) |
| `CHUNK_TARGET_TOKENS` | `500` | Target chunk size in embedding tokens |
| `CHUNK_OVERLAP_RATIO` | `0.12` | Overlap fraction |
| `OCR_LANGUAGES` | `fas+ara+eng` | Tesseract language string |
| `OCR_DPI` | `300` | Rasterization DPI for scanned pages |
| `OCR_MIN_CONFIDENCE` | `55` | Below this, flag low-confidence OCR |
| `LOG_LEVEL` | `INFO` | Root log level |
| `APP_LOG_LEVEL` | `INFO` | Application logger level |

## Offline flags (forced at import)

`HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, `HF_DATASETS_OFFLINE=1`,
`HF_HUB_DISABLE_TELEMETRY=1`, `DO_NOT_TRACK=1`, `ANONYMIZED_TELEMETRY=False`,
`CHROMA_TELEMETRY_ENABLED=False`, `TOKENIZERS_PARALLELISM=false`.

These are set with `os.environ.setdefault` before any ML library import, so a
user cannot accidentally enable hub access without editing code.
