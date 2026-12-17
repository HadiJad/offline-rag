"""Answer parsing and quote-in-evidence verification."""

from __future__ import annotations

from apps.qa.context import build_context
from apps.qa.verification import normalize_quote, parse_answer, verify_answer
from tests.unit.qa_helpers import CharTokenBackend, make_hit, make_response


def _bundle(*texts: str):
    hits = [
        make_hit(text, chunk_id=index + 1, document_id=index + 1)
        for index, text in enumerate(texts)
    ]
    return build_context(
        make_response(hits),
        CharTokenBackend(),
        output_tokens=64,
        safety_tokens=8,
    )


def test_parse_structured_answer_sections_citations_and_quotes():
    parsed = parse_answer(
        "ANSWER:\nParis is the capital [S1].\n"
        "SOURCES: [S1], [S2]\n"
        "QUOTES:\n"
        '[S1] "The capital of France is Paris."\n'
        '[S2] "Paris is in Europe."'
    )
    assert parsed.answer == "Paris is the capital [S1]."
    assert parsed.inline_ids == [1]
    assert parsed.cited_ids == [1, 2]
    assert [(quote.source_index, quote.quote) for quote in parsed.quotes] == [
        (1, "The capital of France is Paris"),
        (2, "Paris is in Europe"),
    ]
    assert parsed.had_sections is True
    assert parsed.not_found is False


def test_parse_accepts_persian_labels_markdown_and_numbered_quotes():
    parsed = parse_answer(
        "**پاسخ:**\nپاریس پایتخت است [S1].\n"
        "**منابع**: [S1]\n"
        "**نقل قول**:\n"
        'S1: «پاریس پایتخت فرانسه است.»'
    )
    assert "پاریس پایتخت است" in parsed.answer
    assert parsed.cited_ids == [1]
    assert parsed.quotes[0].source_index == 1
    assert parsed.quotes[0].quote == "پاریس پایتخت فرانسه است"


def test_parse_without_sections_is_tolerated_but_flagged():
    parsed = parse_answer('The source says "Paris is the capital" [S1].')
    assert parsed.had_sections is False
    assert "missing_section_labels" in parsed.warnings
    assert parsed.inline_ids == [1]
    assert parsed.quotes and parsed.quotes[0].source_index == 1


def test_parse_detects_not_found_and_empty_answers():
    for raw in ("ANSWER:\nNOT_FOUND\nSOURCES:\nQUOTES:", "NOT_FOUND"):
        parsed = parse_answer(raw)
        assert parsed.not_found is True
    empty = parse_answer("ANSWER:\nSOURCES:\nQUOTES:")
    assert empty.not_found is False
    assert "empty_answer" in empty.warnings


def test_verification_accepts_a_fully_supported_answer():
    bundle = _bundle(
        "The capital of France is Paris.",
        "Paris is the largest city in France.",
    )
    report = verify_answer(
        "ANSWER:\nParis is the capital of France [S1].\n"
        "SOURCES: [S1]\n"
        "QUOTES:\n"
        '[S1] "The capital of France is Paris."',
        bundle,
    )
    assert report.ok is True
    assert report.issues == []
    assert report.citation_ids == [1]
    assert report.verified_quotes[0]["quote"] == "The capital of France is Paris"
    assert report.verified_quotes[0]["filename"] == "sample.pdf"


def test_harakat_yeh_kaf_and_digit_variants_verify_against_source():
    bundle = _bundle("كِتَابُ الطَّالِبِ فِي المَكْتَبَةِ عَامَ ۱۹۴۵.")
    report = verify_answer(
        "ANSWER:\nالكتاب في المكتبة [S1].\n"
        "SOURCES: [S1]\n"
        "QUOTES:\n"
        '[S1] "کتاب الطالب فی المكتبة عام 1945"',
        bundle,
    )
    assert report.ok is True
    assert normalize_quote("كِتَابُ") == normalize_quote("کتاب")


def test_quote_not_in_source_is_rejected():
    bundle = _bundle("The capital of France is Paris.")
    report = verify_answer(
        "ANSWER:\nParis is the capital [S1].\n"
        "SOURCES: [S1]\n"
        "QUOTES:\n"
        '[S1] "Paris was founded by Romans."',
        bundle,
    )
    assert report.ok is False
    assert "quote_not_in_source" in report.issue_codes()
    assert "citation_without_quote" in report.issue_codes()


