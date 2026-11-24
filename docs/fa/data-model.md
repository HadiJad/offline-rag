# مدل داده

SQLite فراداده و صف کارها را نگه می‌دارد؛ فایل‌ها در `MEDIA_ROOT`/`UPLOAD_DIR`
و نمایه‌ها در `INDEX_DIR` قرار می‌گیرند. ردیف FTS5 همان `id` قطعه را به‌عنوان
`rowid` دارد و FAISS همان شناسه را در `IndexIDMap` ذخیره می‌کند؛ بنابراین حذف یا
جایگزینی سند یک پاک‌سازی شناسه‌محور است، نه بازسازی کامل.

```mermaid
erDiagram
    Document ||--o{ DocumentChunk : contains
    Document ||--o{ IngestionJob : queues
    Conversation ||--o{ QATurn : has
    DocumentChunk ||--o{ DocumentChunk : parent_of
```

## `Document`

`apps/documents/models.py` — یک ردیف برای هویت هر نام فایل.

| گروه | فیلدها | معنا |
|---|---|---|
| هویت | `filename`، `normalized_filename` (یکتا)، `content_hash` | نام نمایشی، basename نرمال‌شده/بدون حساسیت به حرف، SHA-256 بایت‌ها |
| فایل | `file`، `file_size`، `mime_type`، `extension` | نوع تشخیص‌داده‌شده از محتوا و فایل ذخیره‌شده |
| پیشرفت | `status`، `stage`، `progress`، `version` | وضعیت چرخهٔ عمر، مرحلهٔ جاری، ۰ تا ۱۰۰ یکنوا، نسخهٔ جایگزینی |
| زبان | `language`، `display_language` | fa/ar/en/mixed (ویژگی در نبود مقدار `unknown` می‌دهد) |
| استخراج | `page_count`، `chunk_count`، `ocr_page_count`، `low_confidence_blocks`، `ocr_confidence`، `extraction_report` | گزارش استخراج/OCR هر سند |
| نمایه | `metadata["retrieval"]`، `indexed_at` | `hybrid`/`lexical_only`، مدل، ابعاد، تعدادها، آخرین نمایهٔ موفق |
| خطا | `last_error`، `job_id`، `metadata` | خطای کاربرپسند و اتصال به صف |

وضعیت‌ها: `uploaded → queued → extracting → ocr → chunking → embedding →
indexing → ready` و `failed` تا زمان تلاش دوباره. `progress` فقط پس از موفقیت
نوشتن FTS5 و (در صورت وجود) FAISS به ۱۰۰ می‌رسد.

قواعد هویت:

- همان نام نرمال + همان هش → بدون تغییر؛
- همان نام + هش متفاوت → جایگزینی اتمی (`version += 1` و حذف قطعه‌ها/بردارها
  و ردیف‌های قدیمی)؛
- همان هش + نام متفاوت → دو بار نمایه نمی‌شود؛ فراخوان می‌تواند نام را تغییر دهد؛
- نام و هش متفاوت → سند جدید.

`apps/documents/services.py` تنها راه مجاز ساخت/جایگزینی/حذف سند است تا فایل،
قطعه‌ها، ردیف‌های FTS و بردارها سازگار بمانند.

## `DocumentChunk`

`apps/documents/models.py` — واحدهای بازیابی و بخش‌های والد.

| گروه | فیلدها | معنا |
|---|---|---|
| ساختار | `document`، `ordinal`، `chunk_type`، `parent`، `is_parent` | ترتیب، `text`/`table`/`question`/`parent`، پیوند والد |
| متن | `text`، `normalized_text`، `strict_text` | فرم نمایشی، فرم جست‌وجوی آزاد، فرم جست‌وجوی دقیق |
| مکان | `page_start`، `page_end`، `section_path`، `source_start`، `source_end` | مختصات ارجاع |
| زبان/OCR | `language`، `ocr`، `ocr_confidence` | تشخیص هر قطعه و منشأ OCR |
| نمایه | `content_hash`، `token_count`، `embedding_id`، `fts_rowid` | کلید حذف تکرار و دسته‌های نمایه |
| افزوده | `metadata` | شماره/قالب پرسش، گزینه‌ها، کلید پاسخ، یادداشت استخراج |

