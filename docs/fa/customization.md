# چگونه بخش‌ها را تغییر دهیم

پروژه عمداً ماژولار است. هر نقطهٔ توسعه یک رابط، registry یا تنظیم و آزمون دارد.
هر بار یک لایه را تغییر دهید و پیش از اعتماد به تغییر بازیابی/پاسخ، سنجهٔ ارزیابی
را اجرا کنید.

## افزودن قالب فایل

۱. در `apps/ingestion/extractors/` یک استخراج‌کننده بسازید که
`Extractor.extract(context) -> ExtractionResult` را پیاده کند. از انواع
`TextBlock` موجود استفاده کنید و صفحه/بخش/موقعیت را حفظ کنید.
۲. آن را در `_EXTRACTOR_LIST` در `apps/ingestion/extractors/__init__.py` ثبت کنید.
۳. به `sniff_file` در `apps/documents/services.py` امضای بایتی/خانوادهٔ محفظه را
بیاموزید. هرگز انتخاب parser را فقط به پسوند نسپارید.
۴. نمونه و آزمون در `tests/unit/test_ingestion_extractors.py` بیفزایید، شامل
فایل خراب/رمزگذاری‌شده.
۵. خانواده را در [`ingestion.md`](ingestion.md) و در صورت افزودن وابستگی در
[`THIRD_PARTY_LICENSES.md`](../../THIRD_PARTY_LICENSES.md) مستند کنید.

خط لوله، قطعه‌بند و نمایه‌ساز تغییری لازم ندارند.

## تعویض LLM

قرارداد `apps/llm/base.py:LLMBackend` است: `model_name`، `context_size`،
`generate()` که دلتاهای متن را yield می‌کند، `count_tokens()`، `generate_text()`
و لغو. پیاده‌سازی llama.cpp در `apps/llm/llama_cpp_backend.py` و کشف/اعتبارسنجی
پروفایل در `apps/llm/profiles.py` و `apps/llm/registry.py` است.

برای GGUF دیگر:

۱. فایل را در `models/llm/` بگذارید (یا `LLM_MODEL_PATH`/مسیر هر پروفایل را
تنظیم کنید) و `scripts/models.lock` را با اندازه، SHA-256 و URL پین‌شده به commit
به‌روز کنید.
۲. `LLM_PROFILE`، `LLM_CONTEXT_SIZE`، `LLM_GPU_LAYERS`، رشته‌ها و در صورت نبود
قالب داخلی، `LLM_CHAT_FORMAT` را تنظیم کنید.
۳. `python manage.py llm_status` و `scripts/eval.py --llm auto` را اجرا کنید.

برای بک‌اند غیر llama.cpp، `LLMBackend` را در ماژول جدید پیاده و
`apps/llm/registry.py` را برای ساخت آن تغییر دهید. جریان، لغو، اندازهٔ زمینه و
بسته‌بندی خطا را یکسان نگه دارید. پرسش‌وپاسخ مستندمحور، راستی‌آزمایی، بازگشت
امتحانی و حالت مستقیم فقط به رابط وابسته‌اند.

## تعویض مدل امبدینگ یا رتبه‌بند

`apps/retrieval/embeddings.py` و `apps/retrieval/rerank.py` توابع resolve و
پیاده‌سازی‌های محلی محافظت‌شده با import را ارائه می‌دهند.

۱. `EMBEDDING_MODEL_PATH` یا `RERANKER_MODEL_PATH` را به پوشهٔ محلی
sentence-transformers تنظیم کنید.
۲. `RETRIEVAL_DEVICE` (`cpu`/`cuda`/`mps`) و batch size مناسب میزبان را نگه دارید.
۳. `data/indexes/faiss/` را پاک و همهٔ اسناد را دوباره نمایه کنید. فایل فراداده
تغییر مدل/ابعاد را تشخیص می‌دهد و از اختلاط فضاهای برداری جلوگیری می‌کند.
۴. با `scripts/eval.py --embedding auto --reranker auto` بسنجید؛ پیش‌فرض قطعی
hash/heuristic آزمون خط لوله است، نه معیار کیفیت.

هرگز نگذارید `auto` در تولید بی‌صدا به بک‌اند hash برگردد. hash فقط برای آزمون و
توسعهٔ صریح است.

## افزودن یا تغییر موتور OCR

`apps/ingestion/ocr.py:OCREngine` (`name`، `languages`، `is_available`،
`recognize`) را پیاده و به `extract_file(..., ocr_engine=...)` یا خط لوله تزریق
کنید. اطمینان هر بلوک، انتخاب زبان و کش محتوامحور را حفظ کنید. نبود فایل
traineddata باید گزارش شود، نه پنهان.

برای افزودن زبان، دادهٔ Tesseract را نصب کنید (یا به `scripts/models.lock`
بیفزایید)، `OCR_LANGUAGES` را تنظیم و نمونه اضافه کنید. OCR اختیاری است: در نبود
آن صفحه متن native خود را نگه می‌دارد و گزارش هشدار می‌دهد.

## تغییر قطعه‌بندی

