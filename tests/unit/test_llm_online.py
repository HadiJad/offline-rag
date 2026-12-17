"""Optional OpenAI-compatible online LLM backend and model discovery."""

from __future__ import annotations

import json

import pytest
from django.test import override_settings

from apps.llm import registry
from apps.llm.base import (
    CancellationToken,
    GenerationOptions,
    LLMContextOverflowError,
    LLMError,
    LLMUnavailableError,
)
from apps.llm.openai_compatible import (
    OnlineConfigError,
    OpenAICompatibleBackend,
    chat_completions_url,
    list_online_models,
    models_url,
    normalize_base_url,
    validate_online_config,
)
from apps.llm.openai_compatible import (
    test_online_connection as check_online_connection,
)
from apps.llm.profiles import (
    discover_local_models,
    resolve_local_model_choice,
    resolve_model_file,
)
from apps.llm.registry import llm_status, reset_llm_backend, resolve_llm_backend


class FakeResponse:
    def __init__(self, body: bytes = b"", *, headers=None, lines=None):
        self._body = body
        self._lines = list(lines or [])
        self.headers = headers if headers is not None else {"Content-Type": "application/json"}

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def read(self, *args):
        return self._body

    def __iter__(self):
        return iter(self._lines)

    def close(self):
        return None


class FakeOpener:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    def __call__(self, request, timeout=None):
        self.calls.append((request, timeout))
        if self.error is not None:
            raise self.error
        return self.response


def test_url_normalization_and_endpoints():
    assert normalize_base_url("https://api.openai.com/v1/") == "https://api.openai.com/v1"
    assert (
        chat_completions_url("https://api.openai.com/v1")
        == "https://api.openai.com/v1/chat/completions"
    )
    assert (
        chat_completions_url("https://api.openai.com")
        == "https://api.openai.com/v1/chat/completions"
    )
    assert (
        chat_completions_url("https://example.test/v1/chat/completions")
        == "https://example.test/v1/chat/completions"
    )
    assert models_url("https://api.openai.com/v1") == "https://api.openai.com/v1/models"
    assert models_url("https://api.openai.com") == "https://api.openai.com/v1/models"
    for bad in (
        "",
        "ftp://example.test/v1",
        "https://user:pass@example.test/v1",
        "https://example.test/v1?x=1",
        "not-a-url",
    ):
        with pytest.raises(OnlineConfigError):
            normalize_base_url(bad)


def test_list_online_models_parses_and_sorts_ids():
    opener = FakeOpener(
        FakeResponse(
            json.dumps(
                {
                    "data": [
                        {"id": "z-model"},
                        {"id": "a-model"},
                        {"id": "a-model"},
                        {"name": "named-model"},
                    ]
                }
            ).encode()
        )
    )
    models = list_online_models("https://example.test/v1", "secret-key", opener=opener)
    assert models == ["a-model", "named-model", "z-model"]
    request, _timeout = opener.calls[0]
    assert request.get_header("Authorization") == "Bearer secret-key"
    assert request.full_url == "https://example.test/v1/models"


def test_connection_test_reports_success_and_scrubs_secret_errors():
    opener = FakeOpener(FakeResponse(json.dumps({"data": [{"id": "gpt-test"}]}).encode()))
    result = check_online_connection(
        base_url="https://example.test/v1",
        api_key="super-secret",
        provider="Example",
        model="gpt-test",
        opener=opener,
    )
    assert result["ok"] is True
    assert result["models"] == ["gpt-test"]
    assert result["model_available"] is True
    assert "super-secret" not in json.dumps(result)

    import urllib.error

    error = urllib.error.HTTPError(
        "https://example.test/v1/models",
        401,
        "Unauthorized",
        {},
        None,
    )
    error.read = lambda *a: json.dumps({"error": {"message": "invalid key super-secret"}}).encode()
    failed = check_online_connection(
        base_url="https://example.test/v1",
        api_key="super-secret",
        opener=FakeOpener(error=error),
    )
    assert failed["ok"] is False
    assert "401" in failed["message"]
    assert "super-secret" not in failed["message"]


