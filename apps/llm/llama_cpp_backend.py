"""Primary local LLM backend: GGUF through ``llama-cpp-python``.

The model runs in-process, loads exactly one local file and never contacts a
network.  ``llama_cpp`` is imported lazily so the web app boots, ingests and
serves lexical retrieval on installations where the runtime is not built yet.
Generation is serialized (one llama.cpp context is not thread-safe) and a
:class:`~apps.llm.base.CancellationToken` can be set from another thread to stop
the stream between deltas.

Prompts use the GGUF chat template by default (``LLM_CHAT_FORMAT=auto``).
``chatml`` and ``plain`` render deterministically for models with a missing or
broken template and for tests.  Context usage is checked before generation and
raises instead of silently dropping evidence.
"""

from __future__ import annotations

import importlib
import logging
import threading
from collections.abc import Iterator, Sequence
from typing import Any

from apps.llm.base import (
    DEFAULT_CONTEXT_SIZE,
    CancellationToken,
    ChatMessage,
    GenerationOptions,
    LLMBackend,
    LLMContextOverflowError,
    LLMError,
    LLMUnavailableError,
    format_chatml,
    format_plain,
    normalize_messages,
)
from apps.llm.profiles import ModelInfo

logger = logging.getLogger(__name__)

CHAT_FORMATS = frozenset({"auto", "chatml", "plain"})
TEMPLATE_OVERHEAD_TOKENS = 48


