"""Script-aware tokenization, conservative light stemming and char n-grams.

Lexical retrieval must survive Persian/Arabic spelling variants.  We therefore
index three views of every chunk: normalized words, lightly stemmed words and
character 3–5-grams.  Stemming is intentionally conservative: it only removes
high-confidence affixes and never stems a token below three characters.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from apps.nlp.constants import (
    ARABIC_KAF,
    ARABIC_STOPWORDS,
    ARABIC_YEH,
    ENGLISH_STOPWORDS,
    PERSIAN_KAF,
    PERSIAN_ONLY_LETTERS,
    PERSIAN_STOPWORDS,
    PERSIAN_YEH,
    WORD_RE,
    is_arabic_script_char,
)
from apps.nlp.normalize import normalize_search_text

_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")

_PERSIAN_PREFIXES = ("نمی", "می")
_PERSIAN_SUFFIXES = (
    "هایی",
    "های",
    "ها",
    "ترین",
    "تر",
    "مان",
    "تان",
    "شان",
    "ام",
    "ات",
    "اش",
    "یم",
    "ید",
    "ند",
)
_ARABIC_PREFIXES = ("ال",)
_ARABIC_SUFFIXES = ("ات", "ون", "ين", "ان", "ها", "هم", "كم", "نا")
_ARABIC_PREFIX_EXCEPTIONS = frozenset({"الله", "اللهم", "الآن", "الا", "التي", "الذي"})

_ENGLISH_EXCEPTIONS = frozenset(
    """
    is was has does this his hers ours yours theirs its us as gas bus yes
    news series species analysis basis crisis thesis
    """.split()
)


def _is_ascii_word(token: str) -> bool:
    return all(char.isascii() for char in token)


def token_language(token: str) -> str:
    """Best-effort language of a single token (``fa``/``ar``/``en``)."""

    if _is_ascii_word(token):
        return "en"
    if any(char in PERSIAN_ONLY_LETTERS or char in {PERSIAN_YEH, PERSIAN_KAF} for char in token):
        return "fa"
    if any(char in {ARABIC_YEH, ARABIC_KAF, "\u0629", "\u0649"} for char in token):
        return "ar"
    if token.startswith("ال") and len(token) > 3:
        return "ar"
    if any(is_arabic_script_char(char) for char in token):
        # Arabic-script token with no distinctive cue: default to Persian for
        # stemming purposes.  Persian is the more common target language and
        # this only affects conservative affix stripping.
        return "fa"
    return "unknown"


def tokenize_words(
    text: str,
    *,
    normalize: bool = True,
    lowercase: bool = True,
    min_length: int = 1,
    remove_stopwords: bool = False,
    language: str | None = None,
) -> tuple[str, ...]:
    """Tokenize text into normalized words.

    ``normalize=True`` applies the loose search normalization first, so Arabic
    yeh/kaf and Persian yeh/kaf, digits and diacritics are already unified.
    """

    if normalize:
        text = normalize_search_text(text, strict=False)
    tokens: list[str] = []
    for match in WORD_RE.findall(text):
        token = match.translate(_ASCII_LOWER) if lowercase else match
        if len(token) < min_length:
            continue
        tokens.append(token)
    if remove_stopwords:
        tokens = [token for token in tokens if not is_stopword(token, language)]
    return tuple(tokens)


def is_stopword(token: str, language: str | None = None) -> bool:
    lang = language or token_language(token)
    if lang == "en":
        return token.lower() in ENGLISH_STOPWORDS
    if lang == "fa":
        return token in PERSIAN_STOPWORDS
    if lang == "ar":
        return token in ARABIC_STOPWORDS
    return token in PERSIAN_STOPWORDS or token in ARABIC_STOPWORDS or token.lower() in ENGLISH_STOPWORDS


def _stem_persian(token: str) -> str:
    if len(token) <= 3:
        return token
    result = token
    for suffix in _PERSIAN_SUFFIXES:
        if result.endswith(suffix) and len(result) - len(suffix) >= 3:
            result = result[: -len(suffix)]
            break
    for prefix in _PERSIAN_PREFIXES:
        if result.startswith(prefix) and len(result) - len(prefix) >= 3:
            result = result[len(prefix) :]
            break
    return result


def _stem_arabic(token: str) -> str:
    if len(token) <= 3:
        return token
    result = token
    if result not in _ARABIC_PREFIX_EXCEPTIONS:
        for prefix in _ARABIC_PREFIXES:
            if result.startswith(prefix) and len(result) - len(prefix) >= 3:
                result = result[len(prefix) :]
                break
    for suffix in _ARABIC_SUFFIXES:
        if result.endswith(suffix) and len(result) - len(suffix) >= 3:
            result = result[: -len(suffix)]
            break
    return result


def _stem_english(token: str) -> str:
    lower = token.lower()
    if len(lower) <= 3 or lower in _ENGLISH_EXCEPTIONS:
        return lower
    if lower.endswith("ies") and len(lower) > 4:
        return lower[:-3] + "y"
    if lower.endswith("ing") and len(lower) > 5:
        stem = lower[:-3]
        if len(stem) >= 3 and stem[-1] == stem[-2] and stem[-1] not in "lsz":
            stem = stem[:-1]
        return stem
    if lower.endswith("ed") and len(lower) > 4:
        stem = lower[:-2]
        if len(stem) >= 3 and stem[-1] == stem[-2] and stem[-1] not in "lsz":
            stem = stem[:-1]
        return stem
    if lower.endswith("es") and len(lower) > 4 and not lower.endswith(("ses", "zes", "ces")):
        return lower[:-2]
    if lower.endswith("s") and len(lower) > 3 and not lower.endswith(("ss", "us", "is")):
        return lower[:-1]
    return lower


def light_stem(token: str, language: str | None = None) -> str:
    """Conservatively strip common affixes; never shorten below 3 characters."""

    lang = language or token_language(token)
    if lang == "en":
        return _stem_english(token)
    if lang == "fa":
        return _stem_persian(token)
    if lang == "ar":
        return _stem_arabic(token)
    return token


def stem_tokens(tokens: tuple[str, ...] | list[str], language: str | None = None) -> tuple[str, ...]:
    return tuple(light_stem(token, language) for token in tokens)


def char_ngrams(
    text: str,
    *,
    min_n: int = 3,
    max_n: int = 5,
    per_word: bool = True,
    boundary: bool = True,
    normalize: bool = True,
) -> tuple[str, ...]:
    """Generate character n-grams for spelling-robust lexical matching."""

    if min_n < 1 or max_n < min_n:
        raise ValueError("invalid n-gram range")
    if normalize:
        text = normalize_search_text(text, strict=False)
    words = WORD_RE.findall(text) if per_word else [re.sub(r"\s+", "", text)]
    seen: set[str] = set()
    ngrams: list[str] = []
    for word in words:
        source = f"#{word}#" if boundary else word
        for size in range(min_n, max_n + 1):
            if len(source) < size:
                continue
            for index in range(len(source) - size + 1):
                gram = source[index : index + size]
                if gram not in seen:
                    seen.add(gram)
                    ngrams.append(gram)
    return tuple(ngrams)


@dataclass(frozen=True)
class IndexTokens:
    """All lexical views stored for one chunk."""

    words: tuple[str, ...]
    stems: tuple[str, ...]
    ngrams: tuple[str, ...]

    def as_fts_text(self) -> str:
        """Space-joined text for a single FTS5 column (words + stems + ngrams)."""

        return " ".join((*self.words, *self.stems, *self.ngrams))


def tokenize_for_index(
    text: str,
    *,
    language: str | None = None,
    include_ngrams: bool = True,
    min_ngram: int = 3,
    max_ngram: int = 5,
    normalize: bool = True,
) -> IndexTokens:
    """Build words, stems and char n-grams for FTS5 indexing."""

    words = tokenize_words(text, normalize=normalize)
    stems = stem_tokens(words, language)
    ngrams = (
        char_ngrams(
            text,
            min_n=min_ngram,
            max_n=max_ngram,
            per_word=True,
            normalize=normalize,
        )
        if include_ngrams
        else ()
    )
    return IndexTokens(words=words, stems=stems, ngrams=ngrams)


def content_tokens(text: str, *, language: str | None = None) -> tuple[str, ...]:
    """Tokens without stopwords, useful for query expansion and coverage checks."""

    return tokenize_words(text, remove_stopwords=True, language=language)
