"""End-to-end grounded QA pipeline with scripted model and retrieval."""

from __future__ import annotations

import pytest
from django.test import override_settings

from apps.llm.base import (
    CancellationToken,
    LLMContextOverflowError,
    LLMError,
    LLMUnavailableError,
)
from apps.qa.models import Conversation, QATurn
from apps.qa.pipeline import (
    MODE_DIRECT,
    MODE_EXAM,
    STATUS_ANSWERED,
    STATUS_CANCELLED,
    STATUS_CONFIRMATION_REQUIRED,
    STATUS_ERROR,
    STATUS_REFUSED,
    QAPipeline,
    confidence_label,
    refusal_message,
)
from tests.unit.qa_helpers import (
    FakeLLM,
    FakeRetriever,
    grounded_answer,
    make_hit,
    make_response,
)

FRENCH_TEXT = "The capital of France is Paris."
FRENCH_QUESTION = "What is the capital of France?"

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
}


def _pipeline(
    responses: list[str],
    *,
    hits=None,
    exam_hits=None,
    context_size: int = 4096,
    error: Exception | None = None,
    backend: bool = True,
    on_delta=None,
    chunks: int = 2,
):
    retriever = FakeRetriever(
        make_response(list(hits)) if hits is not None else None
    )
    exam_retriever = FakeRetriever(
        make_response(list(exam_hits)) if exam_hits is not None else None
    )
    model = (
        FakeLLM(
            responses,
            context_size=context_size,
            error=error,
            on_delta=on_delta,
            chunks=chunks,
        )
        if backend
        else None
    )
    pipeline = QAPipeline(
        backend=model,
        retriever=retriever,
        exam_retriever=exam_retriever,
    )
    return pipeline, model, retriever


def _grounded(responses=None):
    text = FRENCH_TEXT
    hit = make_hit(text)
    return _pipeline(
        responses if responses is not None else [grounded_answer()],
        hits=[hit],
    )


def test_grounded_answer_is_cited_verified_and_confident():
    pipeline, model, retriever = _grounded()
    result = pipeline.answer(
        FRENCH_QUESTION, persist=False, document_ids=(1,)
    )
    assert result.status == STATUS_ANSWERED
    assert result.mode == "grounded"
    assert result.grounded is True
    assert result.verified is True
    assert result.answer == "Paris is the capital of France [S1]."
    assert result.confidence == pytest.approx(0.82)
    assert result.confidence_label == "high"
    assert result.citations and result.citations[0]["source_index"] == 1
    assert result.citations[0]["filename"] == "sample.pdf"
    assert result.citations[0]["verified"] is True
    assert result.verification["ok"] is True
    assert result.retrieval["hit_count"] == 1
    assert result.retrieval["context"]["source_count"] == 1
    assert result.model_name == "fake-llm"
    assert len(model.calls) == 1
    assert retriever.calls[-1]["query"] == FRENCH_QUESTION


def test_insufficient_retrieval_refuses_without_calling_the_model():
    hit = make_hit(FRENCH_TEXT)
    response = make_response(
        [hit], sufficient=False, confidence=0.1, reason="low_confidence"
    )
    retriever = FakeRetriever(response)
    model = FakeLLM([grounded_answer()])
    pipeline = QAPipeline(
        backend=model, retriever=retriever, exam_retriever=FakeRetriever(None)
    )
    result = pipeline.answer(FRENCH_QUESTION, persist=False)
    assert result.status == STATUS_REFUSED
    assert result.refusal_reason == "insufficient_evidence"
    assert result.answer == refusal_message("en", "insufficient_evidence")
    assert result.grounded is False
    assert model.calls == []