def test_connection_test_falls_back_to_generation_ping():
    import urllib.error

    error = urllib.error.HTTPError("https://example.test/v1/models", 404, "Not Found", {}, None)
    error.read = lambda *a: b""
    calls = []

    class RoutingOpener:
        def __call__(self, request, timeout=None):
            calls.append(request)
            if request.full_url.endswith("/models"):
                raise error
            return FakeResponse(
                json.dumps(
                    {"choices": [{"message": {"role": "assistant", "content": "ok"}}]}
                ).encode()
            )

    result = check_online_connection(
        base_url="https://example.test/v1",
        api_key="secret",
        model="custom-model",
        opener=RoutingOpener(),
    )
    assert result["ok"] is True
    assert result["models"] == ["custom-model"]
    assert calls[-1].full_url == "https://example.test/v1/chat/completions"


def test_online_backend_streams_deltas_and_sends_payload():
    lines = [
        b'data: {"choices":[{"delta":{"content":"Hello"}}]}\n',
        b"\n",
        b'data: {"choices":[{"delta":{"content":" world"}}]}\n',
        b"data: [DONE]\n",
    ]
    opener = FakeOpener(FakeResponse(headers={"Content-Type": "text/event-stream"}, lines=lines))
    backend = OpenAICompatibleBackend(
        base_url="https://example.test/v1",
        model="gpt-test",
        api_key="key-123",
        provider="Example",
        context_size=1024,
        opener=opener,
    )
    text = backend.generate_text(
        [{"role": "user", "content": "Say hello"}],
        options=GenerationOptions(max_tokens=16, temperature=0.0),
    )
    assert text == "Hello world"
    request, _timeout = opener.calls[0]
    payload = json.loads(request.data.decode())
    assert payload["model"] == "gpt-test"
    assert payload["stream"] is True
    assert payload["messages"] == [{"role": "user", "content": "Say hello"}]
    assert request.get_header("Authorization") == "Bearer key-123"
    assert backend.model_name == "gpt-test"
    assert backend.device == "online"


def test_online_backend_handles_non_stream_json_and_cancellation():
    opener = FakeOpener(
        FakeResponse(
            json.dumps(
                {"choices": [{"message": {"role": "assistant", "content": "single"}}]}
            ).encode()
        )
    )
    backend = OpenAICompatibleBackend(
        base_url="https://example.test/v1",
        model="gpt-test",
        context_size=1024,
        opener=opener,
    )
    assert backend.generate_text([{"role": "user", "content": "hi"}]) == "single"

    token = CancellationToken()
    token.cancel()
    assert list(backend.generate([{"role": "user", "content": "hi"}], cancellation=token)) == []
    assert len(opener.calls) == 1

    with pytest.raises(LLMContextOverflowError):
        list(backend.generate([{"role": "user", "content": "x" * 5000}]))
    with pytest.raises(OnlineConfigError):
        OpenAICompatibleBackend(base_url="https://example.test/v1", model="")


def test_online_backend_masks_key_in_http_errors():
    import urllib.error

    error = urllib.error.HTTPError(
        "https://example.test/v1/chat/completions", 403, "Forbidden", {}, None
    )
    error.read = lambda *a: json.dumps({"error": "denied key abc-secret"}).encode()
    backend = OpenAICompatibleBackend(
        base_url="https://example.test/v1",
        model="gpt-test",
        api_key="abc-secret",
        opener=FakeOpener(error=error),
    )
    with pytest.raises(LLMError) as excinfo:
        list(backend.generate([{"role": "user", "content": "hi"}]))
    assert "403" in str(excinfo.value)
    assert "abc-secret" not in str(excinfo.value)

    backend = OpenAICompatibleBackend(
        base_url="https://example.test/v1",
        model="gpt-test",
        opener=FakeOpener(
            FakeResponse(
                headers={"Content-Type": "text/event-stream"},
                lines=[b'data: {"error":{"message":"bad abc-secret"}}\n'],
            )
        ),
        api_key="abc-secret",
    )
    with pytest.raises(LLMError) as excinfo:
        list(backend.generate([{"role": "user", "content": "hi"}]))
    assert "abc-secret" not in str(excinfo.value)


