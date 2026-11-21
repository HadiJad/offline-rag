"""Query variant and expansion tests (Milestone 2)."""

from __future__ import annotations

import pytest

from apps.nlp.variants import (
    affix_variants,
    digit_variants,
    expand_query_terms,
    generate_query_variants,
    letter_variants,
    query_variant_texts,
    word_variants,
    zwnj_variants,
)


def test_zwnj_variants_for_half_space_word():
    variants = zwnj_variants("می\u200cخواهم")
    assert "می\u200cخواهم" in variants
    assert "میخواهم" in variants
    assert "می خواهم" in variants


def test_zwnj_variants_for_space_form():
    assert "می\u200cخواهم" in zwnj_variants("می خواهم")


def test_zwnj_variants_for_suffix():
    assert "کتاب\u200cها" in zwnj_variants("کتاب ها")
    assert "کتاب\u200cهای" in zwnj_variants("کتاب های")


def test_word_variants_for_prefix():
    variants = word_variants("میخواهم")
    assert "می\u200cخواهم" in variants
    assert "می خواهم" in variants


def test_word_variants_for_suffix():
    variants = word_variants("کتابها")
    assert "کتاب\u200cها" in variants
    assert "کتاب ها" in variants


def test_letter_variants():
    variants = letter_variants("كتاب")
    assert "کتاب" in variants
    assert "كتاب" in variants


def test_digit_variants():
    variants = digit_variants("۱۲۳")
    assert "123" in variants
    assert "۱۲۳" in variants
    assert "١٢٣" in variants


def test_affix_variants_replaces_one_token_at_a_time():
    variants = affix_variants("می خواهم کتاب ها")
    assert "می\u200cخواهم کتاب ها" in variants
    assert "می خواهم کتاب\u200cها" in variants


def test_generate_query_variants_includes_loose_and_strict():
    variants = generate_query_variants("كَتَبَ")
    texts = {variant.text for variant in variants}
    assert "کتب" in texts
    assert "كتب" in texts
    kinds = {variant.kind for variant in variants}
    assert "loose" in kinds
    assert "strict" in kinds


def test_generate_query_variants_for_arabic_yeh_and_kaf():
    texts = set(query_variant_texts("كتاب"))
    assert "کتاب" in texts
    assert "كتاب" in texts


def test_generate_query_variants_for_zwnj_and_digits():
    texts = set(query_variant_texts("می\u200cخواهم ۱۲۳"))
    assert "میخواهم 123" in texts
    assert "می خواهم 123" in texts


def test_generate_query_variants_is_deduplicated_and_ordered():
    variants = generate_query_variants("می\u200cخواهم کتاب")
    texts = [variant.text for variant in variants]
    assert len(texts) == len(set(texts))
    assert variants[0].weight >= variants[-1].weight


def test_generate_query_variants_respects_maximum():
    variants = generate_query_variants("می\u200cخواهم کتاب های خوب ۱۲۳", max_variants=5)
    assert len(variants) <= 5


def test_generate_query_variants_empty_query():
    assert generate_query_variants("") == ()
    assert generate_query_variants("   ") == ()


def test_generate_query_variants_rejects_bad_maximum():
    with pytest.raises(ValueError):
        generate_query_variants("کتاب", max_variants=0)


def test_expand_query_terms_builds_words_stems_and_ngrams():
    terms = expand_query_terms("کتابها")
    assert "کتابها" in terms["words"]
    assert "کتاب" in terms["stems"]
    assert terms["ngrams"]


def test_expand_query_terms_for_arabic_variant():
    terms = expand_query_terms("كتاب")
    assert "کتاب" in terms["words"]
    assert "كتاب" in terms["words"]


def test_query_variant_texts_convenience():
    texts = query_variant_texts("می\u200cخواهم")
    assert "میخواهم" in texts
    assert "می\u200cخواهم" in texts


def test_acceptance_variant_pairs_share_a_search_form():
    """Master-prompt acceptance: spelling variants must meet in one search form."""

    pairs = [
        ("كتاب", "کتاب"),
        ("يَكتَشِفُ", "یکتشف"),
        ("كَتَبَ", "کتب"),
        ("۱۲۳", "123"),
        ("۱۲۳", "١٢٣"),
        ("می\u200cخواهم", "می خواهم"),
        ("می\u200cخواهم", "میخواهم"),
    ]
    for left, right in pairs:
        left_forms = {variant.text for variant in generate_query_variants(left)}
        right_forms = {variant.text for variant in generate_query_variants(right)}
        assert left_forms & right_forms, f"no common search form for {left!r} / {right!r}"