@pytest.mark.parametrize(
    ("question", "language", "needle"),
    [
        ("What is the capital of France?", "en", "do not contain enough evidence"),
        ("پایتخت فرانسه کجاست؟", "fa", "شواهد کافی"),
        ("ما هي عاصمة فرنسا؟", "ar", "أدلة كافية"),
    ],
)
def test_refusal_is_localized_to_the_question_language(question, language, needle):
    model = FakeLLM([grounded_answer()])
    pipeline = QAPipeline(
        backend=model,
        retriever=FakeRetriever(make_response([], sufficient=False)),
        exam_retriever=FakeRetriever(None),
    )
    result = pipeline.answer(question, persist=False)
    assert result.language == language
    assert result.status == STATUS_REFUSED
    assert needle in result.answer
    assert model.calls == []


@pytest.mark.parametrize(
    ("question", "source", "answer", "quote", "language"),
    [
        (
            "پایتخت فرانسه کجاست؟",
            "پاریس پایتخت فرانسه است.",
            "پاریس پایتخت فرانسه است [S1].",
            "پاریس پایتخت فرانسه است.",
            "fa",
        ),
        (
            "ما هي عاصمة العراق؟",
            "بغداد عاصمة العراق.",
            "بغداد عاصمة العراق [S1].",
            "بغداد عاصمة العراق.",
            "ar",
        ),
    ],
)
def test_persian_and_arabic_grounded_answers_use_the_question_language(
    question, source, answer, quote, language
):
    response = (
        f"ANSWER:\n{answer}\nSOURCES: [S1]\nQUOTES:\n[S1] \"{quote}\""
    )
    pipeline, model, _ = _pipeline(
        [response], hits=[make_hit(source, language=language)]
    )
    result = pipeline.answer(question, persist=False)
    assert result.status == STATUS_ANSWERED
    assert result.language == language
    assert result.verified is True
    system_prompt = model.calls[0]["messages"][0].content
    assert f"LANGUAGE: {'Persian' if language == 'fa' else 'Arabic'}" in system_prompt


def test_failed_verification_regenerates_once_with_precise_feedback():
    bad = grounded_answer(
        answer="Paris is the capital [S1].",
        quote="Paris was founded by Romans.",
    )
    good = grounded_answer()
    pipeline, model, _ = _grounded([bad, good])
    result = pipeline.answer(FRENCH_QUESTION, persist=False)
    assert result.status == STATUS_ANSWERED
    assert result.verified is True
    assert len(model.calls) == 2
    feedback = model.calls[1]["messages"][-1].content
    assert "failed citation verification" in feedback
    assert "does not occur verbatim" in feedback


def test_unverifiable_answer_is_withheld_when_retries_are_exhausted():
    bad = grounded_answer(quote="Paris was founded by Romans.")
    pipeline, model, _ = _grounded([bad])
    with override_settings(QA_MAX_VERIFICATION_RETRIES=0):
        result = pipeline.answer(FRENCH_QUESTION, persist=False)
    assert result.status == STATUS_REFUSED
    assert result.refusal_reason == "verification_failed"
    assert result.verified is False
    assert "Paris was founded" not in result.answer
    assert "quote_not_in_source" in {
        issue["code"] for issue in result.verification["issues"]
    }
    assert len(model.calls) == 1


def test_non_strict_mode_returns_the_answer_but_marks_it_unverified():
    bad = grounded_answer(quote="Paris was founded by Romans.")
    pipeline, _, _ = _grounded([bad])
    with override_settings(
        QA_STRICT_VERIFICATION=False, QA_MAX_VERIFICATION_RETRIES=0
    ):
        result = pipeline.answer(FRENCH_QUESTION, persist=False)
    assert result.status == STATUS_ANSWERED
    assert result.verified is False
    assert result.grounded is True
    assert "verification_quote_not_in_source" in result.warnings


def test_model_reported_not_found_becomes_a_refusal():
    pipeline, model, _ = _grounded(["ANSWER:\nNOT_FOUND\nSOURCES:\nQUOTES:"])
    result = pipeline.answer(FRENCH_QUESTION, persist=False)
    assert result.status == STATUS_REFUSED
    assert result.refusal_reason == "not_found"
    assert "not found" in result.answer
    assert len(model.calls) == 1