def test_quote_attributed_to_the_wrong_source_is_flagged():
    bundle = _bundle("Apples are red.", "Bananas are yellow.")
    report = verify_answer(
        "ANSWER:\nBananas are yellow [S1].\n"
        "SOURCES: [S1]\n"
        "QUOTES:\n"
        '[S1] "Bananas are yellow."',
        bundle,
    )
    assert report.ok is False
    codes = report.issue_codes()
    assert "quote_source_mismatch" in codes
    assert "citation_without_quote" in codes


def test_unknown_citation_and_quote_source_are_rejected():
    bundle = _bundle("The capital of France is Paris.")
    report = verify_answer(
        "ANSWER:\nParis is the capital [S9].\n"
        "SOURCES: [S9]\n"
        "QUOTES:\n"
        '[S9] "The capital of France is Paris."',
        bundle,
    )
    codes = report.issue_codes()
    assert report.ok is False
    assert "unknown_citation" in codes
    assert "unknown_quote_source" in codes


def test_verified_quote_completes_a_missing_inline_citation():
    bundle = _bundle("Apples are red.")
    report = verify_answer(
        "ANSWER:\nApples are red.\n"
        "SOURCES: [S1]\n"
        "QUOTES:\n"
        '[S1] "Apples are red."',
        bundle,
    )
    assert report.ok is True
    assert report.issue_codes() == []
    assert report.parsed.answer == "Apples are red. [S1]"
    assert report.parsed.inline_ids == [1]
    assert "inline_citation_completed" in report.parsed.warnings


def test_missing_inline_citation_is_not_completed_without_a_verified_quote():
    bundle = _bundle("Apples are red.")
    report = verify_answer(
        "ANSWER:\nApples are red.\n"
        "SOURCES: [S1]\n"
        "QUOTES:\n"
        '[S1] "Bananas are yellow."',
        bundle,
    )
    assert report.ok is False
    assert "answer_missing_inline_citations" in report.issue_codes()
    assert "quote_not_in_source" in report.issue_codes()
    assert report.parsed.answer == "Apples are red."


def test_answer_without_citations_or_quotes_is_rejected():
    bundle = _bundle("The capital of France is Paris.")
    report = verify_answer("ANSWER:\nParis is the capital.", bundle)
    codes = report.issue_codes()
    assert report.ok is False
    assert "no_citations" in codes
    assert "no_quotes" in codes
    assert "answer_missing_inline_citations" in codes


def test_citation_must_be_backed_by_a_quote():
    bundle = _bundle("Apples are red.", "Bananas are yellow.")
    report = verify_answer(
        "ANSWER:\nApples are red [S1].\n"
        "SOURCES: [S1], [S2]\n"
        "QUOTES:\n"
        '[S2] "Bananas are yellow."',
        bundle,
    )
    codes = report.issue_codes()
    assert "citation_without_quote" in codes
    assert not report.ok


def test_short_quotes_are_not_accepted_as_evidence():
    bundle = _bundle("The capital of France is Paris.")
    report = verify_answer(
        "ANSWER:\nParis is the capital [S1].\n"
        "SOURCES: [S1]\n"
        "QUOTES:\n"
        '[S1] "Paris"',
        bundle,
    )
    assert "quote_too_short" in report.issue_codes()


def test_optional_sentence_citation_check_flags_uncited_claims():
    bundle = _bundle(
        "The capital of France is Paris. Paris is in Europe."
    )
    report = verify_answer(
        "ANSWER:\nThe capital of France is Paris [S1]. It also has many museums "
        "and a long history.\n"
        "SOURCES: [S1]\n"
        "QUOTES:\n"
        '[S1] "The capital of France is Paris."',
        bundle,
        require_sentence_citations=True,
    )
    assert "uncited_claim" in report.issue_codes()


def test_not_found_is_a_refusal_not_an_answer():
    bundle = _bundle("The capital of France is Paris.")
    report = verify_answer("ANSWER:\nNOT_FOUND\nSOURCES:\nQUOTES:", bundle)
    assert report.ok is False
    assert report.issue_codes() == ["not_found"]


def test_issue_order_is_deterministic_for_feedback():
    bundle = _bundle("The capital of France is Paris.")
    raw = (
        "ANSWER:\nParis is the capital [S1].\n"
        "SOURCES: [S1]\n"
        "QUOTES:\n"
        '[S1] "unrelated quotation here"'
    )
    first = verify_answer(raw, bundle)
    second = verify_answer(raw, bundle)
    assert first.feedback_lines() == second.feedback_lines()
    assert [issue.code for issue in first.issues] == sorted(
        issue.code for issue in first.issues
    )
