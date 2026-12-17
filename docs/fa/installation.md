# نصب

## پیش‌نیازها

- لینوکس یا مک (ویندوز با WSL2)، x86_64 یا arm64.
- پایتون ۳٫۱۰ به بالا (توصیه: ۳٫۱۱+)، به همراه `python3-venv`.
- Tesseract 5 با داده‌های آموزشی `fas`، `ara`، `eng`.
- زنجیرهٔ ابزار C++ فقط زمانی لازم است که `llama-cpp-python` محلی کامپایل شود.
- حداقل ۴ گیگابایت رم برای پروفایل کوچک مدل؛ ۸ تا ۱۶ گیگابایت توصیه می‌شود.
- حدود ۱۰ گیگابایت فضای دیسک برای مدل‌ها و نمایه‌ها (برای پروفایل‌های بزرگ‌تر
  بیشتر).

## نصب آنلاین (توصیه‌شده)

از یک نسخهٔ تازهٔ مخزن:

```bash
./scripts/setup.sh --dev --llm
# برای امبدینگ bge-m3 و رتبه‌بندی محلی --ml هم اضافه کنید (دانلود حجیم torch)
./scripts/download_models.sh
./scripts/run.sh
```

`scripts/install.sh` علاوه بر نیازمندی‌های پایه، runtime مربوط به
`llama-cpp-python` را هم خودکار نصب می‌کند (ترجیحاً wheel آمادهٔ CPU از نمایهٔ
llama-cpp-python)، پس مدل‌های GGUF محلی در `models/llm` در سکوهای پشتیبانی‌شده
بدون نیاز به کامپایلر آمادهٔ پاسخ‌دادن می‌شوند. برای نصب ایزوله از
`--offline-wheels DIR` با wheel متناسب استفاده کنید.

`scripts/setup.sh` اجرای مکرر آن بی‌خطر است: `.venv` را می‌سازد یا دوباره
استفاده می‌کند، `requirements.txt` (جنگو، gunicorn، WhiteNoise، پارسرها، FAISS) و
در صورت درخواست `requirements-dev.txt`، `requirements-llm.txt` و
`requirements-ml.txt` را نصب می‌کند، `.env` را از `.env.example` با
`DJANGO_SECRET_KEY` تصادفی می‌سازد، پوشه‌های داده/مدل/گزارش را ایجاد می‌کند،
زبان‌های Tesseract را بررسی و مهاجرت‌ها را اعمال می‌کند. بسته‌های سیستمی را نصب
نمی‌کند.

`scripts/download_models.sh` تنها مرحلهٔ نیازمند شبکه است. پروفایل GGUF انتخاب
شده با `LLM_PROFILE`، پوشه‌های `bge-m3` و `bge-reranker-v2-m3`، و داده‌های
Tesseract (`fas`/`ara`/`eng`/`osd`) را در `MODELS_DIR` دانلود و SHA-256 هر فایل
را بررسی می‌کند. اجرای دوبارهٔ آن ایمن است؛ برای بررسی نصب موجود بدون دانلود از
`--verify-only` استفاده کنید.

`scripts/run.sh` مهاجرت‌ها را اعمال، فایل‌های ایستا را جمع‌آوری، درگاه و مدل‌ها
را بررسی، gunicorn و کارگر دریافت را اجرا می‌کند و PID ناظر را برای دکمهٔ خروج
می‌نویسد. گزینه‌ها، گزارش‌ها، پاک‌سازی و عیب‌یابی در [run.md](run.md) آمده است.

بدون `requirements-ml.txt` (یا بدون پوشه‌های مدل محلی) برنامه در حالت صریح
«فقط واژگانی» اجرا می‌شود. بدون `requirements-llm.txt` یا فایل GGUF، استخراج و
بازیابی کار می‌کنند و `/health/` دلیل نبود تولید را گزارش می‌کند. runtimeهای
یادگیری ماشین و LLM به‌دلیل حجم/کامپایل و اختیاری بودن برای آزمون استخراج جدا
شده‌اند.

### راه‌اندازی دستی توسعه

جریان دستی معادل برای اشکال‌زدایی اسکریپت‌ها:

```bash
python3.10 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
pip install -r requirements-llm.txt
pip install -r requirements-ml.txt
cp .env.example .env
# برای runserver/خودبارگذاری از پروفایل dev استفاده کنید و کلید واقعی بگذارید:
#   DJANGO_SETTINGS_MODULE=config.settings.dev
python manage.py migrate
DJANGO_SETTINGS_MODULE=config.settings.dev python manage.py runserver 127.0.0.1:8000
DJANGO_SETTINGS_MODULE=config.settings.dev python manage.py run_worker
```

دکمهٔ خروج فقط وقتی کار می‌کند که برنامه زیر نظر `scripts/run.sh` اجرا شود،
چون همان است که `SUPERVISOR_PID_FILE` را می‌نویسد.

## نصب در محیط ایزوله (بدون اینترنت)

بسته را روی ماشین متصل با **همان سیستم‌عامل، معماری CPU و نسخهٔ پایتون** مقصد
بسازید (wheel مربوط به llama.cpp وابسته به سکو است):

```bash
./scripts/setup.sh --dev
./scripts/download_models.sh
./scripts/build_offline_bundle.sh
```

خروجی پیش‌فرض `dist/offline-bundle/` و `dist/offline-bundle.tar.gz` است و شامل:

- `app/` — کد برنامه به‌همراه `models/` درون آن؛
- `wheels/` — همهٔ wheelهای لازم برای `pip install --no-index`، شامل wheel
  محلی `llama-cpp-python` و در صورت درخواست torch؛
- `install.sh` — ساخت `app/.venv`، نصب از `wheels/`، نوشتن `.env`، افزودن
  `TESSDATA_PREFIX` بسته، مهاجرت و بررسی ابزارهای سیستم؛
- `README-OFFLINE.md` و `SHA256SUMS`.

آرشیو را منتقل کنید و سپس:

```bash
sha256sum -c SHA256SUMS          # درون پوشهٔ استخراج‌شده
./install.sh --llm               # اگر wheelهای ML بسته شده‌اند --ml هم بدهید
app/scripts/run.sh
```

ماشین مقصد همچنان به **برنامهٔ** Tesseract (نصب با مدیر بستهٔ سیستم) نیاز دارد؛
دادهٔ آموزشی در بسته است. پس از ساخت بسته هیچ دسترسی شبکه‌ای استفاده نمی‌شود.
برای تنظیم بسته از `--no-llm`، `--no-ml`، `--skip-models`، `--skip-wheels` یا
`--no-archive` استفاده کنید؛ `--dry-run` طرح را چاپ می‌کند.

## ترتیب اجرای نخست

۱. `./scripts/setup.sh ...`
۲. `./scripts/download_models.sh`
۳. `./scripts/run.sh`
۴. <http://127.0.0.1:8000/> را باز کنید، سند بارگذاری کنید و پیشرفت را ببینید.

## پیکربندی

`.env.example` را به `.env` کپی کنید (اسکریپت نصب این کار را می‌کند). همهٔ
متغیرها در [configuration.md](configuration.md) توضیح داده شده‌اند. `.env` را در
مخزن قرار ندهید. `DJANGO_SETTINGS_MODULE=config.settings.prod` پیش‌فرض ایمن است؛
برای خودبارگذاری از `config.settings.dev` استفاده کنید.

## بررسی صحت

```bash
.venv/bin/python manage.py check
.venv/bin/python -m pytest -q
curl -s http://127.0.0.1:8000/health/
.venv/bin/python manage.py llm_status
./scripts/download_models.sh --verify-only
```