def test_direct_mode_requires_explicit_confirmation_and_never_retrieves():
    pipeline, model, retriever = _pipeline(["Direct answer."], hits=[make_hit(FRENCH_TEXT)])
    result = pipeline.answer(
        FRENCH_QUESTION, persist=False, document_ids=(), direct_confirmed=False
    )
    assert result.status == STATUS_CONFIRMATION_REQUIRED
    assert result.requires_confirmation is True
    assert result.mode == MODE_DIRECT
    assert "No documents are selected" in result.answer
    assert result.confirmation["messages"]["fa"]
    assert result.confirmation["messages"]["en"] == result.answer
    assert result.confirmation["confirm_label"]["fa"] == "بله، مستقیم از مدل بپرس"
    assert result.confirmation["cancel_label"]["en"] == "No, let me select documents"
    assert result.as_dict()["confirmation"] == result.confirmation
    assert model.calls == []
    assert retriever.calls == []


def test_confirmed_direct_mode_answers_unlabelled_by_evidence():
    pipeline, model, retriever = _pipeline(["Direct answer."], hits=[make_hit(FRENCH_TEXT)])
    result = pipeline.answer(
        FRENCH_QUESTION, persist=False, document_ids=(), direct_confirmed=True
    )
    assert result.status == STATUS_ANSWERED
    assert result.mode == MODE_DIRECT
    assert result.grounded is False
    assert result.verified is False
    assert result.citations == []
    assert result.answer == "Direct answer."
    assert len(model.calls) == 1
    assert retriever.calls == []
    assert "ungrounded" in model.calls[0]["messages"][0].content


def test_direct_mode_with_a_non_empty_scope_is_rejected():
    pipeline, model, _ = _pipeline(["unused"], hits=[make_hit(FRENCH_TEXT)])
    result = pipeline.answer(
        FRENCH_QUESTION,
        persist=False,
        document_ids=(1,),
        direct_mode=True,
        direct_confirmed=True,
    )
    assert result.status == STATUS_REFUSED
    assert result.refusal_reason == "invalid_direct_scope"
    assert model.calls == []


def test_direct_mode_can_be_disabled_by_configuration():
    pipeline, model, _ = _pipeline(["unused"])
    with override_settings(QA_DIRECT_MODE_ENABLED=False):
        result = pipeline.answer(
            FRENCH_QUESTION, persist=False, document_ids=(), direct_confirmed=True
        )
    assert result.status == STATUS_REFUSED
    assert result.refusal_reason == "direct_disabled"
    assert model.calls == []


def test_model_only_mode_answers_directly_without_documents_or_confirmation():
    pipeline, model, retriever = _pipeline(
        ["Model answer."],
        hits=[make_hit(FRENCH_TEXT)],
        exam_hits=[make_hit(MCQ_TEXT, chunk_type="question", metadata=MCQ_METADATA)],
    )
    with override_settings(QA_MODEL_ONLY_MODE=True, QA_DIRECT_MODE_ENABLED=False):
        result = pipeline.answer(
            FRENCH_QUESTION,
            persist=False,
            document_ids=(1,),
            direct_confirmed=False,
        )
    assert result.status == STATUS_ANSWERED
    assert result.mode == MODE_DIRECT
    assert result.model_only is True
    assert result.as_dict()["model_only"] is True
    assert result.grounded is False
    assert result.verified is False
    assert result.citations == []
    assert result.sources == []
    assert result.requires_confirmation is False
    assert result.answer == "Model answer."
    assert result.exam == {}
    assert retriever.calls == []
    assert len(model.calls) == 1
    assert "documents" in model.calls[0]["messages"][0].content.lower()