class LlamaCppBackend(LLMBackend):
    """Lazy in-process llama.cpp backend for one local GGUF file."""

    def __init__(
        self,
        model_info: ModelInfo,
        *,
        context_size: int = DEFAULT_CONTEXT_SIZE,
        threads: int = 2,
        gpu_layers: int = 0,
        batch_size: int = 512,
        chat_format: str = "auto",
        default_options: GenerationOptions | None = None,
        verbose: bool = False,
        llama_factory: Any | None = None,
    ) -> None:
        if int(context_size) < 128:
            raise ValueError("context_size must be at least 128 tokens")
        if int(threads) < 1:
            raise ValueError("threads must be at least 1")
        if int(gpu_layers) < 0:
            raise ValueError("gpu_layers cannot be negative")
        selected_format = str(chat_format).strip().lower()
        if selected_format not in CHAT_FORMATS:
            raise ValueError(
                f"Unknown chat format {chat_format!r}; expected one of {sorted(CHAT_FORMATS)}"
            )
        self.model_info = model_info
        self._context_size = int(context_size)
        self.threads = int(threads)
        self.gpu_layers = int(gpu_layers)
        self.batch_size = max(1, int(batch_size))
        self.chat_format = selected_format
        self.default_options = default_options or GenerationOptions()
        self.verbose = bool(verbose)
        self._llama_factory = llama_factory
        self._model: Any | None = None
        self._generation_lock = threading.RLock()

    # ------------------------------------------------------------------
    # Identity / lifecycle
    # ------------------------------------------------------------------
    @property
    def model_name(self) -> str:
        return self.model_info.model_name or "llama-cpp"

    @property
    def model_path(self) -> str:
        return str(self.model_info.path) if self.model_info.path is not None else ""

    @property
    def context_size(self) -> int:
        return self._context_size

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    @property
    def device(self) -> str:
        return "gpu" if self.gpu_layers > 0 else "cpu"

    def _load_factory(self):
        if self._llama_factory is not None:
            return self._llama_factory
        try:
            module = importlib.import_module("llama_cpp")
        except Exception as exc:  # noqa: BLE001 - optional compiled dependency
            raise LLMUnavailableError(
                "llama-cpp-python is not installed; install requirements-llm.txt "
                "to run the local language model"
            ) from exc
        factory = getattr(module, "Llama", None)
        if factory is None:
            raise LLMUnavailableError("The installed llama_cpp module has no Llama class")
        return factory

    def _ensure_model(self):
        if self._model is not None:
            return self._model
        info = self.model_info
        if not info.available:
            raise LLMUnavailableError(info.reason or "Local model is not available")
        factory = self._load_factory()
        try:
            self._model = factory(
                model_path=str(info.path),
                n_ctx=self._context_size,
                n_threads=self.threads,
                n_batch=self.batch_size,
                n_gpu_layers=self.gpu_layers,
                verbose=self.verbose,
            )
        except Exception as exc:  # noqa: BLE001 - runtime raises many types
            raise LLMUnavailableError(
                f"Could not load local model {info.path}: {exc}"
            ) from exc
        logger.info(
            "Loaded GGUF model %s (context=%s, threads=%s, gpu_layers=%s)",
            info.path,
            self._context_size,
            self.threads,
            self.gpu_layers,
        )
        return self._model

    def close(self) -> None:
        with self._generation_lock:
            model = self._model
            self._model = None
            if model is not None:
                try:  # pragma: no cover - depends on runtime version
                    model.close()
                except Exception:  # noqa: BLE001
                    logger.exception("Could not close llama.cpp model cleanly")

    # ------------------------------------------------------------------
    # Prompt formatting / context accounting
    # ------------------------------------------------------------------
    def format_prompt(self, messages: Sequence[ChatMessage | dict[str, Any]]) -> str:
        normalized = normalize_messages(messages)
        if self.chat_format == "plain":
            return format_plain(normalized)
        # ``auto`` renders the GGUF template inside llama.cpp. ChatML is a close
        # deterministic approximation for prompt accounting; the tokenizer check
        # below is conservative because of TEMPLATE_OVERHEAD_TOKENS.
        return format_chatml(normalized)

    def count_tokens(self, text: str) -> int:
        value = str(text or "")
        if self._model is None:
            from apps.llm.base import estimate_tokens

            return estimate_tokens(value)
        try:
            tokens = self._model.tokenize(value.encode("utf-8"), add_bos=False)
            return len(tokens)
        except Exception:  # noqa: BLE001 - tokenizer may be unavailable
            from apps.llm.base import estimate_tokens

            return estimate_tokens(value)

    def context_usage(
        self,
        messages: Sequence[ChatMessage | dict[str, Any]],
        *,
        options: GenerationOptions | None = None,
    ) -> dict[str, int]:
        """Return prompt/answer/available token accounting for diagnostics."""

        opts = options or self.default_options
        prompt = self.format_prompt(messages)
        prompt_tokens = self.count_tokens(prompt)
        if self.chat_format == "auto":
            prompt_tokens += TEMPLATE_OVERHEAD_TOKENS
        return {
            "prompt_tokens": prompt_tokens,
            "max_tokens": opts.max_tokens,
            "context_size": self._context_size,
            "available_tokens": max(0, self._context_size - prompt_tokens),
        }

    def _check_context(
        self,
        messages: Sequence[ChatMessage | dict[str, Any]],
        options: GenerationOptions,
    ) -> None:
        usage = self.context_usage(messages, options=options)
        available = self._context_size - usage["prompt_tokens"]
        if options.max_tokens > available:
            raise LLMContextOverflowError(usage["prompt_tokens"] + options.max_tokens, self._context_size)

    # ------------------------------------------------------------------
    # Generation
    # ------------------------------------------------------------------
    @staticmethod
    def _delta_content(chunk: Any) -> str:
        if not isinstance(chunk, dict):
            return ""
        choices = chunk.get("choices") or []
        if not choices or not isinstance(choices[0], dict):
            return ""
        choice = choices[0]
        delta = choice.get("delta") or {}
        if isinstance(delta, dict) and delta.get("content"):
            return str(delta["content"])
        if choice.get("text"):
            return str(choice["text"])
        return ""

    @staticmethod
    def _close_stream(stream: Any) -> None:
        close = getattr(stream, "close", None)
        if callable(close):
            try:
                close()
            except Exception:  # noqa: BLE001 - best effort
                pass

    def generate(
        self,
        messages: Sequence[ChatMessage | dict[str, Any]],
        *,
        options: GenerationOptions | None = None,
        cancellation: CancellationToken | None = None,
    ) -> Iterator[str]:
        normalized = normalize_messages(messages)
        opts = options or self.default_options
        if cancellation is not None and cancellation.is_cancelled:
            return

        with self._generation_lock:
            model = self._ensure_model()
            self._check_context(normalized, opts)
            if cancellation is not None and cancellation.is_cancelled:
                return
            kwargs = opts.as_kwargs()
            try:
                if self.chat_format == "auto":
                    stream = model.create_chat_completion(
                        messages=[message.as_dict() for message in normalized],
                        stream=True,
                        **kwargs,
                    )
                else:
                    stream = model.create_completion(
                        prompt=self.format_prompt(normalized),
                        stream=True,
                        **kwargs,
                    )
            except Exception as exc:  # noqa: BLE001 - runtime-specific failures
                raise LLMError(f"Could not start local generation: {exc}") from exc
            try:
                for chunk in stream:
                    if cancellation is not None and cancellation.is_cancelled:
                        break
                    content = self._delta_content(chunk)
                    if content:
                        yield content
            except GeneratorExit:  # caller stopped iterating
                raise
            except LLMError:
                raise
            except Exception as exc:  # noqa: BLE001 - runtime-specific failures
                raise LLMError(f"Local generation failed: {exc}") from exc
            finally:
                self._close_stream(stream)


__all__ = ["CHAT_FORMATS", "LlamaCppBackend"]
