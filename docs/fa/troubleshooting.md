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

بستهٔ `tesseract-ocr-ara` را نصب کنید یا `ara.traineddata` را از
`tessdata_best` در پوشهٔ tessdata سیستم قرار دهید. اسکریپت کامل: گام ۱۱.

## مدل‌ها پیدا نمی‌شوند

مدل‌ها عمداً در مخزن قرار نمی‌گیرند. روی ماشین متصل
`scripts/download_models.sh` را اجرا کنید (گام ۱۱) یا پوشهٔ `models/` آماده را
کپی کنید. در زمان اجرا برنامه هرگز مدل دانلود نمی‌کند.

## اجرای production شروع نمی‌شود

`config.settings.prod` به `DJANGO_SECRET_KEY` در `.env` نیاز دارد:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

## گزارش‌ها

گزارش برنامه در `logs/app.log` (چرخشی) و کنسول نوشته می‌شود. سطح را با
`LOG_LEVEL=DEBUG` بالا ببرید.
