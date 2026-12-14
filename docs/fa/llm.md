# مدل زبانی محلی

پروژه مدل دستوری چندزبانه را **درون فرایند** با `llama-cpp-python` و یک فایل
GGUF محلی اجرا می‌کند. نه Ollama، نه سرور مدل و نه فراخوانی شبکه‌ای وجود ندارد.
اجرا فقط با CPU پشتیبانی می‌شود؛ انتقال لایه‌ها به GPU با تعداد لایه و در صورت
پشتیبانی runtime نصب‌شده تنظیم می‌شود.

لایهٔ پرسش‌وپاسخ فقط با `LLMBackend` در `apps/llm/base.py` کار می‌کند، نه با
llama.cpp؛ بنابراین افزودن runtime جایگزین (مثلاً `transformers` از Hugging Face)
بدون تغییر پرامپت‌ها، بازیابی یا راستی‌آزمایی ممکن است.

## چرا Qwen2.5 با قالب GGUF

| پروفایل | مدل | کوانتیزه | حجم تقریبی | مجوز |
|---|---|---|---|---|
| `small` | Qwen2.5-3B-Instruct | Q4_K_M | ۲٫۰ گیبی‌بایت | Apache-2.0 |
| `medium` | Qwen2.5-7B-Instruct | Q4_K_M | ۴٫۵ گیبی‌بایت | Apache-2.0 |
| `large` | Qwen2.5-14B-Instruct | Q4_K_M | ۸٫۶ گیبی‌بایت | Apache-2.0 |

Qwen2.5-Instruct برای اندازهٔ خود پوشش خوبی از فارسی/عربی/انگلیسی، مجوز آزاد،
انتشار رسمی GGUF و قالب ChatML دارد که llama.cpp پایدار پشتیبانی می‌کند.
پروفایل‌ها تنظیمات‌اند نه کد: `LLM_PROFILE=small|medium|large` به‌همراه مسیر
اختیاری فایل هر پروفایل. اعداد واقعی کیفیت/سرعت هنوز به دانلود GGUF نیاز دارند؛
`scripts/eval.py --llm auto` مسیر اندازه‌گیری است. اگر مدل محلی بهتری برنده شود
فقط پیش‌فرض‌های registry تغییر می‌کند. تصمیم در `DECISIONS.md` D-015.

## معماری

```mermaid
flowchart LR
    QA[خط لولهٔ پاسخ apps.qa] --> API[LLMBackend.generate]
    API --> REG[registry: کش + حل پروفایل]
    REG --> RES[profiles.resolve_model_file]
    RES --> FS[(models/llm/*.gguf)]
    API --> CPP[llama-cpp-python درون‌فرایندی]
    CPP --> FS
    QA --> CAN[CancellationToken]
    CAN -. بررسی بین دلتاها .-> CPP
    HEALTH[/health/ + llm_status] --> REG
```

## نقشهٔ ماژول‌ها

| ماژول | هدف |
|---|---|
| `apps/llm/base.py` | رابط، پیام‌ها، گزینه‌های تولید، لغو، وضعیت، خطاها، تخمین توکن، قالب ChatML/plain |
| `apps/llm/profiles.py` | حل پروفایل→فایل، اعتبارسنجی مسیر محلی، بررسی هدر GGUF، حجم خوانا |
| `apps/llm/llama_cpp_backend.py` | بارگذاری تنبل، بررسی زمینه، جریان، لغو، تولید سریال |
| `apps/llm/registry.py` | کارخانه، کش فرایندی، وضعیت/وضعیت عمومی، reset |
| `apps/llm/management/commands/llm_status.py` | بررسی آمادگی بدون بارگذاری مدل |

README کوتاه ماژول در `apps/llm/README.md` است.

## قرارداد داده

```python
ChatMessage(role="system" | "user" | "assistant", content=str)

GenerationOptions(
    max_tokens=768,
    temperature=0.0,
    top_p=0.95,
    repeat_penalty=1.05,
    stop=("<|im_end|>",),
    seed=-1,
)

LLMBackend.generate(messages, options=None, cancellation=None) -> Iterator[str]
LLMBackend.generate_text(...) -> str          # راحتی
LLMBackend.count_tokens(text) -> int          # دقیق بعد از بارگذاری، تخمینی قبل از آن
LLMBackend.close() -> None
```

