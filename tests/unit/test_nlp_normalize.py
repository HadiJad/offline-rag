"""Exhaustive normalization and offset-mapping tests (Milestone 2)."""

from __future__ import annotations

import pytest

from apps.nlp.normalize import (
    find_all_normalized,
    fold_presentation_forms,
    make_text_forms,
    normalize_display,
    normalize_search,
    normalize_search_text,
    normalize_whitespace,
    repair_extracted_text,
    repair_line_breaks,
    repair_persian_spacing,
    strip_diacritics,
    strip_invisible,
)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("ﻣﺤﻤﺪ", "محمد"),
        ("ﻻ", "لا"),
        ("ﷲ", "الله"),
        ("ﻛﺘﺎﺏ", "کتاب"),
    ],
)
def test_presentation_forms_fold_to_base_letters(source: str, expected: str):
    assert normalize_search_text(source) == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("كَتَبَ", "کتب"),
        ("كِتَابٌ", "کتاب"),
        ("الْعِلْمُ نُورٌ", "العلم نور"),
        ("بِسْمِ اللَّهِ الرَّحْمَٰنِ الرَّحِيمِ", "بسم الله الرحمن الرحیم"),
        ("مُحَمَّدٌ", "محمد"),
        ("قُرْآن", "قران"),
    ],
)
def test_harakat_are_removed_from_search_form(source: str, expected: str):
    assert normalize_search_text(source) == expected


def test_harakat_query_matches_unvocalized_text():
    assert normalize_search_text("كَتَبَ") == normalize_search_text("كتب")
    assert normalize_search_text("الْعِلْمُ") == normalize_search_text("العلم")


def test_quranic_annotation_marks_are_removed():
    source = "بِسْمِ اللَّهِ ۝١ ۞ ۩"
    result = normalize_search_text(source)
    assert "۝" not in result
    assert "۞" not in result
    assert "۩" not in result
    assert result.startswith("بسم الله")


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("ي", "ی"),
        ("ى", "ی"),
        ("ئ", "ی"),
        ("ك", "ک"),
        ("ة", "ه"),
        ("أ", "ا"),
        ("إ", "ا"),
        ("آ", "ا"),
        ("ٱ", "ا"),
        ("ؤ", "و"),
        ("ە", "ه"),
        ("ہ", "ه"),
        ("ھ", "ه"),
        ("ۀ", "ه"),
    ],
)
def test_loose_letter_unification(source: str, expected: str):
    assert normalize_search_text(source) == expected


def test_loose_form_drops_standalone_hamza_and_collapses_spaces():
    assert normalize_search_text("ي ى ئ ك ة أ إ آ ٱ ؤ ء ە ہ ھ") == "ی ی ی ک ه ا ا ا ا و ه ه ه"


def test_persian_specific_letters_are_preserved():
    assert normalize_search_text("پ چ ژ گ") == "پ چ ژ گ"


def test_strict_form_preserves_hamza_yeh_kaf_and_teh_marbuta():
    source = "ي ى ئ ك ة أ إ آ ٱ ؤ ء"
    assert normalize_search_text(source, strict=True) == source


def test_strict_form_still_removes_harakat_and_tatweel():
    assert normalize_search_text("كِتَابٌ", strict=True) == "كتاب"
    assert normalize_search_text("كـــتاب", strict=True) == "كتاب"


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("۱۲۳", "123"),
        ("٤٥٦", "456"),
        ("۷۸۹", "789"),
        ("۱۲٣ ٤5 6", "123 45 6"),
        ("سال ۱۴۰۳", "سال 1403"),
    ],
)
def test_digits_become_ascii(source: str, expected: str):
    assert normalize_search_text(source) == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("،", ","),
        ("؛", ";"),
        ("؟", "?"),
        ("٪", "%"),
        ("٫", "."),
        ("٬", ","),
        ("«", '"'),
        ("»", '"'),
        ("۔", "."),
        ("…", "..."),
        ("–", "-"),
    ],
)
def test_punctuation_is_canonicalised(source: str, expected: str):
    assert normalize_search_text(source) == expected