def test_streaming_model_only_mode_streams_raw_answer_with_flag():
    pipeline, _, retriever = _pipeline(
        ["Direct model answer."], hits=[make_hit(FRENCH_TEXT)]
    )
    with override_settings(QA_MODEL_ONLY_MODE=True):
        events = list(
            pipeline.stream_answer(FRENCH_QUESTION, persist=False, document_ids=(1,))
        )
    draft = "".join(event["text"] for event in events if event["type"] == "delta")
    assert draft.strip() == "Direct model answer."
    final = events[-1]["result"]
    assert final["status"] == STATUS_ANSWERED
    assert final["mode"] == MODE_DIRECT
    assert final["model_only"] is True
    assert retriever.calls == []


@pytest.mark.django_db
def test_model_only_mode_is_recorded_in_turn_metadata():
    conversation = Conversation.objects.create(title="", session_key="")
    pipeline, _, _ = _pipeline(["Stored model answer."])
    with override_settings(QA_MODEL_ONLY_MODE=True):
        result = pipeline.answer(
            FRENCH_QUESTION,
            conversation=conversation,
            persist=True,
        )
    assert result.status == STATUS_ANSWERED
    turn = QATurn.objects.get(pk=result.turn_id)
    assert turn.mode == MODE_DIRECT
    assert turn.metadata["model_only"] is True
    assert turn.sources == []
    assert turn.citations == []


def test_exam_question_is_answered_from_the_stored_key_without_generation():
    pipeline, model, retriever = _pipeline(
        [],
        hits=[],
        exam_hits=[make_hit(MCQ_TEXT, chunk_type="question", metadata=MCQ_METADATA)],
    )
    result = pipeline.answer("پایتخت ایران کدام شهر است؟", persist=False)
    assert result.status == STATUS_ANSWERED
    assert result.mode == MODE_EXAM
    assert result.answer == "الف"
    assert result.verified is True
    assert result.grounded is True
    assert result.exam["format"] == "multiple_choice"
    assert [option["label"] for option in result.exam["options"] if option["selected"]] == [
        "الف"
    ]
    assert model.calls == []
    assert retriever.calls == []


def test_question_without_an_answer_key_falls_back_to_grounded_qa():
    question_hit = make_hit(
        "1) پایتخت ایران کدام شهر است؟\nالف) تهران\nب) اصفهان",
        chunk_type="question",
        metadata={"options": [{"label": "الف", "text": "تهران"}]},
    )
    pipeline, model, _ = _pipeline(
        [grounded_answer()],
        hits=[make_hit(FRENCH_TEXT)],
        exam_hits=[question_hit],
    )
    result = pipeline.answer("پایتخت ایران کدام شهر است؟", persist=False)
    assert result.status == STATUS_ANSWERED
    assert result.mode == "grounded"
    assert "exam_question_without_answer_key" in result.warnings
    assert len(model.calls) == 1


@pytest.mark.django_db
def test_follow_up_is_rewritten_into_a_standalone_retrieval_query():
    pipeline, model, retriever = _grounded(
        [
            "Who signed the Treaty of Verdun?",
            grounded_answer(),
        ]
    )
    # The model returns the rewrite, then the grounded answer.
    conversation = Conversation.objects.create(title=" Treaty ", language="en")
    QATurn.objects.create(
        conversation=conversation,
        sequence=1,
        question="When was the Treaty of Verdun signed?",
        answer="In 843.",
        status=QATurn.Status.ANSWERED,
    )
    result = pipeline.answer("and who signed it?", conversation=conversation)
    assert result.rewritten is True
    assert result.standalone_question == "Who signed the Treaty of Verdun?"
    assert retriever.calls[-1]["query"] == "Who signed the Treaty of Verdun?"
    assert result.status == STATUS_ANSWERED
    assert len(model.calls) == 2


