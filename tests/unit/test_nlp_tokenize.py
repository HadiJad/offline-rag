"""Tokenization, light stemming and n-gram tests (Milestone 2)."""

from __future__ import annotations

import pytest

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


def test_tokenize_persian_and_zwnj():
    assert tokenize_words("می\u200cخواهم کتاب بخوانم") == ("میخواهم", "کتاب", "بخوانم")


def test_tokenize_arabic_normalizes_letters_and_harakat():
    assert tokenize_words("كَتَبَ الطَّالِبُ") == ("کتب", "الطالب")


def test_tokenize_english_lowercases_and_strips_punctuation():
    assert tokenize_words("Hello, WORLD! It's fine.") == ("hello", "world", "it", "s", "fine")


def test_tokenize_digits_are_ascii():
    assert tokenize_words("۱۲۳ ٤٥٦ 789") == ("123", "456", "789")


def test_tokenize_min_length_and_stopwords():
    assert tokenize_words("a an the cat", min_length=3) == ("the", "cat")
    assert tokenize_words("the cat and a dog", remove_stopwords=True) == ("cat", "dog")


def test_content_tokens_removes_stopwords():
    assert content_tokens("the book is on the table") == ("book", "table")


@pytest.mark.parametrize(
    ("token", "expected_language"),
    [
        ("کتاب", "fa"),
        ("كتاب", "ar"),
        ("book", "en"),
        ("۱۲۳", "unknown"),
        ("東京", "unknown"),
    ],
)
def test_token_language(token: str, expected_language: str):
    assert token_language(token) == expected_language


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        ("کتابها", "کتاب"),
        ("کتابهای", "کتاب"),
        ("کتابهایی", "کتاب"),
        ("میخواهم", "خواهم"),
        ("نمیخواهم", "خواهم"),
        ("دانشآموزان", "دانشآموزان"),
        ("الكتاب", "كتاب"),
        ("العلوم", "علوم"),
        ("المدارس", "مدارس"),
        ("الله", "الله"),
        ("running", "run"),
        ("studies", "study"),
        ("boxes", "box"),
        ("cars", "car"),
        ("class", "class"),
        ("is", "is"),
        ("news", "news"),
    ],
)
def test_light_stem(token: str, expected: str):
    assert light_stem(token) == expected


def test_light_stem_never_shortens_below_three_characters():
    assert light_stem("می") == "می"
    assert light_stem("ها") == "ها"
    assert light_stem("the") == "the"


def test_stem_tokens():
    assert stem_tokens(("کتابها", "میخواهم")) == ("کتاب", "خواهم")


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        ("the", True),
        ("کتاب", False),
        ("و", True),
        ("في", True),
        ("book", False),
    ],
)
def test_is_stopword(token: str, expected: bool):
    assert is_stopword(token) is expected


def test_char_ngrams_with_boundaries():
    assert char_ngrams("abc", min_n=3, max_n=3, boundary=True) == ("#ab", "abc", "bc#")


def test_char_ngrams_without_boundaries():
    assert char_ngrams("abc", min_n=1, max_n=2, boundary=False) == (
        "a",
        "b",
        "c",
        "ab",
        "bc",
    )


def test_char_ngrams_are_deduplicated():
    assert char_ngrams("aaa", min_n=1, max_n=1, boundary=False) == ("a",)


def test_char_ngrams_validate_range():
    with pytest.raises(ValueError):
        char_ngrams("abc", min_n=4, max_n=2)


def test_tokenize_for_index_builds_three_views():
    tokens = tokenize_for_index("کتابها")
    assert isinstance(tokens, IndexTokens)
    assert tokens.words == ("کتابها",)
    assert tokens.stems == ("کتاب",)
    assert tokens.ngrams
    assert "کتابها" in tokens.as_fts_text()
    assert "کتاب" in tokens.as_fts_text()


def test_tokenize_for_index_can_disable_ngrams():
    tokens = tokenize_for_index("کتابها", include_ngrams=False)
    assert tokens.ngrams == ()
