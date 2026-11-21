"""Language and script detection tests (Milestone 2)."""

from __future__ import annotations

import pytest

from apps.nlp.language import (
    LanguageResult,
    detect_language,
    detect_script,
    is_rtl,
    language_name,
    language_name_fa,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("این یک متن فارسی است.", "fa"),
        ("دانش نور است و کتاب خواندنی است.", "fa"),
        ("می‌خواهم کتاب بخوانم.", "fa"),
        ("پ چ ژ گ", "fa"),
        ("کتاب", "fa"),
        ("الْعِلْمُ نُورٌ", "ar"),
        ("يكتشف الطالب الكتاب", "ar"),
        ("أريد أن أقرأ الكتاب", "ar"),
        ("هذا كتاب جديد", "ar"),
        ("ة ي ك", "ar"),
        ("Hello world, this is English.", "en"),
        ("A short English sentence.", "en"),
    ],
)
def test_detect_target_language(text: str, expected: str):
    assert detect_language(text).code == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Hello دنیا", "mixed"),
        ("English text با متن فارسی", "mixed"),
        ("کتاب book", "mixed"),
        ("", "unknown"),
        ("   ", "unknown"),
        ("12345 !!!", "unknown"),
        ("東京", "unknown"),
    ],
)
def test_detect_mixed_unknown(text: str, expected: str):
    assert detect_language(text).code == expected


def test_language_result_has_confidence_and_scores():
    result = detect_language("این یک متن فارسی است.")
    assert isinstance(result, LanguageResult)
    assert result.code == "fa"
    assert 0.0 <= result.confidence <= 1.0
    assert result.scores["fa"] > 0
    assert result.is_rtl is True
    assert result.is_mixed is False


def test_english_is_not_rtl():
    assert detect_language("hello").is_rtl is False


def test_invalid_language_code_rejected():
    with pytest.raises(ValueError):
        LanguageResult("xx", 0.5)


def test_confidence_bounds_rejected():
    with pytest.raises(ValueError):
        LanguageResult("fa", 1.5)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("سلام دنیا", "arabic"),
        ("hello world", "latin"),
        ("سلام hello", "mixed"),
        ("", "none"),
        ("東京", "other"),
    ],
)
def test_detect_script(text: str, expected: str):
    assert detect_script(text) == expected


def test_rtl_helpers():
    assert is_rtl("fa") is True
    assert is_rtl("ar") is True
    assert is_rtl("en") is False
    assert is_rtl("سلام") is True
    assert is_rtl("hello") is False


def test_language_names():
    assert language_name("fa") == "Persian"
    assert language_name_fa("fa") == "فارسی"
    assert language_name("ar") == "Arabic"
    assert language_name_fa("ar") == "عربی"
    assert language_name("xx") == "xx"
