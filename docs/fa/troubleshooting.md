# عیب‌یابی

## `Django` نصب نیست

محیط مجازی پروژه را فعال و وابستگی‌های توسعه را نصب کنید:

```bash
source .venv/bin/activate
pip install -r requirements-dev.txt
```

## خطای نسخهٔ پایتون

جنگو ۵٫۲ از پایتون ۳٫۱۰ تا ۳٫۱۳ پشتیبانی می‌کند. اگر `python3` نسخهٔ ۳٫۱۴ یا
بالاتر است، محیط مجازی را با `python3.10 -m venv .venv` بسازید (یا پایتون
۳٫۱۱/۳٫۱۲ نصب کنید).

## پورت ۸۰۰۰ اشغال است

```bash
APP_PORT=8001 python manage.py runserver 127.0.0.1:8001
```

## دادهٔ عربی Tesseract موجود نیست

```bash
tesseract --list-langs   # باید fas, ara, eng داشته باشد
```

بستهٔ `tesseract-ocr-ara` را نصب کنید یا `scripts/download_models.sh --tessdata`
را اجرا کنید تا `ara.traineddata` در `models/tessdata` قرار گیرد؛ `run.sh` آن
پوشه را به‌عنوان `TESSDATA_PREFIX` صادر می‌کند.

## مدل‌ها پیدا نمی‌شوند

مدل‌ها عمداً در مخزن قرار نمی‌گیرند. روی ماشین متصل
`scripts/download_models.sh` را اجرا کنید یا پوشهٔ `models/` آماده را
کپی کنید. در زمان اجرا برنامه هرگز مدل دانلود نمی‌کند.

## «مدل زبانی محلی در دسترس نیست»

این پیام یعنی خط لولهٔ پاسخ نتوانسته از مدل استفاده کند؛ بازیابی و مدیریت
اسناد همچنان کار می‌کنند. ابتدا آمادگی را بررسی کنید:

```bash
python manage.py llm_status --json
```

- **`llama-cpp-python is not installed`** — `requirements-llm.txt` را نصب کنید.
  سریع‌ترین راه wheel آمادهٔ CPU است:
  `pip install --only-binary=:all: --extra-index-url
  https://abetlen.github.io/llama-cpp-python/whl/cpu llama-cpp-python==0.3.38`.
- **`Model directory not found` / `No GGUF model`** — فایل GGUF را با نام
  استاندارد در `models/llm/` بگذارید یا `LLM_MODEL_PATH` را به یک فایل محلی
  موجود تنظیم کنید. مدل کوچک‌تر (مثلاً 1.5B با Q4_K_M) برای RAM کم مناسب است؛
  پروفایل تنظیمات را انتخاب می‌کند، نه نام فایل را.
- **فرایند با `Illegal instruction` می‌میرد** — wheel از دستورهای پشتیبانی‌نشدهٔ
  CPU استفاده می‌کند. با `GGML_NATIVE=OFF`، `GGML_AVX2=OFF`، `GGML_FMA=OFF`،
  `GGML_F16C=OFF` و `GGML_BMI2=OFF` دوباره بسازید (دستور کامل در
  `docs/fa/llm.md`).
- **`/health/` هنوز «در دسترس نیست» می‌گوید** — `run.sh` را دوباره اجرا کنید؛
  وضعیت در هر فرایند کش می‌شود و `.env` هنگام شروع خوانده می‌شود.

تولید متن را بیرون از رابط با `python manage.py shell` و
`apps.llm.registry.resolve_llm_backend()` بیازمایید. برای بازگشت به کشف خودکار
پروفایل، `LLM_MODEL_PATH` را خالی کنید.

## اجرای production شروع نمی‌شود

`config.settings.prod` به `DJANGO_SECRET_KEY` در `.env` نیاز دارد:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

## سامانه «یافت نشد» / «شواهد ناکافی» می‌گوید

۱. نشانگر دامنه را بررسی کنید: `None` یعنی همهٔ اسناد آماده، `()` یعنی هیچ‌کدام.
۲. در فهرست اسناد وضعیت `ready` و تعداد قطعهٔ غیرصفر را تأیید کنید.
۳. گزارش استخراج را ببینید: صفحهٔ اسکن‌شده با OCR ناموفق متن قابل جست‌وجوی کمی
   دارد. دادهٔ زبان OCR را نصب و دوباره نمایه‌سازی کنید.
۴. گونه‌های پرسش را امتحان کنید (با/بدون اعراب، `ي`/`ی`، `ك`/`ک`، ارقام فارسی).
۵. `RETRIEVAL_MIN_COVERAGE`/`RETRIEVAL_CONFIDENCE_THRESHOLD` محافظه‌کارانه‌اند.
   برای تحمیل پاسخ آن‌ها را پایین نیاورید؛ هر تغییر را با سنجهٔ گام ۱۲ بسنجید.

## «قابل تأیید نبود» / `verification_failed`

این رفتار عمدی است: مدل به منبعی اشاره کرده که وجود ندارد، متنی نقل کرده که در
شواهد نیست، یا منبعی را بدون نقل‌قول تأییدشده ارجاع داده است.
`result.verification.issues` و `QATurn.verification` را بررسی کنید. فقط برای
اشکال‌زدایی `QA_STRICT_VERIFICATION=0` پاسخ را با `verified=false` برمی‌گرداند؛
هرگز پیش‌فرض تولید نکنید.

## `context_overflow`

شواهد به‌همراه پاسخ درخواستی در `LLM_CONTEXT_SIZE` جا نمی‌شود.
`QA_MAX_CONTEXT_SOURCES` یا `LLM_MAX_TOKENS` را کم کنید یا در صورت داشتن رم
`LLM_CONTEXT_SIZE` را زیاد کنید. خط لوله هرگز بی‌صدا کوتاه نمی‌کند.

## `confirmation_required`

هیچ سندی انتخاب نشده است. سند انتخاب کنید یا در رابط حالت مستقیم را تأیید کنید.
پاسخ مستقیم بی‌سند، بدون ارجاع و دارای برچسب مشخص است.

## پرسش امتحانی `needs_review` می‌دهد

کلید پاسخ ذخیره‌شده به برچسب گزینه یا مقدار درست/غلط نگاشت نشد. خط کلید در سند
منبع را اصلاح کنید (مثلاً `پاسخ: ب` یا `Answer: B`) و دوباره نمایه‌سازی کنید.
سامانه به‌جای حدس امتناع می‌کند.

## گزارش‌ها

گزارش برنامه در `logs/app.log` (چرخشی) و کنسول نوشته می‌شود. سطح را با
`LOG_LEVEL=DEBUG` بالا ببرید.