متن نمایشی دقیقاً همان است که استخراج شده؛ فقط فرم‌های جست‌وجو نرمال می‌شوند
(D-010). قطعه‌های والد فقط برای گسترش زمینه‌اند و کاندید بازیابی نیستند. قطعهٔ
پرسش، صورت پرسش، گزینه‌ها و کلید پاسخ را با هم نگه می‌دارد تا پاسخ امتحانی هرگز
بدون گزینه‌ها بازیابی نشود.

## `IngestionJob`

`apps/ingestion/models.py` — صف پایدار در پایگاه داده.

| فیلد | معنا |
|---|---|
| `document`، `kind` | هدف و نوع `ingest`/`reindex` |
| `status` | `queued`، `running`، `succeeded`، `failed`، `retry`، `cancelled` |
| `priority`، `progress`، `stage`، `eta_seconds` | ترتیب و پیشرفت رابط |
| `attempts`، `max_attempts`، `next_retry_at` | تلاش دوبارهٔ کران‌دار با تأخیر |
| `worker_id`، `heartbeat_at`، `started_at`، `finished_at` | تصاحب و بازیابی کار رهاشده |
| `last_error`، `payload`، `metadata` | خطا و مراحل باقی‌مانده |

کارها به‌صورت تراکنشی تصاحب می‌شوند تا چند worker همان کار را اجرا نکنند.
ضربان کهنه، کار را به صف برمی‌گرداند یا در صورت اتمام تلاش‌ها آن را ناموفق
می‌کند.

## `Conversation` و `QATurn`

`apps/qa/models.py` — تاریخچهٔ اختیاری گفتگو.

`Conversation` زبان، کلید نشست و عنوان دارد. `QATurn` پرسش اصلی و مستقل، پاسخ،
حالت (`grounded`/`direct`)، وضعیت، نتیجهٔ راستی‌آزمایی، ارجاع‌ها، منابع، دادهٔ
امتحان، هشدارها، نام مدل و تأخیر را ذخیره می‌کند. نوبت‌ها با `sequence` مرتب‌اند.

نوبت‌های ذخیره‌شده سابقهٔ حسابرسی‌اند. رابط، نتیجهٔ نهایی معتبر را نشان می‌دهد تا
راستی‌آزمایی ناموفق، فهرست ارجاع کهنه را کنار متن پاک‌شده باقی نگذارد. حذف
گفتگو در محدودهٔ همان نشست است.

## نمایه‌ها و تضمین حذف

- جدول مجازی FTS5: `rowid = DocumentChunk.id`، سه نما (واژه‌ها، ریشه‌ها،
  ۳–۵ گرم)، رتبه‌بندی BM25.
- FAISS: یک `IndexIDMap` روی بردارهای ۱۰۲۴ بُعدی bge-m3 (یا ابعاد تنظیم‌شده) با
  فایل فرادادهٔ کنار آن. تغییر مدل/ابعاد رد می‌شود و فضاها مخلوط نمی‌شوند.
- جایگزینی بارگذاری، قطعه‌بندی دوباره، حذف و سیگنال `pre_delete` ردیف‌های FTS،
  بردارها و فایل را پاک می‌کنند. آزمون‌ها نبود دادهٔ یتیم را در مسیرهای عادی
  تأیید می‌کنند.
- سقوط بین نوشتن FTS و FAISS می‌تواند سند را غیر`ready` بگذارد؛ کار ناموفق
  می‌شود و نمایه‌سازی دوباره اول با شناسه پاک‌سازی می‌کند.

## مهاجرت‌ها

هر برنامه مهاجرت‌های خودش را دارد:

```bash
.venv/bin/python manage.py migrate
.venv/bin/python manage.py makemigrations --check --dry-run
```

نمایهٔ ارزیابی از SQLite در حافظه و پوشه‌های موقت استفاده می‌کند؛ بنابراین
`scripts/eval.py` هرگز به `data/db.sqlite3` دست نمی‌زند.
