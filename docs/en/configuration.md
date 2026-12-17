# Configuration reference

All settings are environment variables, loaded from `.env` (existing process
environment wins). Defaults are safe for a local single-user install.

| Variable | Default | Description |
|---|---|---|
| `DJANGO_SETTINGS_MODULE` | `config.settings.prod` | Settings profile: `dev`, `prod`, `test` |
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
| `LLM_BACKEND` | `llama_cpp` | `LLMBackend` implementation (`disabled` accepted) |
| `LLM_MODEL_DIR` | `./models/llm` | Directory searched for profile GGUF files |
| `LLM_MODEL_PATH` | empty | Global local GGUF path; empty = profile default |
| `LLM_MODEL_PATH_SMALL` / `_MEDIUM` / `_LARGE` | empty | Per-profile local GGUF override |
| `LLM_CONTEXT_SIZE` | `4096` | Context window tokens |
| `LLM_THREADS` | half of CPUs | CPU threads |
| `LLM_TEMPERATURE` | `0.0` | Generation temperature (grounding) |
| `LLM_TOP_P` | `0.95` | Nucleus sampling |
| `LLM_REPEAT_PENALTY` | `1.05` | Repetition penalty |
| `LLM_MAX_TOKENS` | `768` | Default answer token budget |
| `LLM_SEED` | `-1` | Deterministic seed; -1 = runtime default |
| `LLM_GPU_LAYERS` | `0` | Layers offloaded to GPU; 0 = CPU |
| `LLM_BATCH_SIZE` | `512` | llama.cpp prompt batch size |
| `LLM_CHAT_FORMAT` | `auto` | `auto` (GGUF template), `chatml`, `plain` |
| `LLM_STOP_SEQUENCES` | `<|im_end|>` | Comma-separated stop strings |
| `LLM_VERBOSE` | `0` | llama.cpp native logging |
| `QA_PROMPT_VERSION` | `v1` | Versioned prompt template |
| `QA_MAX_HISTORY_TURNS` | `6` | Answered turns used as conversation memory |
| `QA_HISTORY_CHARS` | `3600` | Rendered history character cap |
| `QA_STRICT_VERIFICATION` | `1` | Withhold answers that fail citation/quote checks |
| `QA_MAX_VERIFICATION_RETRIES` | `1` | Regeneration attempts with feedback |
| `QA_REQUIRE_SENTENCE_CITATIONS` | `0` | Flag long factual sentences without inline citations |
| `QA_QUOTE_MIN_CHARS` | `8` | Minimum normalized quote length |
| `QA_EXAM_ENABLED` | `1` | Question-bank lookup |
| `QA_EXAM_TOP_K` | `10` | Question-chunk candidates |
| `QA_EXAM_MATCH_THRESHOLD` | `0.90` | Minimum fuzzy question similarity |
| `QA_MAX_CONTEXT_SOURCES` | `6` | Maximum evidence blocks sent to the model |
| `QA_CONTEXT_SAFETY_TOKENS` | `128` | Reserved context margin |
| `QA_CONTEXT_MAX_TOKENS` | `0` | Extra evidence cap; 0 = derive from LLM settings |
| `QA_DIRECT_MODE_ENABLED` | `1` | Allow confirmed direct-model mode |
| `QA_MODEL_ONLY_MODE` | `0` | Answer only with the model, skipping document retrieval and exams |
| `QA_REWRITE_MAX_TOKENS` | `96` | Follow-up rewrite output budget |
| `QA_REWRITE_MAX_CHARS` | `320` | Accepted rewrite length |
| `EMBEDDING_MODEL_PATH` | `./models/bge-m3` | Local embedding model directory |
| `RERANKER_MODEL_PATH` | `./models/bge-reranker-v2-m3` | Local reranker directory |
| `RETRIEVAL_EMBEDDING_BACKEND` | `auto` | `auto`, `local`, `hash` (dev/tests) or `disabled`; `auto` never hashes |
| `RETRIEVAL_RERANKER_BACKEND` | `auto` | `auto`, `local`, `heuristic` (tests) or `disabled` |
| `RETRIEVAL_DEVICE` | `cpu` | Embedding/reranker device: `cpu`, `cuda`, `mps` |
| `RETRIEVAL_EMBEDDING_BATCH_SIZE` | `16` | Documents per embedding batch |
| `RETRIEVAL_RERANKER_BATCH_SIZE` | `16` | Reranker batch size |
| `RETRIEVAL_RERANKER_MAX_LENGTH` | `1024` | Reranker maximum sequence length |
| `RETRIEVAL_FAISS_INDEX_PATH` | `./data/indexes/faiss/chunks.faiss` | Dense index file (sidecar/lock beside it) |
| `RETRIEVAL_HASH_DIMENSION` | `384` | Dimension of the explicit dev `hash` backend |
| `RETRIEVAL_TOP_K` | `20` | Dense/lexical candidate count |
| `RETRIEVAL_RERANK_TOP_K` | `8` | Chunks kept after reranking |
| `RETRIEVAL_RERANK_CANDIDATES` | `40` | Maximum chunks scored by the reranker |
| `RETRIEVAL_MIN_SCORE` | `0.0` | Drop dense candidates below this cosine score |
| `RETRIEVAL_RRF_K` | `60` | Reciprocal Rank Fusion constant |
| `RETRIEVAL_DENSE_WEIGHT` | `1.0` | RRF weight for dense ranks |
| `RETRIEVAL_LEXICAL_WEIGHT` | `1.0` | RRF weight for lexical ranks |
| `RETRIEVAL_MAX_QUERY_VARIANTS` | `12` | Maximum normalized query variants |
| `RETRIEVAL_MIN_COVERAGE` | `0.30` | Minimum top-chunk query-term coverage |
| `RETRIEVAL_CONFIDENCE_THRESHOLD` | `0.35` | Minimum evidence confidence (verified in M12; retained) |
| `RETRIEVAL_MIN_HITS` | `1` | Minimum hits for sufficient evidence |
| `RETRIEVAL_CONTEXT_MAX_TOKENS` | `3000` | Total parent/neighbour context budget |
| `CHUNK_TARGET_TOKENS` | `500` | Target chunk size in embedding tokens |
| `CHUNK_MAX_TOKENS` | `650` | Hard maximum before starting a new chunk |
| `CHUNK_MIN_TOKENS` | `60` | Merge tiny chunks below this when possible |
| `CHUNK_OVERLAP_RATIO` | `0.12` | Overlap fraction |
| `CHUNK_PARENT_TARGET_TOKENS` | `1400` | Maximum parent-section size |
| `CHUNK_QUESTION_MAX_TOKENS` | `1200` | Question+options integrity bound |
| `CHUNK_INCLUDE_HEADINGS` | `1` | Keep standalone heading chunks |
| `CHUNK_TOKENIZER_PATH` | empty | Optional local tokenizer directory |
| `OCR_LANGUAGES` | `fas+ara+eng` | Tesseract language string |
| `TESSDATA_PREFIX` | unset | Directory containing `*.traineddata`; `run.sh` sets `MODELS_DIR/tessdata` when present |
| `OCR_DPI` | `300` | Rasterization DPI for scanned pages |
| `OCR_MIN_CONFIDENCE` | `55` | Below this, flag low-confidence OCR |
| `OCR_ENABLED` | `1` | Master OCR switch |
| `OCR_EMBEDDED_IMAGES` | `1` | OCR images inside PDF/DOCX/PPTX |
| `OCR_MIN_IMAGE_WIDTH` / `OCR_MIN_IMAGE_HEIGHT` / `OCR_MIN_IMAGE_BYTES` | `80` / `40` / `1024` | Skip tiny embedded images |
| `OCR_PAGE_PSM` / `OCR_IMAGE_PSM` | `3` / `6` | Tesseract page-segmentation modes |
| `OCR_AUTO_ROTATE` | `1` | Use OSD orientation detection |
| `OCR_BINARIZE` | `0` | Adaptive binarization (off by default) |
| `OCR_MAX_IMAGE_PIXELS` | `40000000` | Decompression-bomb guard |
| `PDF_TEXT_QUALITY_THRESHOLD` | `0.55` | OCR fallback below this text-layer score |
| `PDF_REPAIR_REVERSAL` | `1` | Try reversal repair before OCR |
| `PDF_OCR_FALLBACK` | `1` | OCR damaged/empty PDF pages |
| `PDF_MAX_PAGES` | `0` | Page limit (0 = all) |
| `TABLE_ROWS_PER_BLOCK` | `40` | Rows per table block |
| `EXTRACTION_REPAIR_PERSIAN_SPACING` | `0` | Off by default (can damage valid text) |
| `EXTRACTION_LANGUAGE_MIN_CHARS` | `12` | Minimum text for language detection |
| `EXTRACTION_MAX_REPORT_PAGES` | `500` | Page details stored in the report |
| `EXTRACTION_STORE_DIR` | `data/indexes/extracted` | Extraction cache directory |
| `JOB_MAX_ATTEMPTS` | `3` | Attempts before an ingestion job fails permanently |
| `JOB_RETRY_BACKOFF_SECONDS` | `30` | Base retry backoff |
| `JOB_RETRY_BACKOFF_MAX_SECONDS` | `600` | Retry backoff cap |
| `JOB_STALE_SECONDS` | `1800` | Heartbeat age before crash recovery |
| `JOB_POLL_INTERVAL` | `1.0` | Worker idle polling interval |
| `LOG_LEVEL` | `INFO` | Root log level |
| `APP_LOG_LEVEL` | `INFO` | Application logger level |
| `APP_HOST` / `APP_PORT` | `127.0.0.1` / `8000` | Loopback UI bind address used by the run script |
| `WHITENOISE_MAX_AGE` | `0` | Browser cache seconds for collected static files (0 = revalidate) |
| `RUNTIME_SETTINGS_FILE` | `data/runtime_settings.json` | Validated settings-page overlay |
| `SUPERVISOR_PID_FILE` | `data/run/supervisor.pid` | PID signalled by the Exit button |
| `EXIT_SIGNAL_DELAY_SECONDS` | `0.35` | Delay before the supervisor receives `SIGTERM` |
| `EXIT_ALLOWED_REMOTE_ADDRS` | `127.0.0.1,::1` | Loopback addresses allowed to call Exit |