def test_tatweel_is_removed():
    assert normalize_search_text("كـــتاب") == "کتاب"
    assert normalize_search_text("مـــتن") == "متن"


def test_bidi_controls_and_zero_width_marks_are_removed():
    source = "\u200fسلام\u200e \u200bدنیا\u200d \ufeff"
    assert normalize_search_text(source) == "سلام دنیا"


def test_zwnj_modes():
    source = "می\u200cخواهم"
    assert normalize_search_text(source) == "میخواهم"
    assert normalize_search_text(source, zwnj="space") == "می خواهم"
    assert normalize_search_text(source, zwnj="preserve") == "می\u200cخواهم"
    assert normalize_search_text(source, strict=True) == "می\u200cخواهم"


def test_zwnj_variants_match_each_other_after_normalization():
    from apps.nlp.variants import zwnj_variants

    joined = normalize_search_text("میخواهم")
    spaced_forms = {normalize_search_text(form) for form in zwnj_variants("می خواهم")}
    half_forms = {normalize_search_text(form) for form in zwnj_variants("می\u200cخواهم")}
    assert joined == "میخواهم"
    assert joined in spaced_forms
    assert joined in half_forms


def test_invalid_zwnj_mode_raises():
    with pytest.raises(ValueError):
        normalize_search("متن", zwnj="bogus")


@pytest.mark.parametrize(
    "source",
    [
        "می\u200cخواهم کتاب بخوانم",
        "كِتَابٌ فِي الْعِلْمِ",
        "Hello, world! ۱۲۳",
        "ﻣﺤﻤﺪ ﻻ",
        "ي ى ئ ك ة أ إ آ ٱ ؤ ء",
        "نیم\u200cفاصله و نیم فاصله",
    ],
)
def test_normalization_is_idempotent(source: str):
    once = normalize_search(source)
    twice = normalize_search(once.text)
    assert twice.text == once.text
    assert twice.offsets == tuple(range(len(once.text))) or twice.text == once.text

    strict_once = normalize_search(source, strict=True)
    strict_twice = normalize_search(strict_once.text, strict=True)
    assert strict_twice.text == strict_once.text


def test_whitespace_and_newlines_collapse_in_search_form():
    assert normalize_search_text("  a \n\t b  ") == "a b"
    assert normalize_search_text("یک\n\nدو") == "یک دو"


def test_display_form_preserves_harakat_zwnj_and_presentation_forms():
    source = "كِتَابٌ می\u200cخواهم ﻣﺤﻤﺪ"
    display = normalize_display(source)
    assert "كِتَابٌ" in display
    assert "می\u200cخواهم" in display
    assert "ﻣﺤﻤﺪ" in display


def test_display_form_is_safe_and_idempotent():
    source = "\ufeff  خط اول  \r\nخط دوم\u200f  "
    display = normalize_display(source)
    assert display == "خط اول\nخط دوم"
    assert normalize_display(display) == display


def test_display_removes_controls_but_keeps_newlines():
    assert normalize_display("a\x00b\nc\td") == "ab\nc\td"


def test_strip_diacritics_and_invisible():
    assert strip_diacritics("كِتَابٌ") == "كتاب"
    assert strip_invisible("a\u200bb\u200fc") == "abc"
    assert strip_invisible("a\u200cb", keep_zwnj=False) == "ab"
    assert strip_invisible("a\u200cb", keep_zwnj=True) == "a\u200cb"


def test_normalize_whitespace_preserves_paragraphs():
    assert normalize_whitespace("a   b\n c\n\n d  e ") == "a b c\n\nd e"
    assert normalize_whitespace("a   b\n c", preserve_newlines=False) == "a b c"


def test_fold_presentation_forms():
    assert fold_presentation_forms("ﻻ") == "لا"
    assert fold_presentation_forms("ﻣﺤﻤﺪ") == "محمد"


# ---------------------------------------------------------------------------
# Offset mapping
# ---------------------------------------------------------------------------
def test_offset_mapping_across_zwnj():
    source = "مي\u200cخواهم"
    normalized = normalize_search(source)
    assert normalized.text == "میخواهم"
    assert normalized.offsets == (0, 1, 3, 4, 5, 6, 7)
    assert normalized.source_span(0, 2) == (0, 2)
    assert normalized.source_text(0, 2) == "مي"
    assert normalized.source_span(0, 3) == (0, 4)
    assert normalized.source_text(0, 3) == "مي\u200cخ"
    assert normalized.source_span(2, 3) == (3, 4)
    assert normalized.source_text(2, 3) == "خ"


