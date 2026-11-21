"""Unicode ranges, letter maps and lexical resources for fa/ar/en processing.

The tables here are deliberately explicit: Persian/Arabic search quality depends
on small distinctions (Arabic vs Persian yeh/kaf, hamza forms, ZWNJ) that are
easy to lose behind generic Unicode helpers.  Every rule is documented in
``docs/en/nlp.md`` and covered by ``tests/unit/test_nlp_normalize.py``.
"""

from __future__ import annotations

import re

# ---------------------------------------------------------------------------
# Script ranges
# ---------------------------------------------------------------------------
ARABIC_BLOCK_START = 0x0600
ARABIC_BLOCK_END = 0x06FF
ARABIC_SUPPLEMENT_START = 0x0750
ARABIC_SUPPLEMENT_END = 0x077F
ARABIC_EXTENDED_A_START = 0x08A0
ARABIC_EXTENDED_A_END = 0x08FF
PRESENTATION_FORMS_A_START = 0xFB50
PRESENTATION_FORMS_A_END = 0xFDFF
PRESENTATION_FORMS_B_START = 0xFE70
PRESENTATION_FORMS_B_END = 0xFEFF

ZWNJ = "\u200c"  # zero-width non-joiner (Persian half-space)
ZWJ = "\u200d"
BOM = "\ufeff"
TATWEEL = "\u0640"

# Arabic diacritics / harakat and Quranic annotation marks.  These are removed
# from the search form but preserved verbatim in the display form.
DIACRITIC_RANGES: tuple[tuple[int, int], ...] = (
    (0x0610, 0x061A),  # Arabic signs (madda, hamza above/below, etc.)
    (0x064B, 0x065F),  # tanween, harakat, shadda, sukun, etc.
    (0x0670, 0x0670),  # superscript alef
    (0x06D6, 0x06ED),  # Quranic annotation signs, small marks, sajdah
    (0x08D3, 0x08E1),  # Arabic Extended-A marks
    (0x08E3, 0x08FF),  # Arabic Extended-A combining marks
)

# Characters that are invisible formatting/control and must never reach the
# search form.  ZWNJ is handled separately because it is meaningful in Persian.
INVISIBLE_CHARS = frozenset(
    {
        "\u00ad",  # soft hyphen
        "\u061c",  # Arabic letter mark
        "\u180e",  # Mongolian vowel separator
        "\u200b",  # zero-width space
        "\u200d",  # zero-width joiner
        "\u200e",  # left-to-right mark
        "\u200f",  # right-to-left mark
        "\u202a",  # LRE
        "\u202b",  # RLE
        "\u202c",  # PDF
        "\u202d",  # LRO
        "\u202e",  # RLO
        "\u2060",  # word joiner
        "\u2066",  # LRI
        "\u2067",  # RLI
        "\u2068",  # FSI
        "\u2069",  # PDI
        BOM,
    }
)

# Persian-specific letters used both for normalization and language detection.
PERSIAN_ONLY_LETTERS = frozenset("پچژگ")
PERSIAN_YEH = "\u06cc"  # ی
PERSIAN_KAF = "\u06a9"  # ک
ARABIC_YEH = "\u064a"  # ي
ARABIC_KAF = "\u0643"  # ك

# Loose search-form unification.  None means "drop from the search form".
LOOSE_LETTER_MAP: dict[str, str | None] = {
    # Arabic/Persian yeh family -> Persian yeh
    "\u064a": PERSIAN_YEH,  # ي
    "\u0649": PERSIAN_YEH,  # ى
    "\u0626": PERSIAN_YEH,  # ئ
    # Arabic kaf -> Persian kaf
    "\u0643": PERSIAN_KAF,  # ك
    # Teh marbuta -> heh
    "\u0629": "\u0647",  # ة -> ه
    "\u06c3": "\u0647",  # ۃ -> ه
    # Alef with hamza/madda/wasla -> bare alef
    "\u0623": "\u0627",  # أ
    "\u0625": "\u0627",  # إ
    "\u0622": "\u0627",  # آ
    "\u0671": "\u0627",  # ٱ
    "\u0672": "\u0627",  # ٲ
    "\u0673": "\u0627",  # ٳ
    "\u0675": "\u0627",  # ٵ
    # Waw with hamza -> waw
    "\u0624": "\u0648",  # ؤ
    # Hamza on its own is dropped in the loose form.
    "\u0621": None,  # ء
    "\u0654": None,  # hamza above (combining)
    "\u0655": None,  # hamza below (combining)
    # Heh variants -> heh
    "\u06d5": "\u0647",  # ە
    "\u06c1": "\u0647",  # ہ
    "\u06be": "\u0647",  # ھ
    "\u06c0": "\u0647",  # ۀ
    "\u06c2": "\u0647",  # ۂ
    "\u06d2": "\u06d2",  # ے (Urdu yeh) is kept
}