def test_online_registry_status_and_backend_selection(tmp_path):
    settings_values = {
        "LLM_MODEL_DIR": str(tmp_path / "llm"),
        "LLM_PROFILE": "small",
        "LLM_BACKEND": "llama_cpp",
        "LLM_LOCAL_MODEL": "",
        "LLM_MODEL_PATH": "",
        "LLM_CONTEXT_SIZE": 4096,
        "ONLINE_LLM_ENABLED": True,
        "ONLINE_LLM_PROVIDER": "Example",
        "ONLINE_LLM_BASE_URL": "https://example.test/v1",
        "ONLINE_LLM_API_KEY": "secret-key",
        "ONLINE_LLM_MODEL": "gpt-test",
        "ONLINE_LLM_TIMEOUT": 30,
    }
    reset_llm_backend()
    with override_settings(**settings_values):
        status = llm_status()
        assert status.available is True
        assert status.online is True
        assert status.device == "online"
        assert status.provider == "Example"
        assert status.model_name == "gpt-test"
        public = registry.public_llm_status()
        assert public["online"] is True
        assert public["provider"] == "Example"
        assert "secret-key" not in json.dumps(public)

        backend = resolve_llm_backend()
        assert isinstance(backend, OpenAICompatibleBackend)
        assert backend.context_size == 4096
        assert backend.has_api_key is True

        cached = registry.get_llm_backend()
        assert cached is registry.get_llm_backend()
        reset_llm_backend()

    with override_settings(
        **{**settings_values, "ONLINE_LLM_MODEL": "", "ONLINE_LLM_ENABLED": True}
    ):
        status = llm_status()
        assert status.available is False
        assert "model" in status.reason.lower()
        with pytest.raises(LLMUnavailableError):
            resolve_llm_backend()
    reset_llm_backend()


def test_validate_online_config_requires_url_and_model():
    ready, reason = validate_online_config({"base_url": "https://example.test/v1", "model": "m"})
    assert ready is True and reason == ""
    ready, reason = validate_online_config({"base_url": "", "model": "m"})
    assert ready is False and "URL" in reason
    ready, reason = validate_online_config({"base_url": "https://example.test/v1"})
    assert ready is False and "model" in reason.lower()


def _write_gguf(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"GGUF" + (3).to_bytes(4, "little") + b"\0" * 2048)
    return path


def test_local_model_discovery_and_selection_overrides_env_path(tmp_path):
    model_dir = tmp_path / "llm"
    first = _write_gguf(model_dir / "qwen2.5-3b-instruct-q4_k_m.gguf")
    second = _write_gguf(model_dir / "custom" / "other-model.gguf")
    bad = model_dir / "broken.gguf"
    bad.write_bytes(b"not gguf")

    with override_settings(LLM_MODEL_DIR=str(model_dir)):
        models = discover_local_models()
        by_name = {item["name"]: item for item in models}
        assert by_name[first.name]["available"] is True
        assert by_name[second.name]["relative_path"] == "custom/other-model.gguf"
        assert by_name["broken.gguf"]["available"] is False
        assert resolve_local_model_choice("custom/other-model.gguf") is not None
        assert resolve_local_model_choice("../outside.gguf") is None
        assert resolve_local_model_choice("/etc/passwd") is None
        assert resolve_local_model_choice("other-model.gguf") is None

        config = {
            "LLM_MODEL_PATH": str(model_dir / "qwen2.5-3b-instruct-q4_k_m.gguf"),
            "LLM_PROFILE": "small",
            "LLM_LOCAL_MODEL": "custom/other-model.gguf",
        }
        with override_settings(**config):
            info = resolve_model_file("small")
        assert info.available is True
        assert info.path == second
        assert info.source == "selected"
