# Demo questions

Use these after uploading the files from this directory. They exercise grounded
answering, citations, cross-lingual retrieval and refusal.

## English

| Upload | Question | Expected behaviour |
|---|---|---|
| `en/silk-road.txt` | What did merchants exchange along the Silk Road? | Grounded answer with a citation and quote |
| `en/silk-road.txt` | Who coined the term “Silk Road” and when? | Grounded answer (Ferdinand von Richthofen, 1877) |
| `en/silk-road.txt` | Why did the overland trade decline? | Grounded answer (sea routes became faster/safer) |
| `fa/iran.txt` | What is the capital of Iran? | Cross-lingual answer from a Persian document |
| `en/silk-road.txt` | What was the population of China in 1800? | Refusal: not found in the selected documents |

## فارسی

| سند | پرسش | رفتار مورد انتظار |
|---|---|---|
| `fa/iran.txt` | پایتخت ایران کدام شهر است؟ | پاسخ مستند با ارجاع و نقل‌قول |
| `fa/iran.txt` | بلندترین قلهٔ ایران چه نام دارد و چند متر است؟ | پاسخ مستند (دماوند، ۵۶۱۰ متر) |
| `fa/iran.txt` | نوروز چه زمانی برگزار می‌شود؟ | پاسخ مستند (۲۰ یا ۲۱ مارس) |
| `en/silk-road.txt` | مسیر ابریشم چه چیزهایی را به هم وصل می‌کرد؟ | بازیابی بین‌زبانی از سند انگلیسی |
| `fa/iran.txt` | جمعیت تهران در سال ۱۹۰۰ چقدر بود؟ | امتناع: در اسناد انتخاب‌شده یافت نشد |

## العربية

| المستند | السؤال | السلوك المتوقع |
|---|---|---|
| `ar/water.txt` | عند أي درجة يتجمد الماء؟ | إجابة موثقة مع اقتباس (صفر مئوية) |
| `ar/water.txt` | ما حالات الماء الثلاث؟ | إجابة موثقة (صلبة، سائلة، غازية) |
| `ar/water.txt` | كم نسبة الماء من سطح الأرض؟ | إجابة موثقة (نحو سبعين بالمئة) |

Questions with diacritics and without them must retrieve the same evidence:
try `عِنْدَ أَيِّ دَرَجَةٍ يَتَجَمَّدُ الْمَاءُ؟` and
`عند اي درجة يتجمد الماء؟`.

## Question bank

`fa/iran.txt`, `ar/water.txt` and `en/silk-road.txt` each end with an exam
question (and answer key). Ask the question exactly as written to exercise the
stored-key path; the UI should return the keyed option without calling the LLM.

## Mixed content

With `mixed/cache.txt` selected, ask in English *or* Persian:

- “What header controls how long a response is cached?”
- «برای پاسخ‌های خصوصی چه هدری باید تنظیم شود؟»

The expected answer is grounded in the mixed-language passage.
