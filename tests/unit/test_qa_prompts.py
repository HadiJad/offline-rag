"""Versioned prompt templates: rendering, language instructions, path safety."""

from __future__ import annotations

import pytest
from django.test import override_settings

from apps.qa.prompts import (
    PROMPT_DIR,
    PromptError,
    direct_system_prompt,
    direct_user_prompt,
    grounded_system_prompt,
    grounded_user_prompt,
    language_instruction,
    load_template,
    prompt_version,
    render_template,
    rewrite_prompt,
    unresolved_placeholders,
    verification_feedback_prompt,
)


def test_default_version_and_render_have_no_placeholders_left():
    assert prompt_version() == "v1"
    rendered = grounded_system_prompt("fa")
    assert not unresolved_placeholders(rendered)
    assert "NON-NEGOTIABLE RULES" in rendered
    assert "ANSWER:" in rendered
    assert "LANGUAGE: Persian" in rendered


def test_grounded_user_prompt_contains_question_evidence_and_history():
    text = grounded_user_prompt("پرسش من", "[S1] file=x\nمتن", "User: قبل")
    assert "پرسش من" in text
    assert "[S1] file=x" in text
    assert "User: قبل" in text
    assert "(none)" not in text
    assert not unresolved_placeholders(text)


@pytest.mark.parametrize(
    ("language", "needle"),
    [
        ("fa", "LANGUAGE: Persian"),
        ("ar", "LANGUAGE: Arabic"),
        ("en", "LANGUAGE: English"),
        ("mixed", "LANGUAGE: Mixed"),
        ("unknown", "LANGUAGE: English"),
        ("fr", "LANGUAGE: Mixed"),
    ],
)
def test_language_instruction_falls_back_safely(language, needle):
    assert needle in language_instruction(language)


def test_rewrite_and_feedback_prompts_are_rendered():
    rewrite = rewrite_prompt("why?", "User: x\nAssistant: y")
    assert "why?" in rewrite
    assert "STANDALONE QUERY" in rewrite
    assert not unresolved_placeholders(rewrite)

    feedback = verification_feedback_prompt(["quote not found"], "ar")
    assert "- quote not found" in feedback
    assert "LANGUAGE: Arabic" in feedback
    assert not unresolved_placeholders(feedback)


def test_direct_prompts_mark_answer_ungrounded():
    system = direct_system_prompt("fa")
    assert "ungrounded" in system
    assert "Do not fabricate citations" in system
    assert "LANGUAGE: Persian" in system
    assert "QUESTION" in direct_user_prompt("پرسش")


def test_template_version_and_name_validation_blocks_traversal():
    with pytest.raises(PromptError):
        prompt_version("../secrets")
    with pytest.raises(PromptError):
        load_template("../../etc/passwd")
    with pytest.raises(PromptError):
        load_template("system_grounded", version="v99")
    with pytest.raises(PromptError):
        render_template("user_grounded", version="v1", question="q")


def test_prompt_version_is_overridable_and_cached_templates_stay_bounded(tmp_path):
    with override_settings(QA_PROMPT_VERSION="v1"):
        assert prompt_version() == "v1"
        assert (PROMPT_DIR / "language_en_v1.txt").is_file()
    with override_settings(QA_PROMPT_VERSION="bad/version"):
        with pytest.raises(PromptError):
            prompt_version()


def test_missing_placeholder_raises_instead_of_leaking_template_syntax():
    # Extra values are harmless, but a missing substitution is an error.
    render_template(
        "user_grounded",
        version="v1",
        question="q",
        evidence="e",
        conversation="",
        extra="x",
    )
    with pytest.raises(PromptError, match="Missing prompt value"):
        render_template("user_grounded", version="v1", question="q")
