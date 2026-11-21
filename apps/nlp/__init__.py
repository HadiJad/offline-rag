"""Multilingual NLP primitives for Persian, Arabic and English.

Public API
----------
- :func:`normalize_display` / :func:`normalize_search` / :func:`make_text_forms`
- :class:`NormalizedText` with source offset mapping
- :func:`detect_language` / :func:`detect_script`
- :func:`tokenize_words` / :func:`tokenize_for_index` / :func:`light_stem`
- :func:`generate_query_variants` / :func:`expand_query_terms`
"""

from apps.nlp.language import (
    LanguageResult,
    detect_language,
    detect_script,
    is_rtl,
    language_name,
    language_name_fa,
)
from apps.nlp.normalize import (
    NormalizedText,
    TextForms,
    find_all_normalized,
    fold_presentation_forms,
    make_text_forms,
    normalize_display,
    normalize_loose,
    normalize_search,
    normalize_search_text,
    normalize_strict,
    normalize_whitespace,
    repair_extracted_text,
    repair_line_breaks,
    repair_persian_spacing,
    strip_diacritics,
    strip_invisible,
)
from apps.nlp.tokenize import (
    IndexTokens,
    char_ngrams,
    content_tokens,
    is_stopword,
    light_stem,
    stem_tokens,
    token_language,
    tokenize_for_index,
    tokenize_words,
)
from apps.nlp.variants import (
    QueryVariant,
    affix_variants,
    digit_variants,
    expand_query_terms,
    generate_query_variants,
    letter_variants,
    query_variant_texts,
    word_variants,
    zwnj_variants,
)

__all__ = [
    "IndexTokens",
    "LanguageResult",
    "NormalizedText",
    "QueryVariant",
    "TextForms",
    "affix_variants",
    "char_ngrams",
    "content_tokens",
    "detect_language",
    "detect_script",
    "digit_variants",
    "expand_query_terms",
    "find_all_normalized",
    "fold_presentation_forms",
    "generate_query_variants",
    "is_rtl",
    "is_stopword",
    "language_name",
    "language_name_fa",
    "letter_variants",
    "light_stem",
    "make_text_forms",
    "normalize_display",
    "normalize_loose",
    "normalize_search",
    "normalize_search_text",
    "normalize_strict",
    "normalize_whitespace",
    "query_variant_texts",
    "repair_extracted_text",
    "repair_line_breaks",
    "repair_persian_spacing",
    "stem_tokens",
    "strip_diacritics",
    "strip_invisible",
    "token_language",
    "tokenize_for_index",
    "tokenize_words",
    "word_variants",
    "zwnj_variants",
]
