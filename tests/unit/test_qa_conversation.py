"""Conversation memory window, history loading and follow-up rewriting."""

from __future__ import annotations

import pytest
from django.test import override_settings

from apps.llm.base import CancellationToken
from apps.qa.conversation import (
    HistoryTurn,
    conversation_title,
    load_history,
    needs_rewrite,
    render_history,
    rewrite_question,
    sanitize_rewrite,
)
from apps.qa.models import Conversation, QATurn
from tests.unit.qa_helpers import FakeLLM


def _turn(question: str, answer: str, *, standalone: str = "") -> HistoryTurn:
    return HistoryTurn(question=question, answer=answer, standalone_question=standalone)


@pytest.mark.django_db
def test_load_history_uses_only_answered_turns_in_chronological_order():
    conversation = Conversation.objects.create(title="t")
    for sequence in range(1, 6):
        QATurn.objects.create(
            conversation=conversation,
            sequence=sequence,
            question=f"q{sequence}",
            answer=f"a{sequence}",
            status=(
                QATurn.Status.ANSWERED
                if sequence % 2
                else QATurn.Status.REFUSED
            ),
        )
    history = load_history(conversation)
    assert [turn.question for turn in history] == ["q1", "q3", "q5"]
    assert [turn.answer for turn in history] == ["a1", "a3", "a5"]

    with override_settings(QA_MAX_HISTORY_TURNS=2):
        limited = load_history(conversation)
    assert [turn.question for turn in limited] == ["q3", "q5"]

    with override_settings(QA_MAX_HISTORY_TURNS=0):
        assert load_history(conversation) == []
    assert load_history(None) == []


@pytest.mark.django_db
def test_unsaved_conversation_has_no_history():
    assert load_history(Conversation()) == []


def test_render_history_is_bounded_and_chronological():
    turns = [
        _turn("first", "one " * 60),
        _turn("second", "two " * 60),
        _turn("third", "three " * 60),
    ]
    rendered = render_history(turns, max_chars=900)
    assert "third" in rendered
    assert "first" not in rendered
    assert rendered.index("second") < rendered.index("third") < len(rendered)
    assert render_history([], max_chars=300) == ""


def test_needs_rewrite_detects_follow_ups_but_not_standalone_questions():
    history = [_turn("Where was the treaty signed?", "In Verdun.")]
    assert needs_rewrite("why?", history) is True
    assert needs_rewrite("و دربارهٔ چه سالی بود؟", history) is True
    assert needs_rewrite("۳ سال بعد؟", history) is True
    assert needs_rewrite("Explain the causes of the French Revolution in detail", history) is False
    assert needs_rewrite("why?", []) is False
    assert needs_rewrite("", history) is False


def test_sanitize_rewrite_strips_labels_quotes_and_rejects_unsafe_echoes():
    original = "and the year?"
    assert (
        sanitize_rewrite('Standalone query: "In which year was the treaty signed?"', original)
        == "In which year was the treaty signed?"
    )
    assert sanitize_rewrite("پرسش: «معاهده در چه سالی امضا شد؟»", original) == (
        "معاهده در چه سالی امضا شد؟"
    )
    assert sanitize_rewrite("conversation: User: hi", original) is None
    assert sanitize_rewrite("NOT_FOUND", original) is None
    assert sanitize_rewrite("ANSWER: something", original) is None
    assert sanitize_rewrite(original, original) is None
    assert sanitize_rewrite("   ", original) is None
    with override_settings(QA_REWRITE_MAX_CHARS=10):
        assert sanitize_rewrite("this rewrite is too long", original) is None


def test_rewrite_question_returns_a_standalone_query_from_the_model():
    backend = FakeLLM(['Standalone query: "Who signed the Treaty of Verdun?"'])
    result = rewrite_question(
        "who signed it?",
        [_turn("When was the Treaty of Verdun signed?", "In 843.")],
        backend,
    )
    assert result.rewritten is True
    assert result.question == "Who signed the Treaty of Verdun?"
    assert result.warnings == []
    assert backend.calls[0]["options"].temperature == 0.0


def test_rewrite_question_falls_back_without_a_backend_or_history():
    result = rewrite_question("why?", [], None)
    assert (result.question, result.rewritten) == ("why?", False)
    backend = FakeLLM(["unused"])
    result = rewrite_question(
        "Describe the complete history of the Treaty of Verdun from 843 to 900",
        [_turn("q", "a")],
        backend,
    )
    assert result.question == (
        "Describe the complete history of the Treaty of Verdun from 843 to 900"
    )
    assert result.rewritten is False
    assert backend.calls == []


def test_rewrite_failure_is_reported_but_never_breaks_the_chat():
    backend = FakeLLM(error=RuntimeError("model crashed"))
    result = rewrite_question("why?", [_turn("q", "a")], backend)
    assert result.question == "why?"
    assert result.rewritten is False
    assert result.warnings and result.warnings[0].startswith("rewrite_failed")


def test_rejected_rewrite_keeps_the_original_question():
    backend = FakeLLM(["conversation: leaked prompt"])
    result = rewrite_question("why?", [_turn("q", "a")], backend)
    assert result.question == "why?"
    assert result.rewritten is False
    assert result.warnings == ["rewrite_rejected"]


def test_pre_cancelled_rewrite_does_not_call_the_model():
    token = CancellationToken()
    token.cancel()
    backend = FakeLLM(["should not be used"])
    result = rewrite_question("why?", [_turn("q", "a")], backend, cancellation=token)
    assert result.rewritten is False
    assert result.warnings == ["rewrite_cancelled"]
    assert backend.calls == []


def test_conversation_title_is_single_line_and_truncated():
    assert conversation_title("  hello\n world  ") == "hello world"
    title = conversation_title("x" * 500, limit=20)
    assert len(title) <= 22
    assert title.endswith("…")
    assert conversation_title("") == "New conversation"