@pytest.mark.django_db
def test_results_are_persisted_with_sequences_and_conversation_metadata():
    conversation = Conversation.objects.create()
    pipeline, model, _ = _grounded(
        [grounded_answer(), grounded_answer()]
    )
    first = pipeline.answer(
        FRENCH_QUESTION, conversation=conversation, use_history=False
    )
    second = pipeline.answer(
        FRENCH_QUESTION, conversation=conversation, use_history=False
    )
    assert first.turn_id is not None and second.turn_id is not None
    assert QATurn.objects.filter(conversation=conversation).count() == 2
    turns = list(conversation.turns.order_by("sequence"))
    assert [turn.sequence for turn in turns] == [1, 2]
    conversation.refresh_from_db()
    assert conversation.title == FRENCH_QUESTION
    assert conversation.language == "en"
    assert turns[0].grounded is True
    assert turns[0].verified is True
    assert turns[0].citations[0]["source_index"] == 1
    assert turns[0].metadata["prompt_version"] == "v1"
    assert turns[0].metadata["retrieval"]["confidence"] == pytest.approx(0.82)


@pytest.mark.django_db
def test_refusals_are_persisted_without_answers():
    conversation = Conversation.objects.create()
    model = FakeLLM(["unused"])
    pipeline = QAPipeline(
        backend=model,
        retriever=FakeRetriever(make_response([], sufficient=False)),
        exam_retriever=FakeRetriever(None),
    )
    result = pipeline.answer(FRENCH_QUESTION, conversation=conversation)
    turn = conversation.turns.get(pk=result.turn_id)
    assert turn.status == QATurn.Status.REFUSED
    assert turn.grounded is False
    assert turn.answer


def test_streaming_emits_sources_deltas_and_a_final_result():
    pipeline, _, _ = _grounded()
    events = list(
        pipeline.stream_answer(FRENCH_QUESTION, persist=False, document_ids=(1,))
    )
    kinds = [event["type"] for event in events]
    assert kinds[0] == "sources"
    assert kinds[1] == "status"
    assert "delta" in kinds
    assert kinds[-1] == "result"
    assert events[0]["sources"][0]["source_index"] == 1
    final = events[-1]["result"]
    assert final["status"] == STATUS_ANSWERED
    assert final["verified"] is True
    assert "Paris is the capital" in "".join(
        event["text"] for event in events if event["type"] == "delta"
    )


def test_streaming_emits_only_the_answer_body():
    raw = (
        "The pwd command prints the working directory.\n"
        "ANSWER:\nParis is the capital of France [S1].\n"
        "SOURCES: [S1]\n"
        "QUOTES:\n"
        '[S1] "The capital of France is Paris."'
    )
    pipeline, _, _ = _pipeline([raw], hits=[make_hit(FRENCH_TEXT)], chunks=5)
    events = list(
        pipeline.stream_answer(FRENCH_QUESTION, persist=False, document_ids=(1,))
    )
    draft = "".join(event["text"] for event in events if event["type"] == "delta")
    assert draft.strip() == "Paris is the capital of France [S1]."
    assert "SOURCES" not in draft
    assert "pwd" not in draft
    final = events[-1]["result"]
    assert final["status"] == STATUS_ANSWERED
    assert final["answer"] == "Paris is the capital of France [S1]."


def test_streaming_passes_unstructured_answers_through():
    raw = 'The source says "The capital of France is Paris" [S1].'
    pipeline, _, _ = _pipeline([raw], hits=[make_hit(FRENCH_TEXT)], chunks=4)
    events = list(
        pipeline.stream_answer(FRENCH_QUESTION, persist=False, document_ids=(1,))
    )
    draft = "".join(event["text"] for event in events if event["type"] == "delta")
    final = events[-1]["result"]
    assert final["status"] == STATUS_ANSWERED
    assert draft.strip() == raw


def test_streaming_stops_degenerate_repetition_loop():
    preamble = "در چند شهر در ایران گلخانه وجود دارد؟ " + "گلستان، " * 80
    pipeline, _, _ = _pipeline([preamble], hits=[make_hit(FRENCH_TEXT)], chunks=2)
    events = list(
        pipeline.stream_answer(FRENCH_QUESTION, persist=False, document_ids=(1,))
    )
    draft = "".join(event["text"] for event in events if event["type"] == "delta")
    assert draft.count("گلستان،") < 12
    final = events[-1]["result"]
    assert final["status"] != STATUS_ANSWERED
    assert "repetition_truncated" in final["warnings"]


