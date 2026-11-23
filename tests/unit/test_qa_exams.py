"""Exam question-bank lookup and answer-key extraction."""

from __future__ import annotations

import pytest

from apps.documents.models import DocumentChunk
from apps.qa.exams import (
    STATUS_ANSWERED,
    STATUS_NEEDS_REVIEW,
    STATUS_NO_ANSWER_KEY,
    STATUS_NO_MATCH,
    answer_exam_question,
    find_question,
)
from tests.unit.qa_helpers import FakeRetriever, make_hit, make_response

MCQ_TEXT = (
    "1) پایتخت ایران کدام شهر است؟\n"
    "الف) تهران\n"
    "ب) اصفهان\n"
    "ج) شیراز\n"
    "د) مشهد\n"
    "پاسخ: الف"
)
MCQ_METADATA = {
    "options": [
        {"label": "الف", "text": "تهران"},
        {"label": "ب", "text": "اصفهان"},
        {"label": "ج", "text": "شیراز"},
        {"label": "د", "text": "مشهد"},
    ],
    "answer": "پاسخ: الف",
    "question_format": "multiple_choice",
    "has_answer": True,
    "option_count": 4,
    "question_number": "1",
}


def _retriever(hit, **kwargs) -> FakeRetriever:
    return FakeRetriever(make_response([hit], **kwargs))


def test_multiple_choice_lookup_returns_selected_label_and_evidence():
    retriever = _retriever(make_hit(MCQ_TEXT, chunk_type="question", metadata=MCQ_METADATA))
    result = answer_exam_question(
        "پایتخت ایران کدام شهر است؟", retriever=retriever
    )
    assert result.status == STATUS_ANSWERED
    assert result.matched is True
    assert result.format == "multiple_choice"
    assert result.match_kind == "exact"
    assert result.match_score == 1.0
    assert [option.label for option in result.options if option.selected] == ["الف"]
    assert result.answer == "الف"
    assert result.citations
    assert result.citations[0]["filename"] == "sample.pdf"
    assert result.citations[0]["quote"] == MCQ_TEXT


def test_multi_correct_multiple_choice_selects_every_label():
    metadata = dict(MCQ_METADATA, answer="پاسخ: الف، ج")
    retriever = _retriever(make_hit(MCQ_TEXT, chunk_type="question", metadata=metadata))
    result = answer_exam_question("پایتخت ایران کدام شهر است؟", retriever=retriever)
    assert result.status == STATUS_ANSWERED
    assert [option.label for option in result.options if option.selected] == [
        "الف",
        "ج",
    ]
    # Each selected option gets its own verbatim evidence line.
    quotes = {citation["quote"] for citation in result.citations}
    assert "الف) تهران" in quotes
    assert "ج) شیراز" in quotes


def test_true_false_answer_key_gives_a_verdict():
    text = "2) آسمان در روز آبی است. صحیح یا غلط؟\nپاسخ: صحیح"
    metadata = {
        "answer": "پاسخ: صحیح",
        "question_format": "true_false",
        "has_answer": True,
    }
    result = answer_exam_question(
        "آسمان در روز آبی است. صحیح یا غلط؟",
        retriever=_retriever(make_hit(text, chunk_type="question", metadata=metadata)),
    )
    assert result.status == STATUS_ANSWERED
    assert result.format == "true_false"
    assert result.verdict == "true"
    assert result.answer == "true"


def test_fill_in_the_blank_returns_the_exact_stored_term():
    text = "3) پایتخت فرانسه ____ است.\nپاسخ: پاریس"
    metadata = {
        "answer": "پاسخ: پاریس",
        "question_format": "fill_blank",
        "has_answer": True,
    }
    result = answer_exam_question(
        "پایتخت فرانسه ____ است.",
        retriever=_retriever(make_hit(text, chunk_type="question", metadata=metadata)),
    )
    assert result.status == STATUS_ANSWERED
    assert result.format == "fill_blank"
    assert result.answer == "پاریس"


def test_descriptive_answer_uses_the_stored_model_answer():
    text = "4) جنگ جهانی دوم در چه سالی پایان یافت؟\nپاسخ: ۱۹۴۵"
    metadata = {
        "answer": "پاسخ: ۱۹۴۵",
        "question_format": "descriptive",
        "has_answer": True,
    }
    result = answer_exam_question(
        "جنگ جهانی دوم در چه سالی پایان یافت؟",
        retriever=_retriever(make_hit(text, chunk_type="question", metadata=metadata)),
    )
    assert result.status == STATUS_ANSWERED
    assert result.format == "descriptive"
    assert result.answer == "۱۹۴۵"


