# مرجع پیکربندی

همهٔ تنظیمات از طریق متغیرهای محیطی و فایل `.env` خوانده می‌شوند (متغیر محیطی
موجود اولویت دارد). پیش‌فرض‌ها برای نصب محلی تک‌کاربره ایمن‌اند.

| متغیر | پیش‌فرض | توضیح |
|---|---|---|
| `DJANGO_SETTINGS_MODULE` | `config.settings.prod` | پروفایل تنظیمات: `dev`، `prod`، `test` |
| `DJANGO_SECRET_KEY` | مقدار موقت توسعه | برای `prod` **الزامی**؛ رشتهٔ تصادفی بلند |
| `DJANGO_DEBUG` | `0` (پایه) / `1` (توسعه) | حالت اشکال‌زدایی |
| `DJANGO_ALLOWED_HOSTS` | `127.0.0.1,localhost,[::1]` | میزبان‌های مجاز با کاما |
| `DJANGO_TIME_ZONE` | `UTC` | منطقهٔ زمانی جنگو |
| `DJANGO_DB_PATH` | `./data/db.sqlite3` | مسیر فایل SQLite |
| `MAX_UPLOAD_SIZE` | `209715200` (۲۰۰ مگابایت) | حداکثر بایت پذیرفته‌شده برای بارگذاری |
| `ALLOWED_UPLOAD_MIME_TYPES` | PDF/DOCX/PPTX/XLSX/EPUB/متن/CSV/HTML/تصویر | فهرست مجاز MIME تشخیص‌داده‌شده از محتوا |
| `DATA_DIR` | `./data` | بارگذاری‌ها، نمایه‌ها، کش OCR، پایگاه داده |
| `MODELS_DIR` | `./models` | فایل‌های مدل محلی (خارج از گیت) |
| `LOG_DIR` | `./logs` | فایل‌های گزارش چرخشی |
| `LLM_PROFILE` | `small` | `small`، `medium`، `large` |
| `LLM_BACKEND` | `llama_cpp` | پیاده‌سازی `LLMBackend` (`disabled` هم پذیرفته می‌شود) |
| `LLM_MODEL_DIR` | `./models/llm` | پوشهٔ جست‌وجوی GGUF پروفایل |
| `LLM_MODEL_PATH` | خالی | مسیر کلی GGUF محلی؛ خالی = پیش‌فرض پروفایل |
| `LLM_MODEL_PATH_SMALL` / `_MEDIUM` / `_LARGE` | خالی | بازنویسی فایل محلی هر پروفایل |
| `LLM_CONTEXT_SIZE` | `4096` | پنجرهٔ زمینه بر حسب توکن |
| `LLM_THREADS` | نصف هسته‌ها | تعداد رشته‌های CPU |
| `LLM_TEMPERATURE` | `0.0` | دمای تولید (مستندمحوری) |
| `LLM_TOP_P` | `0.95` | نمونه‌گیری هسته‌ای |
| `LLM_REPEAT_PENALTY` | `1.05` | جریمهٔ تکرار |
| `LLM_MAX_TOKENS` | `768` | بودجهٔ پیش‌فرض توکن پاسخ |
| `LLM_SEED` | `-1` | بذر قطعی؛ ‎-1 = پیش‌فرض runtime |
| `LLM_GPU_LAYERS` | `0` | لایه‌های روی GPU؛ صفر = CPU |
| `LLM_BATCH_SIZE` | `512` | اندازهٔ دستهٔ پرامپت llama.cpp |
| `LLM_CHAT_FORMAT` | `auto` | `auto` (قالب GGUF)، `chatml`، `plain` |
| `LLM_STOP_SEQUENCES` | `<|im_end|>` | دنباله‌های توقف جداشده با کاما |
| `LLM_VERBOSE` | `0` | گزارش بومی llama.cpp |
| `QA_PROMPT_VERSION` | `v1` | قالب پرامپت نسخه‌دار |
| `QA_MAX_HISTORY_TURNS` | `6` | نوبت‌های پاسخ‌داده برای حافظهٔ گفتگو |
| `QA_HISTORY_CHARS` | `3600` | سقف نویسهٔ تاریخچهٔ رندرشده |
| `QA_STRICT_VERIFICATION` | `1` | ارائه نکردن پاسخ ناموفق در بررسی ارجاع/نقل‌قول |
| `QA_MAX_VERIFICATION_RETRIES` | `1` | تلاش‌های تولید دوباره با بازخورد |
| `QA_REQUIRE_SENTENCE_CITATIONS` | `0` | علامت‌زدن جمله‌های بلند بدون ارجاع درون‌متنی |
| `QA_QUOTE_MIN_CHARS` | `8` | حداقل طول نقل‌قول نرمال‌شده |
| `QA_EXAM_ENABLED` | `1` | جست‌وجوی بانک پرسش |
| `QA_EXAM_TOP_K` | `10` | نامزدهای قطعهٔ پرسش |
| `QA_EXAM_MATCH_THRESHOLD` | `0.90` | حداقل شباهت فازی پرسش |
| `QA_MAX_CONTEXT_SOURCES` | `6` | حداکثر بلوک شواهد ارسالی به مدل |
| `QA_CONTEXT_SAFETY_TOKENS` | `128` | حاشیهٔ ایمنی زمینه |
| `QA_CONTEXT_MAX_TOKENS` | `0` | سقف اضافی شواهد؛ ۰ = مشتق از تنظیمات LLM |
| `QA_DIRECT_MODE_ENABLED` | `1` | اجازهٔ حالت مستقیم تأییدشده |
| `QA_MODEL_ONLY_MODE` | `0` | پاسخ فقط از مدل، بدون بازیابی سند و بانک پرسش |
| `QA_REWRITE_MAX_TOKENS` | `96` | بودجهٔ خروجی بازنویسی پرسش پیرو |
| `QA_REWRITE_MAX_CHARS` | `320` | سقف طول بازنویسی پذیرفته‌شده |
| `EMBEDDING_MODEL_PATH` | `./models/bge-m3` | پوشهٔ مدل امبدینگ محلی |
| `RERANKER_MODEL_PATH` | `./models/bge-reranker-v2-m3` | پوشهٔ رتبه‌بند محلی |
| `RETRIEVAL_EMBEDDING_BACKEND` | `auto` | `auto`، `local`، `hash` (توسعه/آزمون) یا `disabled`؛ `auto` هرگز hash نمی‌شود |
| `RETRIEVAL_RERANKER_BACKEND` | `auto` | `auto`، `local`، `heuristic` (آزمون) یا `disabled` |
| `RETRIEVAL_DEVICE` | `cpu` | دستگاه امبدینگ/رتبه‌بند: `cpu`، `cuda`، `mps` |
| `RETRIEVAL_EMBEDDING_BATCH_SIZE` | `16` | تعداد سند در هر دستهٔ امبدینگ |
| `RETRIEVAL_RERANKER_BATCH_SIZE` | `16` | اندازهٔ دستهٔ رتبه‌بند |
| `RETRIEVAL_RERANKER_MAX_LENGTH` | `1024` | حداکثر طول دنبالهٔ رتبه‌بند |
| `RETRIEVAL_FAISS_INDEX_PATH` | `./data/indexes/faiss/chunks.faiss` | فایل نمایهٔ برداری (فایل کنارِ/قفل در همین مسیر) |
| `RETRIEVAL_HASH_DIMENSION` | `384` | ابعاد بک‌اند صریح `hash` برای توسعه |
| `RETRIEVAL_TOP_K` | `20` | تعداد نامزدهای برداری/واژگانی |
| `RETRIEVAL_RERANK_TOP_K` | `8` | قطعه‌های باقی‌مانده پس از رتبه‌بندی |
| `RETRIEVAL_RERANK_CANDIDATES` | `40` | حداکثر قطعه‌های امتیازگرفته از رتبه‌بند |
| `RETRIEVAL_MIN_SCORE` | `0.0` | حذف نامزدهای برداری با شباهت کسینوسی کمتر از این مقدار |
| `RETRIEVAL_RRF_K` | `60` | ثابت ادغام رتبهٔ متقابل |
| `RETRIEVAL_DENSE_WEIGHT` | `1.0` | وزن رتبه‌های برداری در RRF |
| `RETRIEVAL_LEXICAL_WEIGHT` | `1.0` | وزن رتبه‌های واژگانی در RRF |
| `RETRIEVAL_MAX_QUERY_VARIANTS` | `12` | حداکثر گونه‌های نرمال‌شدهٔ پرسش |
| `RETRIEVAL_MIN_COVERAGE` | `0.30` | حداقل پوشش واژه‌های پرسش در قطعهٔ نخست |
| `RETRIEVAL_CONFIDENCE_THRESHOLD` | `0.35` | حداقل اطمینان شواهد (سنجیده و حفظ‌شده در گام ۱۲) |
| `RETRIEVAL_MIN_HITS` | `1` | حداقل نتایج برای کفایت شواهد |
| `RETRIEVAL_CONTEXT_MAX_TOKENS` | `3000` | بودجهٔ کل زمینهٔ والد/همسایه |
| `CHUNK_TARGET_TOKENS` | `500` | اندازهٔ هدف قطعه بر حسب توکن امبدینگ |
| `CHUNK_MAX_TOKENS` | `650` | حداکثر سخت پیش از شروع قطعهٔ جدید |
| `CHUNK_MIN_TOKENS` | `60` | ادغام قطعه‌های کوچک‌تر در صورت امکان |
| `CHUNK_OVERLAP_RATIO` | `0.12` | نسبت هم‌پوشانی |
| `CHUNK_PARENT_TARGET_TOKENS` | `1400` | حداکثر اندازهٔ بخش والد |
| `CHUNK_QUESTION_MAX_TOKENS` | `1200` | کران یکپارچگی پرسش+گزینه‌ها |
| `CHUNK_INCLUDE_HEADINGS` | `1` | نگه‌داشتن قطعه‌های سرتیتر مستقل |
| `CHUNK_TOKENIZER_PATH` | خالی | پوشهٔ اختیاری توکنایزر محلی |
| `OCR_LANGUAGES` | `fas+ara+eng` | رشتهٔ زبان Tesseract |
| `TESSDATA_PREFIX` | تنظیم‌نشده | پوشهٔ شامل `*.traineddata`؛ `run.sh` در صورت وجود `MODELS_DIR/tessdata` را تنظیم می‌کند |
| `OCR_DPI` | `300` | DPI رستر کردن صفحات اسکن‌شده |
| `OCR_MIN_CONFIDENCE` | `55` | پایین‌تر از این مقدار، OCR کم‌اطمینان علامت می‌خورد |
| `OCR_ENABLED` | `1` | کلید اصلی OCR |
| `OCR_EMBEDDED_IMAGES` | `1` | OCR تصاویر داخل PDF/DOCX/PPTX |
| `OCR_MIN_IMAGE_WIDTH` / `OCR_MIN_IMAGE_HEIGHT` / `OCR_MIN_IMAGE_BYTES` | `80` / `40` / `1024` | رد کردن تصاویر جاسازی‌شدهٔ ریز |
| `OCR_PAGE_PSM` / `OCR_IMAGE_PSM` | `3` / `6` | حالت‌های قطعه‌بندی صفحهٔ Tesseract |
| `OCR_AUTO_ROTATE` | `1` | تشخیص جهت با OSD |
| `OCR_BINARIZE` | `0` | دودویی‌سازی تطبیقی (پیش‌فرض خاموش) |
| `OCR_MAX_IMAGE_PIXELS` | `40000000` | محافظ بمب فشرده‌سازی |
| `PDF_TEXT_QUALITY_THRESHOLD` | `0.55` | OCR جایگزین زیر این امتیاز لایهٔ متن |
| `PDF_REPAIR_REVERSAL` | `1` | تلاش ترمیم معکوس‌شدگی پیش از OCR |
| `PDF_OCR_FALLBACK` | `1` | OCR صفحه‌های خراب/خالی PDF |
| `PDF_MAX_PAGES` | `0` | محدودیت صفحه (۰ = همه) |
| `TABLE_ROWS_PER_BLOCK` | `40` | سطر در هر بلوک جدول |
| `EXTRACTION_REPAIR_PERSIAN_SPACING` | `0` | پیش‌فرض خاموش (می‌تواند متن معتبر را خراب کند) |
| `EXTRACTION_LANGUAGE_MIN_CHARS` | `12` | حداقل متن برای تشخیص زبان |
| `EXTRACTION_MAX_REPORT_PAGES` | `500` | جزئیات صفحهٔ ذخیره‌شده در گزارش |
| `EXTRACTION_STORE_DIR` | `data/indexes/extracted` | پوشهٔ حافظهٔ نهان استخراج |
| `JOB_MAX_ATTEMPTS` | `3` | تلاش‌ها پیش از شکست دائمی کار استخراج |
| `JOB_RETRY_BACKOFF_SECONDS` | `30` | پایهٔ عقب‌نشینی تلاش دوباره |
| `JOB_RETRY_BACKOFF_MAX_SECONDS` | `600` | سقف عقب‌نشینی |
| `JOB_STALE_SECONDS` | `1800` | سن ضربان پیش از بازیابی خرابی |
| `JOB_POLL_INTERVAL` | `1.0` | فاصلهٔ polling بیکاری کارگر |
| `LOG_LEVEL` | `INFO` | سطح گزارش ریشه |
| `APP_LOG_LEVEL` | `INFO` | سطح گزارش برنامه |
| `APP_HOST` / `APP_PORT` | `127.0.0.1` / `8000` | نشانی loopback رابط برای اسکریپت اجرا |
| `WHITENOISE_MAX_AGE` | `0` | ثانیهٔ کش مرورگر برای فایل‌های ایستای جمع‌آوری‌شده (۰ = اعتبارسنجی دوباره) |
| `RUNTIME_SETTINGS_FILE` | `data/runtime_settings.json` | لایهٔ تنظیمات اعتبارسنجی‌شدهٔ صفحهٔ تنظیمات |
| `SUPERVISOR_PID_FILE` | `data/run/supervisor.pid` | PIDی که دکمهٔ خروج سیگنال می‌گیرد |
| `EXIT_SIGNAL_DELAY_SECONDS` | `0.35` | تأخیر پیش از `SIGTERM` به ناظر |
| `EXIT_ALLOWED_REMOTE_ADDRS` | `127.0.0.1,::1` | نشانی‌های loopback مجاز برای خروج |