def test_repetition_guard_truncates_loop_after_valid_answer():
    loop = "Paris is the capital of France [S1]. " * 12
    raw = grounded_answer() + "\n" + loop
    pipeline, _, _ = _pipeline([raw], hits=[make_hit(FRENCH_TEXT)], chunks=3)
    result = pipeline.answer(FRENCH_QUESTION, persist=False, document_ids=(1,))
    assert result.status == STATUS_ANSWERED
    assert result.answer == "Paris is the capital of France [S1]."
    assert "repetition_truncated" in result.warnings


def test_streaming_direct_mode_forwards_raw_deltas():
    pipeline, _, _ = _pipeline(["Direct answer."], hits=[make_hit(FRENCH_TEXT)])
    events = list(
        pipeline.stream_answer(
            FRENCH_QUESTION,
            persist=False,
            document_ids=(),
            direct_confirmed=True,
        )
    )
    draft = "".join(event["text"] for event in events if event["type"] == "delta")
    assert draft.strip() == "Direct answer."
    final = events[-1]["result"]
    assert final["mode"] == MODE_DIRECT
    assert final["answer"] == "Direct answer."


def test_pre_cancelled_request_returns_cancelled_without_generation():
    token = CancellationToken()
    token.cancel()
    pipeline, model, _ = _grounded()
    result = pipeline.answer(
        FRENCH_QUESTION, persist=False, cancellation=token
    )
    assert result.status == STATUS_CANCELLED
    assert result.refusal_reason == "cancelled"
    assert model.calls == []


def test_streaming_cancellation_discards_the_partial_draft():
    token = CancellationToken()
    seen = {"count": 0}

    def cancel_on_second_delta(_piece: str) -> None:
        seen["count"] += 1
        if seen["count"] == 2:
            token.cancel()

    pipeline, _, _ = _pipeline(
        [grounded_answer()], hits=[make_hit(FRENCH_TEXT)], on_delta=cancel_on_second_delta
    )
    events = list(
        pipeline.stream_answer(
            FRENCH_QUESTION, persist=False, cancellation=token
        )
    )
    kinds = [event["type"] for event in events]
    assert "delta" in kinds
    assert "reset" in kinds
    final = events[-1]["result"]
    assert final["status"] == STATUS_CANCELLED
    assert "Paris is the capital" not in final["answer"]


def test_callback_cancellation_also_stops_non_streaming_generation():
    token = CancellationToken()

    def cancel_first(_piece: str) -> None:
        token.cancel()

    pipeline, model, _ = _pipeline(
        [grounded_answer()], hits=[make_hit(FRENCH_TEXT)], on_delta=cancel_first
    )
    result = pipeline.answer(
        FRENCH_QUESTION, persist=False, cancellation=token
    )
    assert result.status == STATUS_CANCELLED
    assert len(model.calls) == 1


def test_context_budget_overflow_is_an_explicit_error():
    pipeline, model, _ = _pipeline(
        [grounded_answer()], hits=[make_hit(FRENCH_TEXT)], context_size=50
    )
    result = pipeline.answer(FRENCH_QUESTION, persist=False)
    assert result.status == STATUS_ERROR
    assert result.refusal_reason == "context_overflow"
    assert model.calls == []


def test_backend_context_overflow_is_reported_not_truncated():
    pipeline, _, _ = _pipeline(
        [],
        hits=[make_hit(FRENCH_TEXT)],
        error=LLMContextOverflowError(1000, 100),
    )
    result = pipeline.answer(FRENCH_QUESTION, persist=False)
    assert result.status == STATUS_ERROR
    assert result.refusal_reason == "context_overflow"
    assert result.answer == refusal_message("en", "context_overflow")


