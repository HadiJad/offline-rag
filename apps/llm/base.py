"""Backend-neutral contracts for the local language model.

Nothing in this module imports a model runtime.  It defines the small surface
the QA layer uses (messages, options, cancellation, streaming) so alternative
backends can be added without touching callers.  The primary implementation is
:mod:`apps.llm.llama_cpp_backend`.

Design rules:

* generation is *synchronous and streaming*; callers iterate text deltas;
* temperature defaults to 0.0 because answers must be grounded;
* cancellation is checked between deltas, so a UI stop button can end a
  generation without killing the worker;
* context accounting is conservative and raises instead of silently dropping
  evidence;
* no field accepts a URL or performs network access.
"""

from __future__ import annotations

import math
import re
import threading
from abc import ABC, abstractmethod
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any

VALID_ROLES = frozenset({"system", "user", "assistant"})
DEFAULT_MAX_TOKENS = 768
DEFAULT_CONTEXT_SIZE = 4096
CHARS_PER_TOKEN = 3.0
WORDS_PER_TOKEN = 1 / 1.35


class LLMError(RuntimeError):
    """Base class for local model failures."""


class LLMUnavailableError(LLMError):
    """The runtime or the configured local model file cannot be used."""


class LLMContextOverflowError(LLMError):
    """The rendered prompt plus the requested output exceeds the context window."""

    def __init__(self, needed_tokens: int, available_tokens: int) -> None:
        self.needed_tokens = int(needed_tokens)
        self.available_tokens = int(available_tokens)
        super().__init__(
            "Prompt needs about "
            f"{self.needed_tokens} tokens, but only {self.available_tokens} are "
            "available after reserving space for the answer. Reduce the evidence "
            "or raise LLM_CONTEXT_SIZE."
        )


class GenerationCancelled(LLMError):
    """Raised only by explicit cancellation helpers; streaming simply stops."""


@dataclass(frozen=True)
class ChatMessage:
    """One chat message in logical order."""

    role: str
    content: str

    def __post_init__(self) -> None:
        role = str(self.role).strip().lower()
        if role not in VALID_ROLES:
            raise ValueError(f"Unsupported chat role {self.role!r}")
        if not isinstance(self.content, str):
            raise ValueError("Chat message content must be a string")
        object.__setattr__(self, "role", role)

    def as_dict(self) -> dict[str, str]:
        return {"role": self.role, "content": self.content}


def normalize_messages(
    messages: Sequence[ChatMessage | dict[str, Any]],
) -> list[ChatMessage]:
    """Validate and copy messages; rejects empty conversations and bad roles."""

    normalized: list[ChatMessage] = []
    for message in messages:
        if isinstance(message, ChatMessage):
            normalized.append(message)
        elif isinstance(message, dict):
            try:
                normalized.append(
                    ChatMessage(str(message["role"]), str(message["content"]))
                )
            except KeyError as exc:
                raise ValueError("Chat message dict needs role and content") from exc
        else:
            raise ValueError(f"Unsupported chat message type: {type(message)!r}")
    if not normalized:
        raise ValueError("At least one chat message is required")
    return normalized


@dataclass(frozen=True)
class GenerationOptions:
    """Sampling/output options with conservative, grounding-friendly defaults."""

    max_tokens: int = DEFAULT_MAX_TOKENS
    temperature: float = 0.0
    top_p: float = 0.95
    repeat_penalty: float = 1.05
    stop: tuple[str, ...] = ()
    seed: int = -1

    def __post_init__(self) -> None:
        if int(self.max_tokens) < 1:
            raise ValueError("max_tokens must be at least 1")
        if not 0.0 <= float(self.temperature) <= 2.0:
            raise ValueError("temperature must be between 0 and 2")
        if not 0.0 < float(self.top_p) <= 1.0:
            raise ValueError("top_p must be in (0, 1]")
        if not 1.0 <= float(self.repeat_penalty) <= 2.0:
            raise ValueError("repeat_penalty must be between 1 and 2")
        stops = tuple(str(item) for item in self.stop if str(item))
        object.__setattr__(self, "stop", stops)
        object.__setattr__(self, "max_tokens", int(self.max_tokens))
        object.__setattr__(self, "temperature", float(self.temperature))
        object.__setattr__(self, "top_p", float(self.top_p))
        object.__setattr__(self, "repeat_penalty", float(self.repeat_penalty))
        object.__setattr__(self, "seed", int(self.seed))

    def as_kwargs(self) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            "top_p": self.top_p,
            "repeat_penalty": self.repeat_penalty,
            "seed": self.seed,
        }
        if self.stop:
            kwargs["stop"] = list(self.stop)
        return kwargs