## بازنویسی‌های چرخهٔ عمر (`scripts/run.sh` / `stop.sh`)

این‌ها فقط توسط اسکریپت‌های پوسته خوانده می‌شوند، نه جنگو. گزینه‌های خط فرمان
اولویت دارند.

| متغیر | پیش‌فرض | توضیح |
|---|---|---|
| `RUN_DIR` | پوشهٔ `SUPERVISOR_PID_FILE` | محل `web.pid`، `worker.pid` و قفل |
| `RUN_LOG_DIR` | `LOG_DIR` | بازنویسی پوشهٔ گزارش وب/کارگر |
| `STOP_TIMEOUT_SECONDS` | `20` | مهلت پیش از `SIGKILL` فرزندان در `run.sh` |
| `RUN_START_DELAY_SECONDS` | `1` | تأخیر بررسی راه‌اندازی |
| `RUN_WEB_WORKERS` / `RUN_WEB_THREADS` | `1` / `8` | تعداد فرایند/رشتهٔ gunicorn |
| `RUN_WEB_TIMEOUT` / `RUN_WEB_GRACEFUL_TIMEOUT` | `300` / `15` | مهلت درخواست/توقف نرم gunicorn |
| `WEB_COMMAND` / `WORKER_COMMAND` | خالی | جایگزینی دستور فرزندان (پیشرفته/آزمون) |

## پرچم‌های آفلاین (اجباری هنگام import)

`HF_HUB_OFFLINE=1`، `TRANSFORMERS_OFFLINE=1`، `HF_DATASETS_OFFLINE=1`،
`HF_HUB_DISABLE_TELEMETRY=1`، `DO_NOT_TRACK=1`، `ANONYMIZED_TELEMETRY=False`،
`CHROMA_TELEMETRY_ENABLED=False`، `TOKENIZERS_PARALLELISM=false`.

این مقادیر با `os.environ.setdefault` پیش از import هر کتابخانهٔ یادگیری ماشین
تنظیم می‌شوند تا دسترسی ناخواسته به Hub ممکن نباشد.
