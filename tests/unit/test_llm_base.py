"""Contract tests for the backend-neutral LLM API (M8)."""

from __future__ import annotations

import pytest

from apps.llm.base import (
    CancellationToken,
    ChatMessage,
    GenerationOptions,
    LLMBackend,
    estimate_message_tokens,
    estimate_tokens,
    format_chatml,
    format_plain,
    normalize_messages,
)


class _EchoBackend(LLMBackend):
    @property
    def model_name(self) -> str:
        return "echo"

    @property
    def context_size(self) -> int:
        return 512

    def generate(self, messages, *, options=None, cancellation=None):
        for message in normalize_messages(messages):
            if cancellation is not None and cancellation.is_cancelled:
                return
            yield message.content


def test_chat_messages_normalize_roles_and_reject_invalid_input():
    messages = normalize_messages(
        [
            ChatMessage("SYSTEM", "rule"),
            {"role": "User", "content": "سلام"},
        ]
    )
    assert [message.role for message in messages] == ["system", "user"]
    assert messages[1].as_dict() == {"role": "user", "content": "سلام"}

    with pytest.raises(ValueError, match="role"):
        ChatMessage("tool", "x")
    with pytest.raises(ValueError, match="required"):
        normalize_messages([])
    with pytest.raises(ValueError, match="role and content"):
        normalize_messages([{"role": "user"}])
    with pytest.raises(ValueError, match="Unsupported"):
        normalize_messages([42])


def test_generation_options_are_validated_and_serialized():
    options = GenerationOptions(
        max_tokens=64,
        temperature=0.0,
        top_p=0.9,
        repeat_penalty=1.1,
        stop=("</s>", ""),
        seed=7,
    )
    assert options.stop == ("</s>",)
    assert options.as_kwargs() == {
        "max_tokens": 64,
        "temperature": 0.0,
        "top_p": 0.9,
        "repeat_penalty": 1.1,
        "seed": 7,
        "stop": ["</s>"],
    }
    for kwargs in (
        {"max_tokens": 0},
        {"temperature": -0.1},
        {"temperature": 2.1},
        {"top_p": 0.0},
        {"repeat_penalty": 0.9},
    ):
        with pytest.raises(ValueError):
            GenerationOptions(**kwargs)


def test_chatml_and_plain_templates_keep_logical_order():
    messages = [
        ChatMessage("system", "answer only from context"),
        ChatMessage("user", "می\u200cخواهم بدانم"),
    ]
    chatml = format_chatml(messages)
    assert chatml.startswith("<|im_start|>system\n")
    assert "answer only from context<|im_end|>" in chatml
    assert chatml.endswith("<|im_start|>assistant\n")
    plain = format_plain(messages)
    assert plain.startswith("SYSTEM:\n")
    assert "USER:\nمی\u200cخواهم بدانم" in plain
    assert plain.endswith("ASSISTANT:\n")


def test_token_estimates_are_positive_and_deterministic():
    text = "این یک جملهٔ فارسی است." * 3
    first = estimate_tokens(text)
    assert first == estimate_tokens(text) > 0
    assert estimate_tokens("") == 0
    messages = [ChatMessage("system", "rule"), ChatMessage("user", "سؤال")]
    assert estimate_message_tokens(messages) > estimate_tokens("سؤال")


def test_cancellation_token_is_thread_safe_style_flag():
    token = CancellationToken()
    assert token.is_cancelled is False
    token.cancel()
    assert token.is_cancelled is True
    assert bool(token) is True
    token.reset()
    assert token.is_cancelled is False


def test_base_backend_generate_text_and_context_manager():
    backend = _EchoBackend()
    assert backend.generate_text([ChatMessage("user", "سلام")]) == "سلام"
    assert backend.count_tokens("abc") > 0
    with _EchoBackend() as entered:
        assert entered.model_name == "echo"
