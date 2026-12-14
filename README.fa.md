# پرسش‌وپاسخ مستندمحور آفلاین (فارسی / عربی / انگلیسی)

یک سامانهٔ پرسش‌وپاسخ مبتنی بر اسناد، کاملاً **آفلاین** و ساخته‌شده با جنگو.
اسناد PDF، DOCX، PPTX، XLSX، CSV، HTML، Markdown، TXT و تصویر را بارگذاری
می‌کنید؛ سامانه متن را استخراج (و در صورت نیاز OCR) می‌کند، متن فارسی/عربی/
انگلیسی را نرمال‌سازی می‌کند، قطعه‌بندی و نمایه‌سازی می‌کند و به پرسش‌ها با
ارجاع به متن اصلی پاسخ می‌دهد.

> **وضعیت:** همهٔ گام‌های ۱ تا ۱۳ کامل شده‌اند (اسکلت تا پرسش‌وپاسخ مستندمحور،
> راستی‌آزمایی، پرسش‌های امتحانی، رابط وب دوزبانه، اسکریپت‌های چرخهٔ عمر/تحویل
> آفلاین، سنجهٔ ارزیابی/تنظیم و مستندات کامل دوزبانه همراه با آماده‌سازی گیت‌هاب).
> دفتر پیشرفت زنده: [`docs/PROGRESS.md`](docs/PROGRESS.md)

## اصول

- **دقت مقدم بر سرعت.** پاسخ‌ها فقط بر شواهد بازیابی‌شده استوارند و نقل‌قول و
  ارجاع دارند؛ اگر شواهد کافی نباشد «یافت نشد» برگردانده می‌شود.
- **کاملاً آفلاین در زمان اجرا.** بدون API ابری، بدون تلمتری، بدون CDN.
- **مدل‌های محلی.** LLM با `llama-cpp-python` و GGUF، امبدینگ `bge-m3` و
  رتبه‌بند مجدد `bge-reranker-v2-m3`، و OCR با Tesseract.
- **آگاه به فارسی/عربی.** اعراب، نیم‌فاصله، گونه‌های حرفی و ارقام برای جستجو
  نرمال می‌شوند، ولی متن اصلی برای نمایش و نقل‌قول حفظ می‌شود.

## اجرای سریع (آنلاین)

### نصب یک‌مرحله‌ای (VPS / شبکهٔ محلی / محلی)

```bash
sudo ./scripts/install.sh --lan --port 8000   # محیط مجازی تازه، وابستگی‌ها، .env، مهاجرت، مدیر و systemd
```

نصب‌کننده کاربر مدیر **`admin` / `admin+123456`** را می‌سازد (پس از اولین ورود
گذرواژه را عوض کنید)، برای دسترسی شبکهٔ محلی/VPS روی `0.0.0.0` گوش می‌دهد و
سرویس خودکار systemd نصب می‌کند. روی ماشین‌های بدون systemd از `--no-service`
استفاده کنید. دستورهای چرخهٔ عمر: `./scripts/start.sh`، `./scripts/stop.sh`،
`./scripts/restart.sh`، `./scripts/update.sh`، `./scripts/uninstall.sh`.
نصب و اجرای کاملاً آفلاین با `./scripts/install.sh --offline --lan`.

### اجرای توسعه

```bash
./scripts/setup.sh --dev --llm   # برای بازیابی برداری/رتبه‌بندی --ml هم اضافه کنید
./scripts/download_models.sh     # یک‌بار، با بررسی checksum
./scripts/run.sh                 # gunicorn + کارگر دریافت
```

سپس <http://127.0.0.1:8000/> را باز کنید، وارد شوید و از سربرگ برای تغییر
زبان فارسی/انگلیسی (تقویم شمسی، ارقام فارسی)، پوستهٔ روشن/تاریک و خروج استفاده
کنید. نشست پس از ۱۵ دقیقه بی‌فعالیتی به‌طور خودکار بسته می‌شود. توقف با دکمهٔ
خروج، `Ctrl+C` یا `./scripts/stop.sh`. `make help` همین مراحل را به‌صورت
هدف‌های Make نشان می‌دهد.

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

## آزمون و ارزیابی

```bash
.venv/bin/python -m pytest -q
.venv/bin/ruff check .
.venv/bin/python manage.py check
.venv/bin/python manage.py makemigrations --check --dry-run
.venv/bin/python scripts/eval.py --check   # سنجه‌ها؛ در صورت افت، خطا برمی‌گرداند
```

مجموعهٔ پیش‌فرض آفلاین و بدون مدل است. برای سنجش وزن‌های واقعی محلی
`scripts/eval.py --embedding auto --reranker auto --llm auto` را اجرا کنید.
نگهبان سوکت در `tests/integration/test_offline_network.py` در صورت تلاش برنامه
برای اتصال بیرونی، آزمون را شکست می‌دهد. اسناد و پرسش‌های آمادهٔ نمایش در
[`samples/`](samples/) هستند.

## مستندات

- انگلیسی: [`docs/en/`](docs/en/)
- فارسی: [`docs/fa/`](docs/fa/)
- راهنمای توسعه‌دهنده (مستقل): [`docs/DEVELOPMENT.en.md`](docs/DEVELOPMENT.en.md) · [`docs/DEVELOPMENT.fa.md`](docs/DEVELOPMENT.fa.md)
- آزمون و ارزیابی: [`docs/en/testing.md`](docs/en/testing.md) · [`docs/fa/testing.md`](docs/fa/testing.md)
- پیکربندی: [`docs/en/configuration.md`](docs/en/configuration.md) · [`docs/fa/configuration.md`](docs/fa/configuration.md)
- سیاست امنیتی: [`SECURITY.md`](SECURITY.md)
- تصمیم‌ها: [`docs/DECISIONS.md`](docs/DECISIONS.md)
- دفتر پیشرفت: [`docs/PROGRESS.md`](docs/PROGRESS.md)

## مجوز

MIT. مجوز مدل‌ها و قلم‌ها در [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md)
فهرست شده است.
