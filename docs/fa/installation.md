# نصب

## پیش‌نیازها

- لینوکس یا مک (ویندوز با WSL2)، x86_64 یا arm64.
- پایتون ۳٫۱۰ به بالا (توصیه: ۳٫۱۱+)، به همراه `python3-venv`.
- Tesseract 5 با داده‌های آموزشی `fas`، `ara`، `eng`.
- حداقل ۴ گیگابایت رم برای پروفایل کوچک مدل؛ ۸ تا ۱۶ گیگابایت توصیه می‌شود.
- حدود ۱۰ گیگابایت فضای دیسک برای مدل‌ها و نمایه‌ها.

## نصب توسعه (با اینترنت)

```bash
git clone <repo> offline-rag
cd offline-rag
python3.10 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
# برای تولید پاسخ لازم است (ساخت llama.cpp؛ پیش‌فرض CPU):
pip install -r requirements-llm.txt
# اختیاری ولی توصیه‌شده برای بازیابی برداری/رتبه‌بندی (دانلود حجیم torch):
pip install -r requirements-ml.txt
cp .env.example .env
python manage.py migrate
python manage.py runserver 127.0.0.1:8000
```

بدون `requirements-ml.txt` (یا بدون پوشه‌های مدل محلی) برنامه در حالت صریح
«فقط واژگانی» اجرا می‌شود. بدون `requirements-llm.txt` یا فایل GGUF، استخراج و
بازیابی کار می‌کنند و `/health/` دلیل نبود تولید را گزارش می‌کند. اسکریپت کامل
`scripts/setup.sh` و `scripts/download_models.sh` در گام ۱۱ ارائه می‌شوند؛ تا آن
زمان برنامهٔ جنگو، استخراج و بازیابی واژگانی قابل اجرا هستند. `requirements.txt`
شامل `faiss-cpu` است؛ runtimeهای یادگیری ماشین و LLM به‌دلیل حجم/کامپایل و
اختیاری بودن برای آزمون استخراج جدا شده‌اند.

## نصب در محیط ایزوله (بدون اینترنت)

روی ماشین متصل با همان سیستم‌عامل و معماری:

```bash
./scripts/download_models.sh
./scripts/build_offline_bundle.sh
```

پوشهٔ `offline_bundle/` را به ماشین مقصد منتقل کنید، سپس:

```bash
tar -xzf offline_bundle.tar.gz
cd offline-rag
./scripts/setup.sh --offline
```

بسته شامل wheelهای پین‌شده، پوشه‌های مدل، tessdata و قلم‌های محلی است. پس از
ساخت بسته هیچ دسترسی شبکه‌ای استفاده نمی‌شود.

## پیکربندی

`.env.example` را به `.env` کپی کنید. همهٔ متغیرها در
[configuration.md](configuration.md) توضیح داده شده‌اند. `.env` را در مخزن
قرار ندهید.

## بررسی صحت

```bash
python manage.py check
python -m pytest
curl -s http://127.0.0.1:8000/health/
```