همهٔ تنظیم‌ها در settings هستند: `CHUNK_TARGET_TOKENS`، `CHUNK_MAX_TOKENS`،
`CHUNK_MIN_TOKENS`، `CHUNK_OVERLAP_RATIO`، `CHUNK_PARENT_TARGET_TOKENS`،
`CHUNK_QUESTION_MAX_TOKENS`، `CHUNK_INCLUDE_HEADINGS` و `CHUNK_TOKENIZER_PATH`.

قواعد ساختاری در `apps/ingestion/chunking.py` هستند (تقسیم جمله، مسیر عنوان،
ردیف جدول، گروه پرسش+گزینه). اگر تغییرشان می‌دهید:

۱. ناوردای والد/فرزند و یکپارچگی پرسش+گزینه را حفظ کنید.
۲. متن نمایشی و موقعیت‌های منبع را دقیقاً نگه دارید.
۳. `tests/unit/test_ingestion_chunking.py` و سپس نمایه‌سازی یک پیکرهٔ کوچک و
`scripts/eval.py --tune` را اجرا کنید.

اندازهٔ قطعه بر کیفیت بازیابی و بودجهٔ زمینه اثر دارد؛ آن را با یک پرسش تنظیم
نکنید.

## افزودن زبان

۱. `apps/nlp/constants.py` و `language.py` — حروف، stopwordها، نشانه‌های تشخیص
و کد زبان.
۲. `apps/nlp/normalize.py` — نرمال‌سازی مخصوص خط (متن نمایشی را حفظ و تبدیل را
idempotent نگه دارید).
۳. `apps/nlp/tokenize.py` — قواعد واژه/n-gram/ریشه در صورت نیاز.
۴. `apps/nlp/variants.py` — تولید گونه‌های املایی.
۵. گزینه‌های زبان در `Document`/`DocumentChunk`، برچسب‌های رابط در
`apps/ui/i18n.py` و دستورهای زبان در `apps/qa/prompts/`.
۶. نمونه به آزمون‌های NLP و مجموعهٔ طلایی (سند، بازیابی، بدون پاسخ، امتحان)
بیفزایید.

بازیابی بین‌زبانی همچنان به مدل امبدینگ وابسته است؛ چنین آزمون‌هایی را
`requires_dense` علامت بزنید تا اجرای قطعی آن‌ها را «ردشده» گزارش کند، نه شکست.

## تغییر پرامپت یا سیاست پاسخ

پرامپت‌ها فایل‌های نسخه‌دار در `apps/qa/prompts/` هستند
(`system_grounded_v1.txt`، `user_grounded_v1.txt`، حالت مستقیم، بازنویسی، زبان و
بازخورد راستی‌آزمایی). برای تغییر:

۱. `*_v2.txt` بسازید، `QA_PROMPT_VERSION=v2` بگذارید و برچسب‌های شواهد `[S#]` و
بخش‌های خروجی (`ANSWER`، `SOURCES`، `QUOTES`، `NOT_FOUND`) را نگه دارید.
۲. فقط در صورت تغییر متغیرهای قالب، `apps/qa/prompts.py` را به‌روز کنید.
۳. آزمون‌های parser/راستی‌آزمایی و `test_qa_prompts.py` و
`test_qa_verification.py` را به‌روز و اجرا کنید.
۴. سنجهٔ مستندمحور را با مدل واقعی اجرا کنید (`scripts/eval.py --llm auto`).

بررسی قطعی نقل‌قول-در-منبع/ارجاع، دروازهٔ تولید است. آن را فقط با دستور پرامپت
جایگزین نکنید.

## تغییر تطبیق امتحان

`apps/qa/exams.py` شماره‌گذاری، برچسب گزینه‌ها (لاتین/فارسی/عربی)، کلیدهای پاسخ
(`پاسخ:`، `Answer:`، برچسب‌ها، واژه‌های صحیح/غلط) و امتیاز فازی را مدیریت
می‌کند. الگوهای جدید را کنار regexهای موجود و با نمونه‌ای از همان چیدمان منبع
بیفزایید. آستانه را محافظه‌کارانه نگه دارید و رد تطبیق نادرست را با آزمون‌های
`expect_match=false` مجموعهٔ طلایی بسنجید.

## تغییر رشته‌های رابط

`apps/ui/i18n.py` یک دیکشنری بازبینی‌شدهٔ fa/en است (D-009). کلید را به هر دو
زبان بیفزایید، از قالب/زمینهٔ JS استفاده کنید و `tests/unit/test_ui_views.py` را
به‌روز کنید. جهت راست‌به‌چپ و `dir="auto"` روی محتوای کاربر اختیاری نیست.

## تغییر امن تنظیمات

تنظیمات زمان اجرا یک لایهٔ JSON با فهرست مجاز است
(`config/runtime_preferences.py`، `RUNTIME_SETTINGS_FILE`) که پیش از نوشتن
اعتبارسنجی می‌شود. کلید را به فهرست مجاز و اعتبارسنجش بیفزایید؛ هرگز
`data/runtime_settings.json` را دستی ویرایش نکنید. تنظیمات محیطی باید در
`config/settings/base.py` با پیش‌فرض و در `.env.example` با توضیح باشند.

پس از هر تغییر:

```bash
.venv/bin/python -m pytest -q
.venv/bin/ruff check .
.venv/bin/python manage.py check
.venv/bin/python manage.py makemigrations --check --dry-run
.venv/bin/python scripts/eval.py --check
```