## Lifecycle overrides (`scripts/run.sh` / `stop.sh`)

These are read by the shell scripts only, not by Django. Command-line flags win.

| Variable | Default | Description |
|---|---|---|
| `RUN_DIR` | directory of `SUPERVISOR_PID_FILE` | Holds `web.pid`, `worker.pid`, the lock |
| `RUN_LOG_DIR` | `LOG_DIR` | Overrides the web/worker log directory |
| `STOP_TIMEOUT_SECONDS` | `20` | Grace period before child `SIGKILL` in `run.sh` |
| `RUN_START_DELAY_SECONDS` | `1` | Startup check delay |
| `RUN_WEB_WORKERS` / `RUN_WEB_THREADS` | `1` / `8` | gunicorn process/thread counts |
| `RUN_WEB_TIMEOUT` / `RUN_WEB_GRACEFUL_TIMEOUT` | `300` / `15` | gunicorn request/graceful timeouts |
| `WEB_COMMAND` / `WORKER_COMMAND` | empty | Replace the child commands (advanced/testing) |

## Offline flags (forced at import)

`HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, `HF_DATASETS_OFFLINE=1`,
`HF_HUB_DISABLE_TELEMETRY=1`, `DO_NOT_TRACK=1`, `ANONYMIZED_TELEMETRY=False`,
`CHROMA_TELEMETRY_ENABLED=False`, `TOKENIZERS_PARALLELISM=false`.

These are set with `os.environ.setdefault` before any ML library import, so a
user cannot accidentally enable hub access without editing code.