# Punctuation canonicalisation for the search form.  Display keeps the original.
PUNCTUATION_MAP: dict[str, str] = {
    "\u060c": ",",  # ، Arabic comma
    "\u061b": ";",  # ؛ Arabic semicolon
    "\u061f": "?",  # ؟ Arabic question mark
    "\u066a": "%",  # ٪ Arabic percent
    "\u066b": ".",  # ٫ Arabic decimal separator
    "\u066c": ",",  # ٬ Arabic thousands separator
    "\u06d4": ".",  # ۔ Urdu full stop
    "\u00ab": '"',  # «
    "\u00bb": '"',  # »
    "\u2018": "'",
    "\u2019": "'",
    "\u201a": "'",
    "\u201b": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u201e": '"',
    "\u201f": '"',
    "\u2010": "-",
    "\u2011": "-",
    "\u2012": "-",
    "\u2013": "-",
    "\u2014": "-",
    "\u2015": "-",
    "\u2212": "-",
    "\u2026": "...",
    "\u00a0": " ",
    "\u2007": " ",
    "\u202f": " ",
}

PERSIAN_DIGITS = "۰۱۲۳۴۵۶۷۸۹"
ARABIC_INDIC_DIGITS = "٠١٢٣٤٥٦٧٨٩"
ASCII_DIGITS = "0123456789"

DIGIT_TO_ASCII: dict[str, str] = {
    **{ch: str(i) for i, ch in enumerate(PERSIAN_DIGITS)},
    **{ch: str(i) for i, ch in enumerate(ARABIC_INDIC_DIGITS)},
}

# ---------------------------------------------------------------------------
# Stopwords (small, conservative lists; not used to drop evidence by default)
# ---------------------------------------------------------------------------
PERSIAN_STOPWORDS = frozenset(
    """
    و در به از که این را با برای است آن تا هم یا اگر اما ولی چون چرا چه کدام
    یک دو سه نه بله خود بر بی پس نیز شده شود شد بودن بود دارد دارند داشت
    داشتند می‌شود می‌کند می‌کنند نمی‌شود نمی‌کند های هایی ها ای آیا هر همه
    """.split()
)
ARABIC_STOPWORDS = frozenset(
    """
    في من على إلى عن أن إن كان كانت هذا هذه هؤلاء ذلك تلك التي الذي الذين
    ما لا لم لن هل هو هي هم هن ثم قد كل بعض بين مع أو و أي أيها يا إلى
    """.split()
)
ENGLISH_STOPWORDS = frozenset(
    """
    a an the and or but if then than of in on at to for from by with without
    is are was were be been being am do does did have has had having this that
    these those it its as not no yes can could should would will shall may
    might must about into over under between among what which who whom whose
    when where why how
    """.split()
)

# Word cues for Persian vs Arabic language detection.  These are deliberately
# distinctive rather than exhaustive; script statistics carry most of the weight.
PERSIAN_WORD_CUES = frozenset(
    """
    است که این را برای با از در می نمی شود کرد های یک دو آن خود بر تا هم نیز
    بود شد دارد دارند داشت می‌شود می‌کند می‌کنند نمی‌شود نمی‌کند کتاب دانش
    سلام خواهم می‌خواهم دنیا زبان فارسی ایران تهران امروز فردا خوب بسیار
    """.split()
)
ARABIC_WORD_CUES = frozenset(
    """
    في من على إلى هذا هذه التي الذي كان مع عن أن لا ما هو هي ثم قد كل بين
    العلم نور كتاب السلام عليكم يكتشف العربية اللغة اليوم غدا جيد جدا
    """.split()
)

WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)


def is_arabic_script_char(ch: str) -> bool:
    """True for Arabic-script letters (including presentation forms)."""

    code = ord(ch)
    if 0x0621 <= code <= 0x063A or 0x0641 <= code <= 0x064A:
        return True
    if 0x066E <= code <= 0x06D3:
        return True
    if 0x06FA <= code <= 0x06FF:
        return True
    if ARABIC_SUPPLEMENT_START <= code <= ARABIC_SUPPLEMENT_END:
        return True
    if ARABIC_EXTENDED_A_START <= code <= ARABIC_EXTENDED_A_END:
        return True
    if PRESENTATION_FORMS_A_START <= code <= PRESENTATION_FORMS_A_END:
        return True
    if PRESENTATION_FORMS_B_START <= code <= PRESENTATION_FORMS_B_END:
        return True
    return False


def is_diacritic(ch: str) -> bool:
    code = ord(ch)
    return any(start <= code <= end for start, end in DIACRITIC_RANGES)


def is_invisible(ch: str) -> bool:
    return ch in INVISIBLE_CHARS or ch == ZWNJ or ch == ZWJ


def to_ascii_digits(text: str) -> str:
    return "".join(DIGIT_TO_ASCII.get(ch, ch) for ch in text)


def to_persian_digits(text: str) -> str:
    return text.translate(str.maketrans(ASCII_DIGITS, PERSIAN_DIGITS))


def to_arabic_indic_digits(text: str) -> str:
    return text.translate(str.maketrans(ASCII_DIGITS, ARABIC_INDIC_DIGITS))


def has_persian_letters(text: str) -> bool:
    return any(ch in PERSIAN_ONLY_LETTERS for ch in text)
