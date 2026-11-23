"""llama.cpp backend behaviour with an injected deterministic runtime (M8).

No test imports or downloads llama.cpp.  ``llama_factory`` receives the same
keyword arguments the real ``Llama`` class would, which verifies model path,
context, thread and GPU configuration.
"""

from __future__ import annotations

import pytest

from apps.llm.base import (
    CancellationToken,
    ChatMessage,
    GenerationOptions,
    LLMContextOverflowError,
    LLMError,
    LLMUnavailableError,
)
from apps.llm.llama_cpp_backend import LlamaCppBackend
from apps.llm.profiles import PROFILE_FILENAMES, ModelInfo


class FakeLlama:
    last: FakeLlama | None = None

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.calls: list[tuple] = []
        self.closed = False
        self.fail_after: int | None = None
        FakeLlama.last = self

    @staticmethod
    def _chunks(texts):
        return [{"choices": [{"delta": {"content": text}}]} for text in texts]

    def create_chat_completion(self, messages, stream=True, **kwargs):
        self.calls.append(("chat", messages, kwargs, stream))
        return iter(self._chunks(["سلام", " دنیا"]))

    def create_completion(self, prompt, stream=True, **kwargs):
        self.calls.append(("completion", prompt, kwargs, stream))
        return iter(self._chunks(["پاسخ"]))

    def tokenize(self, data, add_bos=False):
        self.tokenize_calls = getattr(self, "tokenize_calls", [])
        self.tokenize_calls.append((data, add_bos))
        return list(range(max(1, len(data) // 4)))

    def close(self):
        self.closed = True


def make_info(tmp_path, *, available: bool = True) -> ModelInfo:
    path = tmp_path / PROFILE_FILENAMES["small"]
    if available:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"GGUF" + (3).to_bytes(4, "little") + b"\0" * 2048)
        return ModelInfo(
            "small",
            path,
            PROFILE_FILENAMES["small"],
            exists=True,
            size_bytes=path.stat().st_size,
            gguf_version=3,
            source="profile",
        )
    return ModelInfo(
        "small",
        None,
        PROFILE_FILENAMES["small"],
        reason="model file is missing",
        source="missing",
    )


def make_backend(tmp_path, **kwargs) -> LlamaCppBackend:
    options = kwargs.pop("default_options", None)
    return LlamaCppBackend(
        make_info(tmp_path),
        context_size=kwargs.pop("context_size", 4096),
        threads=kwargs.pop("threads", 3),
        gpu_layers=kwargs.pop("gpu_layers", 0),
        chat_format=kwargs.pop("chat_format", "auto"),
        default_options=options,
        llama_factory=FakeLlama,
        **kwargs,
    )


@pytest.fixture(autouse=True)
def reset_fake_runtime():
    FakeLlama.last = None
    yield
    FakeLlama.last = None


def test_auto_mode_streams_chat_deltas_and_configures_runtime(tmp_path):
    backend = make_backend(tmp_path, context_size=512)
    options = GenerationOptions(max_tokens=32, temperature=0.0, stop=("<|im_end|>",))
    text = list(
        backend.generate(
            [
                ChatMessage("system", "فقط از متن پاسخ بده"),
                ChatMessage("user", "پرسش"),
            ],
            options=options,
        )
    )
    assert text == ["سلام", " دنیا"]
    runtime = FakeLlama.last
    assert runtime.kwargs["model_path"] == str(make_info(tmp_path).path)
    assert runtime.kwargs["n_ctx"] == 512
    assert runtime.kwargs["n_threads"] == 3
    assert runtime.kwargs["n_gpu_layers"] == 0
    kind, messages, kwargs, stream = runtime.calls[0]
    assert kind == "chat"
    assert messages == [
        {"role": "system", "content": "فقط از متن پاسخ بده"},
        {"role": "user", "content": "پرسش"},
    ]
    assert stream is True
    assert kwargs["temperature"] == 0.0
    assert kwargs["max_tokens"] == 32
    assert kwargs["stop"] == ["<|im_end|>"]
    assert backend.is_loaded is True
    assert backend.device == "cpu"
    backend.close()
    assert backend.is_loaded is False
    assert runtime.closed is True


def test_chatml_renders_and_uses_create_completion(tmp_path):
    backend = make_backend(tmp_path, chat_format="chatml")
    options = GenerationOptions(max_tokens=16, stop=("<|im_end|>",))
    assert list(backend.generate([ChatMessage("user", "سلام")], options=options)) == ["پاسخ"]
    kind, prompt, kwargs, _stream = FakeLlama.last.calls[0]
    assert kind == "completion"
    assert prompt.startswith("<|im_start|>user\nسلام<|im_end|>")
    assert prompt.endswith("<|im_start|>assistant\n")
    assert kwargs["stop"] == ["<|im_end|>"]


def test_plain_template_is_supported(tmp_path):
    backend = make_backend(tmp_path, chat_format="plain")
    list(backend.generate([ChatMessage("user", "سلام")]))
    kind, prompt, _kwargs, _stream = FakeLlama.last.calls[0]
    assert kind == "completion"
    assert prompt.startswith("USER:\nسلام")


def test_cancellation_stops_between_deltas(tmp_path):
    backend = make_backend(tmp_path)
    token = CancellationToken()
    stream = backend.generate([ChatMessage("user", "پرسش")], cancellation=token)
    assert next(stream) == "سلام"
    token.cancel()
    assert list(stream) == []


def test_pre_cancelled_generation_does_not_load_model(tmp_path):
    backend = make_backend(tmp_path)
    token = CancellationToken()
    token.cancel()
    assert list(backend.generate([ChatMessage("user", "x")], cancellation=token)) == []
    assert FakeLlama.last is None
    assert backend.is_loaded is False


def test_context_overflow_is_explicit_and_blocks_generation(tmp_path):
    backend = make_backend(tmp_path, context_size=128)
    with pytest.raises(LLMContextOverflowError) as excinfo:
        list(
            backend.generate(
                [ChatMessage("user", "متن کوتاه")],
                options=GenerationOptions(max_tokens=120),
            )
        )
    assert excinfo.value.needed_tokens > 128
    assert FakeLlama.last is not None
    assert FakeLlama.last.calls == []


def test_missing_model_raises_before_loading_runtime(tmp_path):
    backend = LlamaCppBackend(make_info(tmp_path, available=False), llama_factory=FakeLlama)
    with pytest.raises(LLMUnavailableError, match="missing"):
        list(backend.generate([ChatMessage("user", "x")]))
    assert FakeLlama.last is None


def test_tokenizer_override_and_generation_failure_wrapping(tmp_path):
    backend = make_backend(tmp_path)
    list(backend.generate([ChatMessage("user", "1234567890")]))
    assert backend.count_tokens("1234567890") == 2

    class FailingLlama(FakeLlama):
        def create_chat_completion(self, messages, stream=True, **kwargs):
            def broken():
                yield {"choices": [{"delta": {"content": "نیمه"}}]}
                raise RuntimeError("runtime exploded")

            return broken()

    failing = LlamaCppBackend(make_info(tmp_path), llama_factory=FailingLlama)
    collected: list[str] = []
    with pytest.raises(LLMError, match="Local generation failed"):
        for delta in failing.generate([ChatMessage("user", "x")]):
            collected.append(delta)
    assert collected == ["نیمه"]


def test_constructor_validates_configuration(tmp_path):
    info = make_info(tmp_path)
    with pytest.raises(ValueError, match="chat format"):
        LlamaCppBackend(info, chat_format="xml", llama_factory=FakeLlama)
    with pytest.raises(ValueError, match="context_size"):
        LlamaCppBackend(info, context_size=10, llama_factory=FakeLlama)
    with pytest.raises(ValueError, match="threads"):
        LlamaCppBackend(info, threads=0, llama_factory=FakeLlama)
    with pytest.raises(ValueError, match="gpu_layers"):
        LlamaCppBackend(info, gpu_layers=-1, llama_factory=FakeLlama)