`GenerationOptions` هنگام ساخت اعتبارسنجی می‌شود (دما ۰ تا ۲، top-p در (۰,۱]،
جریمهٔ تکرار ۱ تا ۲، حداقل یک توکن خروجی). `ChatMessage` نقش ناشناخته و گفت‌وگوی
خالی را رد می‌کند.

### لغو

```python
token = CancellationToken()
answer = backend.generate(messages, cancellation=token)
next(answer)          # نخستین دلتا
token.cancel()        # دکمهٔ توقف رابط
list(answer)          # سریع متوقف می‌شود؛ دلتای دیگری ندارد
```

توکن thread-safe است. بک‌اند آن را پیش از بارگذاری درخواست لغوشده، پیش از تولید
و بین هر دلتا بررسی می‌کند. متن جزئیِ تولیدشده حفظ می‌شود تا رابط بتواند آن را
نشان دهد.

## حل مدل

```text
LLM_MODEL_PATH_<PROFILE>   (مثلاً LLM_MODEL_PATH_MEDIUM)
  ← LLM_MODEL_PATH
  ← LLM_MODEL_DIR/<نام استاندارد>
  ← جست‌وجوی قطعی: *.gguf شامل نشانهٔ اندازهٔ پروفایل، instruct/chat، ترجیح q4_k_m
```

نامزد باید فایل محلی معمولی، حداقل ۱ کیبی‌بایت و با بایت‌های جادویی `GGUF` شروع
شود؛ نسخهٔ GGUF گزارش می‌شود. URL و هر رشتهٔ شامل `://` رد می‌شود. مجموعهٔ
تکه‌تکه (shard) هنوز پشتیبانی نمی‌شود.

نام‌های استاندارد در `models/README.md` آمده‌اند؛ پوشهٔ `models/` در git نیست.
`scripts/download_models.sh` آن‌ها را با checksum می‌آورد. برای کپی
دستی در محیط ایزوله، `python manage.py llm_status` هدر/حجم را بررسی می‌کند.

## چرخهٔ عمر و کش

بارگذاری GGUF سه تا چهارده میلیارد پارامتری در هر درخواست ممکن نیست.
`get_llm_backend()` یک بک‌اند در هر فرایند کش می‌کند؛ کلید شامل بک‌اند، پروفایل،
مسیر مدل، زمینه، رشته‌ها، لایه‌های GPU، اندازهٔ دسته و قالب چت است. با تغییر هر
جزء، مدل قبلی بسته و بک‌اند تنبل تازه برگردانده می‌شود. `reset_llm_backend()`
برای تغییر تنظیمات، آزمون و خاموشی ارائه شده است. برنامهٔ وب، استخراج و بازیابی
هرگز مدل را ضمنی بار نمی‌کنند.

`llm_status()` و `/health/` مدل را بار نمی‌کنند؛ فقط
`importlib.util.find_spec("llama_cpp")` و فایل محلی را بررسی می‌کنند تا نبود مدل
صفحهٔ اصلی را معطل نکند.

## قالب‌های پرامپت

| `LLM_CHAT_FORMAT` | رفتار |
|---|---|
| `auto` (پیش‌فرض) | `create_chat_completion`؛ llama.cpp از قالب داخل GGUF استفاده می‌کند |
| `chatml` | ChatML قطعی (`<|im_start|>role … <|im_end|>`) با `create_completion` |
| `plain` | برچسب‌های `SYSTEM:`/`USER:`/`ASSISTANT:` با `create_completion` |

`format_prompt()` برای گزارش/آزمون عمومی است و در محاسبهٔ زمینه استفاده می‌شود.
در حالت `auto` مقدار کمی برای قالب اضافه می‌شود چون قالب دقیق داخل llama.cpp
رندر می‌شود.

## محاسبهٔ زمینه

پیش از تولید، بک‌اند پرامپت را رندر و توکن‌ها را می‌شمارد:

* پس از بارگذاری با `llama.tokenize` (دقیق)؛
* پیش از بارگذاری با تخمین قطعی (واژه ÷ ۱٫۳۵ یا نویسه ÷ ۳، هر کدام بزرگ‌تر) به‌علاوهٔ
  سهم قالب در حالت `auto`.

اگر `prompt_tokens + max_tokens > LLM_CONTEXT_SIZE` باشد،
`LLMContextOverflowError` با تعداد لازم/موجود بالا می‌آید. بک‌اند هرگز شواهد را
بی‌صدا قطع نمی‌کند؛ گام ۹ زمینهٔ بازیابی و تاریخچه را پیش از فراخوانی در این بودجه
می‌آراید.

## سیاست تولید

* دما پیش‌فرض `0.0` است، چنان‌که برای پاسخ مستندمحور لازم است.
* `max_tokens` (پیش‌فرض ۷۶۸) جای استناد/نقل قول را در پاسخ باز می‌گذارد.
* دنباله‌های توقف پیش‌فرض `<|im_end|>` هستند؛ کاربر `plain`/`chatml` می‌تواند با
  `LLM_STOP_SEQUENCES` (جداشده با ویرگول) نشانهٔ پایان اضافه کند.
* در هر فرایند یک تولید هم‌زمان (`RLock`)؛ زمینهٔ llama.cpp thread-safe نیست.
* خطاهای runtime به `LLMError` و مدل/runtime غیرقابل‌بارگذاری به
  `LLMUnavailableError` تبدیل می‌شوند.
* تلاش دوباره یا مدل جایگزین پنهان وجود ندارد. گام ۹ دربارهٔ تولید دوباره با
  پرامپت سخت‌گیرانه‌تر یا امتناع تصمیم می‌گیرد.

## پیکربندی

| متغیر | پیش‌فرض | معنا |
|---|---|---|
| `LLM_PROFILE` | `small` | `small`، `medium`، `large` |
| `LLM_BACKEND` | `llama_cpp` | شناسهٔ بک‌اند (`disabled` هم پذیرفته می‌شود) |
| `LLM_MODEL_DIR` | `./models/llm` | پوشهٔ جست‌وجوی GGUF پروفایل |
| `LLM_MODEL_PATH` | خالی | بازنویسی مسیر فایل محلی |
| `LLM_MODEL_PATH_SMALL` / `_MEDIUM` / `_LARGE` | خالی | بازنویسی هر پروفایل (بالاترین اولویت) |
| `LLM_CONTEXT_SIZE` | `4096` | پنجرهٔ زمینه به توکن |
| `LLM_THREADS` | نیمی از CPUها | رشته‌های CPU |
| `LLM_TEMPERATURE` | `0.0` | دمای نمونه‌گیری |
| `LLM_TOP_P` | `0.95` | نمونه‌گیری هسته‌ای |
| `LLM_REPEAT_PENALTY` | `1.05` | جریمهٔ تکرار |
| `LLM_MAX_TOKENS` | `768` | بودجهٔ پیش‌فرض پاسخ |
| `LLM_SEED` | `-1` | بذر قطعی؛ `-1` = پیش‌فرض runtime |
| `LLM_GPU_LAYERS` | `0` | لایه‌های منتقل‌شده به GPU؛ ۰ = CPU |
| `LLM_BATCH_SIZE` | `512` | دستهٔ پرامپت llama.cpp |
| `LLM_CHAT_FORMAT` | `auto` | `auto`، `chatml`، `plain` |
| `LLM_STOP_SEQUENCES` | `<|im_end|>` | دنباله‌های توقف جداشده با ویرگول |
| `LLM_VERBOSE` | `0` | گزارش بومی llama.cpp |

## آمادگی و عیب‌یابی

```bash
python manage.py llm_status
python manage.py llm_status --profile medium --json
curl -s http://127.0.0.1:8000/health/ | python -m json.tool
```

دلایل رایج وضعیت:

| دلیل | رفع |
|---|---|
| `llama-cpp-python is not installed` | `pip install -r requirements-llm.txt` (ساخته‌شده برای همین پایتون/سیستم) |
| `Model file not found` / `No GGUF model` | فایل را با نام استاندارد در `models/llm/` بگذارید یا `LLM_MODEL_PATH` را تنظیم کنید |
| `does not start with the GGUF magic header` | فایل خراب یا غیر GGUF است؛ دوباره کپی و حجم را بررسی کنید |
| `Unsupported LLM backend` | `LLM_BACKEND=llama_cpp` بگذارید |
| `backend is disabled` | `LLM_BACKEND=disabled` را بردارید |
| سرریز زمینه هنگام پرسش | زمینه/تاریخچه را کم یا `LLM_CONTEXT_SIZE` را زیاد کنید |
| `Illegal instruction` هنگام بارگذاری | wheel برای دستورهای جدیدتر CPU ساخته شده؛ با `GGML_NATIVE=OFF` و `GGML_AVX2=OFF` دوباره بسازید (پایین) |

خطای بارگذاری پس از وضعیت معتبر معمولاً یعنی wheel ناسازگار، فایل خراب یا کمبود
RAM. پروفایل `small` و رشته‌های کمتر را امتحان کنید. زیر فشار حافظه
`LLM_CONTEXT_SIZE` و `LLM_BATCH_SIZE` را کم کنید.

### پردازنده‌های بدون AVX2/FMA/F16C/BMI2

wheel آمادهٔ CPU ممکن است روی پردازنده‌های قدیمی‌تر x86-64 (مثلاً Sandy Bridge)
با `Illegal instruction` از کار بیفتد. یک wheel قابل‌حمل بسازید:

```bash
CMAKE_ARGS="-DGGML_NATIVE=OFF -DGGML_AVX=ON -DGGML_AVX2=OFF \
  -DGGML_FMA=OFF -DGGML_F16C=OFF -DGGML_BMI2=OFF" \
  pip install --no-binary llama-cpp-python llama-cpp-python==0.3.38
```

ساخت به زنجیرهٔ ابزار C++ و چند دقیقه زمان نیاز دارد؛ روی ماشین کم‌حافظه
`CMAKE_BUILD_PARALLEL_LEVEL` را پایین نگه دارید. فایل GGUF کوچک‌تر از پیش‌فرض
پروفایل (مثلاً 1.5B با Q4_K_M) با تنظیم `LLM_MODEL_PATH` کار می‌کند؛ پروفایل
تنظیمات را انتخاب می‌کند، نه نام فایل را.

## آزمون‌ها

```bash
.venv/bin/python -m pytest tests/unit/test_llm_*.py -q
```

هیچ آزمونی `llama_cpp` را import یا مدل دانلود نمی‌کند. کارخانهٔ جعلی دقیقاً همان
kwargs runtime واقعی را می‌گیرد، بنابراین تنظیمات زمینه/رشته/GPU و مسیر مدل بررسی
می‌شود. آزمون‌ها پروفایل‌ها، رد URL، هدر GGUF نامعتبر، جریان، پرامپت ChatML/plain،
لغو، سرریز زمینه، شمارش توکن، بسته‌بندی خطای runtime، بارگذاری دوبارهٔ کش،
وضعیت/سلامت/CLI و بک‌اند غیرفعال/ناشناخته را پوشش می‌دهند.

## چگونه تغییر دهیم

* **مدل متفاوت** — GGUF را کپی و `LLM_MODEL_PATH_<PROFILE>` را تنظیم کنید. سیاست
  پاسخ و آزمون‌ها را نگه دارید؛ `llm_status` را دوباره اجرا کنید.
* **runtime تازه** — `LLMBackend` را پیاده و شاخهٔ کارخانه اضافه کنید. اعتبارسنجی
  `GenerationOptions`، لغو و محاسبهٔ زمینه را دور نزنید.
* **تنظیم سخت‌افزار** — `LLM_GPU_LAYERS`، `LLM_THREADS`، `LLM_BATCH_SIZE`.
* **قالب تازه** — `LLM_CHAT_FORMAT` و `format_prompt()` را با رندر قطعی گسترش دهید
  و آزمون واحد بنویسید.
* **گفت‌وگوی بلندتر** — گام ۹ باید زمینهٔ مشترک را میان پرامپت سیستم، شواهد و
  تاریخچه تقسیم کند؛ بک‌اند فقط حد سخت را اعمال می‌کند.
