# اسناد، بارگذاری و حذف تکرار

## مدل داده

### `Document`

| فیلد | معنا |
|---|---|
| `filename` | نام نمایشی ایمن (یونیکد حفظ می‌شود، فقط basename) |
| `normalized_filename` | هویت: NFKC + casefold + جمع‌کردن فاصله‌ها، یکتا |
| `content_hash` | SHA-256 بایت‌های بارگذاری‌شده |
| `file` | فایل ذخیره‌شده در `MEDIA_ROOT/documents/<hash-prefix>/` |
| `file_size`، `mime_type`، `extension` | فرادادهٔ تشخیص‌داده‌شده (محتوا بر پسوند اولویت دارد) |
| `status`، `stage`، `progress` | چرخهٔ استخراج و پیشرفت زنده |
| `version` | در جایگزینی اتمی یک واحد افزایش می‌یابد |
| `language` | fa / ar / en / mixed / unknown (توسط استخراج تعیین می‌شود) |
| `page_count`، `chunk_count`، `ocr_page_count`، `low_confidence_blocks`، `ocr_confidence` | خلاصهٔ گزارش استخراج |
| `extraction_report` | هشدارهای هر صفحه/جزئیات OCR (JSON) |
| `last_error`، `job_id` | خطا/تلاش مجدد و اتصال به کارگر |
| `created_at`، `updated_at`، `indexed_at` | زمان‌ها |

### `DocumentChunk`

متن نمایشی و متن نرمال‌شده/سخت‌گیرانه، زبان، نوع قطعه (`text`، `heading`،
`table`، `question`، `parent`)، بازهٔ صفحه، مسیر بخش، موقعیت مبدأ، هش محتوا،
اطمینان OCR، پیوند والد-فرزند و شناسه‌های امبدینگ/FTS را نگه می‌دارد. قطعه‌ها
با حذف سند آبشاری حذف می‌شوند.

## خط لولهٔ بارگذاری

۱. **ذخیرهٔ جریانی در فایل موقت** زیر `MEDIA_ROOT/tmp/` همراه با محاسبهٔ
   SHA-256 و اعمال `MAX_UPLOAD_SIZE`؛ فایل خالی رد می‌شود.
۲. **تشخیص محتوا از بایت‌ها**، نه پسوند:
   - PDF (`%PDF-`)، امضای PNG/JPEG/TIFF/WEBP/GIF/BMP؛
   - بازرسی کانتینر ZIP برای `word/document.xml` (DOCX)،
     `ppt/presentation.xml` (PPTX)، `xl/workbook.xml` (XLSX) و `mimetype`
     کتاب الکترونیکی EPUB؛
   - متن با UTF-8/UTF-16 رمزگشایی و به HTML، CSV، Markdown یا متن ساده
     دسته‌بندی می‌شود.
۳. **پاک‌سازی نام فایل**: NFKC، فقط basename، بدون جداکنندهٔ مسیر/کاراکتر
   کنترلی، حفظ نیم‌فاصله، محدودیت طول UTF-8.
۴. **حذف تکرار** (پایین) و انتقال اتمی فایل موقت به
   `MEDIA_ROOT/documents/<hash[:2]>/<hash[:16]>_<safe-name>`.
۵. **ذخیره در تراکنش**. در صورت خطا فایل منتقل‌شده حذف می‌شود؛ فایل قدیمی فقط
   پس از commit موفق جایگزینی پاک می‌شود.

## هویت و معناشناسی حذف تکرار

هویت = `normalized_filename` + `content_hash`.

| وضعیت | نتیجه |
|---|---|
| همان نام نرمال، همان هش | `identical=True`، هیچ تغییری نمی‌کند |
| همان نام نرمال، هش متفاوت | جایگزینی درجا: همان شناسهٔ ردیف، `version += 1`، قطعه‌های قدیمی حذف، فایل قدیمی پس از commit حذف، وضعیت برای استخراج مجدد به `uploaded` برمی‌گردد |
| همان هش، نام متفاوت | `duplicate_content=True`؛ سند موجود برگردانده می‌شود و **دوباره نمایه نمی‌شود**. فراخوان می‌تواند تغییر نام پیشنهاد دهد. |
| همان هش، نام متفاوت، `rename_existing=True` | تغییر نام سند موجود در صورت آزاد بودن نام مقصد؛ در غیر این صورت `FilenameConflictError` |
| نام جدید + هش جدید | `Document` جدید |

سرویس یک `UploadResult` با `created`، `replaced`، `identical`،
`duplicate_content`، `renamed`، `detected`، `document` و `message` برمی‌گرداند.

```python
from apps.documents.services import register_upload

result = register_upload(request.FILES["file"])
if result.duplicate_content:
    # از کاربر بپرس: تغییر نام سند موجود یا حفظ نام فعلی؟
    ...
```

## حذف

`delete_document(document)` ردیف را حذف می‌کند (قطعه‌ها آبشاری) و سیگنال
`post_delete` فایل ذخیره‌شده را پاک می‌کند. گام‌های بعدی همان مسیر پاک‌سازی را
برای شناسه‌های FTS5 و FAISS ثبت می‌کنند. آزمون‌ها تضمین می‌کنند پس از توالی
بارگذاری ← جایگزینی ← تکرار ← حذف هیچ فایل یا ردیفی باقی نماند.

## خطاهای اعتبارسنجی

`EmptyFileError`، `UploadTooLargeError`، `UnsupportedFileTypeError` و
`FilenameConflictError` پیش از ایجاد هر ردیف/فایل دائمی پرتاب می‌شوند.
فایل‌های موقت `.part` در هر شکست حذف می‌شوند؛ `clear_temp_uploads()` فایل‌های
رها‌شده پس از crash را پاک می‌کند.

## آزمون‌ها

`tests/unit/test_documents_models.py` و
`tests/unit/test_documents_upload.py` تشخیص محتوا (PDF/DOCX/HTML/CSV/متن/
باینری)، نام‌های مسیرگذار و یونیکد، بارگذاری یکسان، جایگزینی، محتوای تکراری،
تعارض تغییر نام، حذف و نبود فایل یتیم را پوشش می‌دهند.