class CancellationToken:
    """Thread-safe stop flag checked between generated deltas."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    def reset(self) -> None:
        self._event.clear()

    @property
    def is_cancelled(self) -> bool:
        return self._event.is_set()

    def __bool__(self) -> bool:  # convenience: ``if token``
        return self.is_cancelled


@dataclass(frozen=True)
class LLMStatus:
    """Serializable readiness snapshot; never loads the model."""

    backend: str
    profile: str
    model_path: str
    model_name: str
    model_size_bytes: int
    context_size: int
    available: bool
    reason: str
    package_available: bool
    gpu_layers: int
    device: str = "cpu"
    provider: str = ""
    online: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "backend": self.backend,
            "profile": self.profile,
            "model_path": self.model_path,
            "model_name": self.model_name,
            "model_size_bytes": self.model_size_bytes,
            "context_size": self.context_size,
            "available": self.available,
            "reason": self.reason,
            "package_available": self.package_available,
            "gpu_layers": self.gpu_layers,
            "device": self.device,
            "provider": self.provider,
            "online": self.online,
        }


def estimate_tokens(text: str) -> int:
    """Deterministic upper estimate used before a tokenizer is available."""

    value = str(text or "")
    if not value.strip():
        return 0
    words = [word for word in re.split(r"\s+", value) if word]
    return max(1, math.ceil(len(words) / WORDS_PER_TOKEN), math.ceil(len(value) / CHARS_PER_TOKEN))


def estimate_message_tokens(messages: Sequence[ChatMessage | dict[str, Any]]) -> int:
    """Estimate prompt cost including role/template overhead."""

    total = 0
    for message in normalize_messages(messages):
        total += estimate_tokens(message.content) + 8  # role + separators
    return total + 8  # assistant generation prefix


def format_chatml(messages: Sequence[ChatMessage | dict[str, Any]]) -> str:
    """Render the ChatML template used by Qwen2.5 and many other instruct GGUFs."""

    parts: list[str] = []
    for message in normalize_messages(messages):
        parts.append(
            f"<|im_start|>{message.role}\n{message.content.strip()}<|im_end|>\n"
        )
    parts.append("<|im_start|>assistant\n")
    return "".join(parts)


def format_plain(messages: Sequence[ChatMessage | dict[str, Any]]) -> str:
    """Template-free fallback for models without a chat template."""

    labels = {"system": "SYSTEM", "user": "USER", "assistant": "ASSISTANT"}
    parts = []
    for message in normalize_messages(messages):
        parts.append(f"{labels[message.role]}:\n{message.content.strip()}\n")
    parts.append("ASSISTANT:\n")
    return "\n".join(parts)


class LLMBackend(ABC):
    """Minimal synchronous streaming contract shared by all backends."""

    @property
    @abstractmethod
    def model_name(self) -> str:
        """Stable, user-visible model identifier."""

    @property
    @abstractmethod
    def context_size(self) -> int:
        """Total context window in tokens."""

    @abstractmethod
    def generate(
        self,
        messages: Sequence[ChatMessage | dict[str, Any]],
        *,
        options: GenerationOptions | None = None,
        cancellation: CancellationToken | None = None,
    ) -> Iterator[str]:
        """Yield answer text deltas in order, stopping promptly on cancellation."""

    def generate_text(
        self,
        messages: Sequence[ChatMessage | dict[str, Any]],
        *,
        options: GenerationOptions | None = None,
        cancellation: CancellationToken | None = None,
    ) -> str:
        """Convenience wrapper that joins the stream (used by tests/tools)."""

        return "".join(
            self.generate(messages, options=options, cancellation=cancellation)
        )

    def count_tokens(self, text: str) -> int:
        """Approximate token count; backends with a tokenizer override this."""

        return estimate_tokens(text)

    @property
    def is_loaded(self) -> bool:
        return False

    def close(self) -> None:
        """Release model resources; safe to call repeatedly."""

        return None

    def __enter__(self) -> LLMBackend:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()


__all__ = [
    "CHARS_PER_TOKEN",
    "DEFAULT_CONTEXT_SIZE",
    "DEFAULT_MAX_TOKENS",
    "CancellationToken",
    "ChatMessage",
    "GenerationCancelled",
    "GenerationOptions",
    "LLMBackend",
    "LLMContextOverflowError",
    "LLMError",
    "LLMStatus",
    "LLMUnavailableError",
    "VALID_ROLES",
    "estimate_message_tokens",
    "estimate_tokens",
    "format_chatml",
    "format_plain",
    "normalize_messages",
]