def test_backend_failure_and_retrieval_failure_are_distinct_errors():
    pipeline, _, _ = _pipeline(
        [], hits=[make_hit(FRENCH_TEXT)], error=LLMError("runtime failed")
    )
    result = pipeline.answer(FRENCH_QUESTION, persist=False)
    assert result.status == STATUS_ERROR
    assert result.refusal_reason == "generation_failed"

    retriever = FakeRetriever(error=RuntimeError("index offline"))
    pipeline = QAPipeline(
        backend=FakeLLM([grounded_answer()]),
        retriever=retriever,
        exam_retriever=FakeRetriever(None),
    )
    result = pipeline.answer(FRENCH_QUESTION, persist=False)
    assert result.status == STATUS_ERROR
    assert result.refusal_reason == "retrieval_failed"


def test_missing_local_model_is_reported_explicitly(monkeypatch):
    def unavailable():
        raise LLMUnavailableError("llama-cpp-python is not installed")

    monkeypatch.setattr("apps.qa.pipeline.get_llm_backend", unavailable)
    pipeline = QAPipeline(
        backend=None,
        retriever=FakeRetriever(make_response([make_hit(FRENCH_TEXT)])),
        exam_retriever=FakeRetriever(None),
    )
    result = pipeline.answer(FRENCH_QUESTION, persist=False)
    assert result.status == STATUS_ERROR
    assert result.refusal_reason == "llm_unavailable"
    assert result.answer == refusal_message("en", "llm_unavailable")


def test_empty_question_is_rejected_before_any_work():
    pipeline, model, retriever = _pipeline(["unused"], hits=[make_hit(FRENCH_TEXT)])
    result = pipeline.answer("   ", persist=False)
    assert result.status == STATUS_REFUSED
    assert result.refusal_reason == "invalid_question"
    assert model.calls == []
    assert retriever.calls == []


def test_document_ids_int_is_normalised_to_a_tuple_scope():
    pipeline, _, retriever = _grounded()
    pipeline.answer(FRENCH_QUESTION, persist=False, document_ids=3)
    assert retriever.calls[-1]["filters"].document_ids == (3,)


def test_document_ids_multi_selection_is_preserved():
    pipeline, _, retriever = _grounded()
    pipeline.answer(FRENCH_QUESTION, persist=False, document_ids=(3, 9))
    assert retriever.calls[-1]["filters"].document_ids == (3, 9)


def test_confidence_label_and_refusal_helper_are_stable():
    assert confidence_label(0.8) == "high"
    assert confidence_label(0.5) == "medium"
    assert confidence_label(0.1) == "low"
    assert "not found" in refusal_message("en", "not_found")
    assert "یافت نشد" in refusal_message("fa", "not_found")
    assert "لم يتم العثور" in refusal_message("ar", "not_found")
    # Unknown languages and reasons degrade to English/insufficient evidence.
    assert "enough evidence" in refusal_message("fr", "unknown_reason")


def test_ui_language_controls_refusal_and_confirmation_messages():
    pipeline, model, retriever = _pipeline(["unused"], hits=[make_hit(FRENCH_TEXT)])
    result = pipeline.answer(
        FRENCH_QUESTION,
        persist=False,
        document_ids=(),
        direct_confirmed=False,
        ui_language="ar",
    )
    assert result.status == STATUS_CONFIRMATION_REQUIRED
    assert "لم يتم اختيار أي مستند" in result.answer
    # The confirmation payload keeps all three UI languages for the client.
    assert result.confirmation["messages"]["ar"] == result.answer
    assert result.confirmation["messages"]["fa"]
    assert result.confirmation["messages"]["en"]
    assert result.confirmation["confirm_label"]["ar"] == "نعم، اسأل النموذج مباشرة"
    assert model.calls == []
    assert retriever.calls == []


def test_ui_language_none_keeps_question_language_for_refusals():
    pipeline, _model, _retriever = _pipeline(["unused"])
    result = pipeline.answer(
        FRENCH_QUESTION,
        persist=False,
        document_ids=(),
        direct_confirmed=False,
    )
    assert result.status == STATUS_CONFIRMATION_REQUIRED
    assert "No documents are selected" in result.answer
