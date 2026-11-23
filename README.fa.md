# پرسش‌وپاسخ مستندمحور آفلاین (فارسی / عربی / انگلیسی)

یک سامانهٔ پرسش‌وپاسخ مبتنی بر اسناد، کاملاً **آفلاین** و ساخته‌شده با جنگو.
اسناد PDF، DOCX، PPTX، XLSX، CSV، HTML، Markdown، TXT و تصویر را بارگذاری
می‌کنید؛ سامانه متن را استخراج (و در صورت نیاز OCR) می‌کند، متن فارسی/عربی/
انگلیسی را نرمال‌سازی می‌کند، قطعه‌بندی و نمایه‌سازی می‌کند و به پرسش‌ها با
ارجاع به متن اصلی پاسخ می‌دهد.

> **وضعیت:** گام‌های ۱ تا ۱۲ (اسکلت تا پرسش‌وپاسخ مستندمحور، راستی‌آزمایی،
> پرسش‌های امتحانی، رابط وب دوزبانه، اسکریپت‌های چرخهٔ عمر/تحویل آفلاین و سنجهٔ
> ارزیابی/تنظیم) کامل شده‌اند. دفتر پیشرفت زنده: [`docs/PROGRESS.md`](docs/PROGRESS.md)

## اصول

- **دقت مقدم بر سرعت.** پاسخ‌ها فقط بر شواهد بازیابی‌شده استوارند و نقل‌قول و
  ارجاع دارند؛ اگر شواهد کافی نباشد «یافت نشد» برگردانده می‌شود.
- **کاملاً آفلاین در زمان اجرا.** بدون API ابری، بدون تلمتری، بدون CDN.
- **مدل‌های محلی.** LLM با `llama-cpp-python` و GGUF، امبدینگ `bge-m3` و
  رتبه‌بند مجدد `bge-reranker-v2-m3`، و OCR با Tesseract.
- **آگاه به فارسی/عربی.** اعراب، نیم‌فاصله، گونه‌های حرفی و ارقام برای جستجو
  نرمال می‌شوند، ولی متن اصلی برای نمایش و نقل‌قول حفظ می‌شود.

## اجرای سریع (آنلاین)

```bash
./scripts/setup.sh --dev --llm   # برای بازیابی برداری/رتبه‌بندی --ml هم اضافه کنید
./scripts/download_models.sh     # یک‌بار، با بررسی checksum
./scripts/run.sh                 # gunicorn + کارگر دریافت
```

سپس <http://127.0.0.1:8000/> را باز کنید. توقف با دکمهٔ خروج، `Ctrl+C` یا
`./scripts/stop.sh`. `make help` همین مراحل را به‌صورت هدف‌های Make نشان می‌دهد.

پیشرفت زندهٔ بارگذاری فقط وقتی کارگر دریافت در حال اجراست نمایش داده می‌شود؛
`run.sh` آن را اجرا می‌کند. بدون فایل مدل هم برنامه استخراج و بازیابی واژگانی را
انجام می‌دهد و `/health/` دلیل نبود بخش‌ها را توضیح می‌دهد. راهنماهای
[نصب](docs/fa/installation.md)، [اجرا و توقف](docs/fa/run.md) و
[بستهٔ آفلاین](docs/fa/installation.md#نصب-در-محیط-ایزوله-بدون-اینترنت) را ببینید.

### راه‌اندازی دستی توسعه

```bash
python3.10 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
pip install -r requirements-llm.txt   # تولید با GGUF محلی
pip install -r requirements-ml.txt    # اختیاری: بازیابی برداری/رتبه‌بندی
cp .env.example .env
DJANGO_SETTINGS_MODULE=config.settings.dev python manage.py migrate
DJANGO_SETTINGS_MODULE=config.settings.dev python manage.py runserver 127.0.0.1:8000
DJANGO_SETTINGS_MODULE=config.settings.dev python manage.py run_worker  # پایانهٔ دوم
python manage.py llm_status           # بررسی مدل محلی در صورت وجود
```

دکمهٔ خروج به فایل PID ناظر که `scripts/run.sh` می‌نویسد نیاز دارد.

## مستندات

- انگلیسی: [`docs/en/`](docs/en/)
- فارسی: [`docs/fa/`](docs/fa/)
- تصمیم‌ها: [`docs/DECISIONS.md`](docs/DECISIONS.md)
- دفتر پیشرفت: [`docs/PROGRESS.md`](docs/PROGRESS.md)

## مجوز

MIT. مجوز مدل‌ها و قلم‌ها در [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md)
فهرست شده است.