def test_match_without_an_answer_key_falls_back_for_grounded_qa():
    text = "5) کدام گزینه درست است؟\nالف) یک\nب) دو"
    metadata = {"options": [{"label": "الف", "text": "یک"}, {"label": "ب", "text": "دو"}]}
    result = answer_exam_question(
        "کدام گزینه درست است؟",
        retriever=_retriever(make_hit(text, chunk_type="question", metadata=metadata)),
    )
    assert result.status == STATUS_NO_ANSWER_KEY
    assert result.matched is True
    assert result.answer == ""
    assert result.citations


def test_unrecognized_option_key_is_marked_for_review_not_guessed():
    metadata = dict(MCQ_METADATA, answer="پاسخ: گزینهٔ نخست")
    result = answer_exam_question(
        "پایتخت ایران کدام شهر است؟",
        retriever=_retriever(make_hit(MCQ_TEXT, chunk_type="question", metadata=metadata)),
    )
    assert result.status == STATUS_NEEDS_REVIEW
    assert result.warnings == ["answer_key_labels_not_recognized"]


def test_unrecognized_true_false_key_is_marked_for_review():
    text = "6) این جمله درست است. صحیح یا غلط؟\nپاسخ: شاید"
    metadata = {"answer": "پاسخ: شاید", "question_format": "true_false"}
    result = answer_exam_question(
        "این جمله درست است. صحیح یا غلط؟",
        retriever=_retriever(make_hit(text, chunk_type="question", metadata=metadata)),
    )
    assert result.status == STATUS_NEEDS_REVIEW
    assert result.verdict is None
    assert "true_false_key_not_recognized" in result.warnings


def test_arabic_yeh_kaf_and_harakat_still_match_an_exact_question():
    retriever = _retriever(make_hit(MCQ_TEXT, chunk_type="question", metadata=MCQ_METADATA))
    result = answer_exam_question(
        "پايتخت ايران كدام شهر است؟", retriever=retriever
    )
    assert result.status == STATUS_ANSWERED
    assert result.match_kind == "exact"


def test_question_with_options_is_matched_exactly_when_pasted_with_its_options():
    retriever = _retriever(make_hit(MCQ_TEXT, chunk_type="question", metadata=MCQ_METADATA))
    query = (
        "پایتخت ایران کدام شهر است؟\n"
        "الف) تهران\n"
        "ب) اصفهان\n"
        "ج) شیراز\n"
        "د) مشهد"
    )
    match = find_question(query, retriever=retriever)
    assert match is not None
    assert match.kind == "exact"
    assert match.score == 1.0


def test_unrelated_question_below_threshold_is_not_matched():
    retriever = _retriever(make_hit(MCQ_TEXT, chunk_type="question", metadata=MCQ_METADATA))
    result = answer_exam_question(
        "ساختار کهکشان‌های دور دست چگونه است", retriever=retriever
    )
    assert result.status == STATUS_NO_MATCH


def test_short_query_cannot_produce_a_fuzzy_match():
    retriever = _retriever(make_hit(MCQ_TEXT, chunk_type="question", metadata=MCQ_METADATA))
    assert find_question("چرا", retriever=retriever) is None


def test_exam_lookup_filters_to_question_chunks_without_reranking():
    retriever = _retriever(make_hit(MCQ_TEXT, chunk_type="question", metadata=MCQ_METADATA))
    find_question("پایتخت ایران کدام شهر است؟", retriever=retriever)
    call = retriever.calls[0]
    assert call["filters"].chunk_types == (DocumentChunk.ChunkType.QUESTION,)
    assert call["kwargs"]["use_rerank"] is False
    assert call["kwargs"]["require_ready"] is True


def test_exact_match_wins_over_a_fuzzy_candidate():
    exact = make_hit(MCQ_TEXT, chunk_id=2, chunk_type="question", metadata=MCQ_METADATA)
    fuzzy = make_hit(
        "1) پایتخت ایران کدام شهر بزرگ است؟\nالف) تهران\nب) اصفهان\nپاسخ: الف",
        chunk_id=1,
        chunk_type="question",
        metadata=dict(MCQ_METADATA, answer="پاسخ: الف"),
    )
    response = make_response([fuzzy, exact])
    match = find_question(
        "پایتخت ایران کدام شهر است؟", retriever=FakeRetriever(response)
    )
    assert match is not None
    assert match.kind == "exact"
    assert match.hit.chunk_id == 2


def test_retrieval_failure_never_breaks_the_chat():
    retriever = FakeRetriever(error=RuntimeError("index unavailable"))
    assert find_question("یک پرسش", retriever=retriever) is None
    result = answer_exam_question("یک پرسش", retriever=retriever)
    assert result.status == STATUS_NO_MATCH


@pytest.mark.parametrize("query", ["", "   "])
def test_empty_question_is_a_no_match(query):
    result = answer_exam_question(query, retriever=FakeRetriever(None))
    assert result.status == STATUS_NO_MATCH