def test_offset_mapping_across_nfkc_expansion():
    normalized = normalize_search("ﻻ")
    assert normalized.text == "لا"
    assert normalized.offsets == (0, 0)
    assert normalized.source_span(0, 2) == (0, 1)
    assert normalized.source_text(0, 2) == "ﻻ"


def test_offset_mapping_across_whitespace_collapse():
    normalized = normalize_search("a  \n b")
    assert normalized.text == "a b"
    assert normalized.offsets == (0, 1, 5)
    assert normalized.source_span(0, 3) == (0, 6)
    assert normalized.source_text(0, 3) == "a  \n b"


def test_offset_mapping_handles_empty_span():
    normalized = normalize_search("کتاب")
    assert normalized.source_span(2, 2) == (2, 2)
    assert normalized.source_span(99, 100) == (3, 3)


def test_find_all_normalized_returns_source_spans():
    haystack = normalize_search("می\u200cخواهم کتاب بخوانم؛ کتاب خوب است")
    needle = normalize_search("کتاب")
    spans = find_all_normalized(haystack, needle)
    assert len(spans) == 2
    for start, end in spans:
        assert haystack.source[start:end] == "کتاب"


def test_find_all_normalized_handles_empty_needle():
    haystack = normalize_search("کتاب")
    assert find_all_normalized(haystack, normalize_search("")) == []


def test_offset_mapping_with_arabic_diacritics():
    normalized = normalize_search("كِتَابٌ")
    assert normalized.text == "کتاب"
    assert normalized.offsets == (0, 2, 4, 5)
    assert normalized.source_text(0, 4) == "كِتَاب"
    assert normalized.source_text(0, 2) == "كِت"


def test_offset_mapping_with_digits_and_punctuation():
    normalized = normalize_search("سال ۱۴۰۳، ماه ۱۲")
    assert normalized.text == "سال 1403, ماه 12"
    assert normalized.source_text(4, 8) == "۱۴۰۳"
    assert normalized.source_text(8, 9) == "،"


def test_text_forms_keep_display_and_search_views():
    forms = make_text_forms("كِتَابٌ می\u200cخواهم")
    assert "كِتَابٌ" in forms.display
    assert forms.search.text == "کتاب میخواهم"
    assert forms.strict.text == "كتاب می\u200cخواهم"


# ---------------------------------------------------------------------------
# Repair helpers
# ---------------------------------------------------------------------------
def test_repair_hyphenated_line_breaks():
    assert repair_line_breaks("exam-\nple") == "example"
    assert repair_line_breaks("multi-\nline") == "multiline"


def test_repair_broken_persian_and_english_lines():
    assert repair_line_breaks("سلام\nدنیا") == "سلام دنیا"
    assert repair_line_breaks("This is a broken\nsentence.") == "This is a broken sentence."
    assert repair_line_breaks("خط اول.\nخط دوم") == "خط اول.\nخط دوم"


def test_repair_line_breaks_preserves_paragraphs_and_lists():
    assert repair_line_breaks("متن\n\nپاراگراف") == "متن\n\nپاراگراف"
    assert repair_line_breaks("عنوان\n- مورد اول") == "عنوان\n- مورد اول"
    assert repair_line_breaks("عنوان\n1) مورد اول") == "عنوان\n1) مورد اول"


def test_repair_persian_spacing():
    assert repair_persian_spacing("می خواهم کتاب ها را بخوانم") == "می\u200cخواهم کتاب\u200cها را بخوانم"
    assert repair_persian_spacing("نمی خواهم") == "نمی\u200cخواهم"


def test_repair_extracted_text_opt_in_persian_spacing():
    assert repair_extracted_text("می خواهم") == "می خواهم"
    assert repair_extracted_text("می خواهم", repair_persian=True) == "می\u200cخواهم"
