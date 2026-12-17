"""Optional OpenAI-compatible online LLM backend.

The default deployment stays fully offline.  When the user explicitly enables
an online provider in Settings, this module talks to any OpenAI-compatible
``/chat/completions`` endpoint (OpenAI, OpenRouter, Groq, Ollama, LM Studio,
vLLM and similar) using only the Python standard library.

The API key is only sent in the ``Authorization`` header.  It is never logged,
returned to the browser, or included in error messages.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator, Sequence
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
    estimate_message_tokens,
    normalize_messages,
)

logger = logging.getLogger(__name__)

DEFAULT_ONLINE_TIMEOUT = 60
DEFAULT_MODELS_TIMEOUT = 12
_READ_LIMIT = 4096


class OnlineConfigError(ValueError):
    """Configuration problem with a safe, user-facing message."""


def normalize_base_url(value: str | None) -> str:
    """Validate and normalize an http(s) provider base URL."""

    raw = str(value or "").strip()
    if not raw:
        raise OnlineConfigError("Provider base URL is required")
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise OnlineConfigError("Base URL must start with http:// or https://")
    if parsed.username or parsed.password:
        raise OnlineConfigError("Base URL must not include credentials")
    if parsed.query or parsed.fragment:
        raise OnlineConfigError("Base URL must not contain a query or fragment")
    return raw.rstrip("/")


def _path_ends_with(url_path: str, suffix: str) -> bool:
    cleaned = url_path.rstrip("/")
    return cleaned == suffix or cleaned.endswith(suffix)


def chat_completions_url(base_url: str | None) -> str:
    base = normalize_base_url(base_url)
    path = urllib.parse.urlparse(base).path
    if _path_ends_with(path, "/chat/completions"):
        return base
    if _path_ends_with(path, "/v1") or "/v1/" in path:
        return base + "/chat/completions"
    if not path or path == "/":
        return base + "/v1/chat/completions"
    return base + "/chat/completions"


def models_url(base_url: str | None) -> str:
    base = normalize_base_url(base_url)
    path = urllib.parse.urlparse(base).path
    if _path_ends_with(path, "/chat/completions"):
        base = base[: -len("/chat/completions")]
        path = urllib.parse.urlparse(base).path
    if _path_ends_with(path, "/v1") or "/v1/" in path:
        return base + "/models"
    if not path or path == "/":
        return base + "/v1/models"
    return base + "/models"


def _headers(api_key: str, *, accept: str = "application/json") -> dict[str, str]:
    headers = {
        "Accept": accept,
        "User-Agent": "offline-rag/0.1",
    }
    key = str(api_key or "").strip()
    if key:
        headers["Authorization"] = f"Bearer {key}"
    return headers


def _scrub(text: str, api_key: str = "") -> str:
    value = " ".join(str(text or "").split())
    key = str(api_key or "").strip()
    if key:
        value = value.replace(key, "***")
    return value[:_READ_LIMIT]


def _provider_error(exc: urllib.error.HTTPError, api_key: str = "") -> str:
    detail = ""
    try:
        raw = exc.read(_READ_LIMIT)
        body = raw.decode("utf-8", errors="replace")
        try:
            payload = json.loads(body)
        except ValueError:
            payload = None
        if isinstance(payload, dict):
            error = payload.get("error")
            if isinstance(error, dict):
                detail = str(error.get("message") or error.get("code") or "")
            elif isinstance(error, str):
                detail = error
            if not detail:
                detail = str(payload.get("message") or payload.get("detail") or "")
        if not detail:
            detail = body
    except Exception:  # noqa: BLE001 - best effort error extraction
        detail = ""
    return _scrub(detail, api_key) or f"HTTP {getattr(exc, 'code', '')}"


def _network_error(exc: BaseException, *, api_key: str = "") -> str:
    reason = getattr(exc, "reason", None) or exc
    return _scrub(str(reason), api_key) or "connection failed"


def _read_json_response(response: Any) -> Any:
    raw = response.read()
    return json.loads(raw.decode("utf-8", errors="replace"))


def list_online_models(
    base_url: str,
    api_key: str = "",
    *,
    timeout: float = DEFAULT_MODELS_TIMEOUT,
    opener: Callable[..., Any] | None = None,
) -> list[str]:
    """Return model ids exposed by an OpenAI-compatible ``/models`` endpoint."""

    open_url = opener or urllib.request.urlopen
    url = models_url(base_url)
    request = urllib.request.Request(
        url,
        headers=_headers(api_key),
        method="GET",
    )
    try:
        with open_url(request, timeout=timeout) as response:
            payload = _read_json_response(response)
    except urllib.error.HTTPError as exc:
        raise LLMError(
            f"Provider returned HTTP {exc.code}: {_provider_error(exc, api_key)}"
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise LLMUnavailableError(
            f"Could not reach provider: {_network_error(exc, api_key=api_key)}"
        ) from exc
    except ValueError as exc:
        raise LLMError("Provider returned an invalid JSON response") from exc

    items: list[Any]
    if isinstance(payload, dict):
        items = payload.get("data") or payload.get("models") or []
    elif isinstance(payload, list):
        items = payload
    else:
        items = []

    identifiers: list[str] = []
    for item in items:
        if isinstance(item, str):
            model_id = item.strip()
        elif isinstance(item, dict):
            model_id = str(item.get("id") or item.get("name") or "").strip()
        else:
            model_id = ""
        if model_id and model_id not in identifiers:
            identifiers.append(model_id)
    identifiers.sort(key=str.lower)
    return identifiers


def ping_online_model(
    base_url: str,
    api_key: str = "",
    model: str = "",
    *,
    timeout: float = DEFAULT_ONLINE_TIMEOUT,
    opener: Callable[..., Any] | None = None,
) -> bool:
    """Send a minimal non-streaming completion to verify model availability."""

    open_url = opener or urllib.request.urlopen
    if not str(model or "").strip():
        raise OnlineConfigError("Select a model before testing generation")
    payload = {
        "model": str(model).strip(),
        "messages": [{"role": "user", "content": "ping"}],
        "max_tokens": 1,
        "temperature": 0,
        "stream": False,
    }
    request = urllib.request.Request(
        chat_completions_url(base_url),
        data=json.dumps(payload).encode("utf-8"),
        headers={
            **_headers(api_key, accept="application/json"),
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with open_url(request, timeout=timeout) as response:
            _read_json_response(response)
    except urllib.error.HTTPError as exc:
        raise LLMError(
            f"Provider returned HTTP {exc.code}: {_provider_error(exc, api_key)}"
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise LLMUnavailableError(
            f"Could not reach provider: {_network_error(exc, api_key=api_key)}"
        ) from exc
    except ValueError as exc:
        raise LLMError("Provider returned an invalid JSON response") from exc
    return True


def test_online_connection(
    *,
    base_url: str,
    api_key: str = "",
    provider: str = "",
    model: str = "",
    timeout: float = DEFAULT_MODELS_TIMEOUT,
    opener: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Check reachability and credentials without leaking the API key."""

    try:
        base = normalize_base_url(base_url)
    except OnlineConfigError as exc:
        return {
            "ok": False,
            "provider": str(provider or "").strip(),
            "base_url": str(base_url or "").strip(),
            "models": [],
            "error": "invalid_url",
            "message": str(exc),
        }

    models: list[str] = []
    try:
        models = list_online_models(base, api_key, timeout=timeout, opener=opener)
    except LLMUnavailableError as exc:
        return {
            "ok": False,
            "provider": str(provider or "").strip(),
            "base_url": base,
            "models": [],
            "error": "unreachable",
            "message": str(exc),
        }
    except LLMError as exc:
        # Some compatible servers do not implement /models.  Fall back to a
        # tiny generation call when the user already selected a model.
        if str(model or "").strip():
            try:
                ping_online_model(
                    base,
                    api_key,
                    model,
                    timeout=max(timeout, DEFAULT_ONLINE_TIMEOUT),
                    opener=opener,
                )
                return {
                    "ok": True,
                    "provider": str(provider or "").strip(),
                    "base_url": base,
                    "models": [str(model).strip()],
                    "error": "",
                    "message": "Connected (generation check succeeded).",
                }
            except (LLMError, LLMUnavailableError, OnlineConfigError, ValueError) as ping_exc:
                return {
                    "ok": False,
                    "provider": str(provider or "").strip(),
                    "base_url": base,
                    "models": [],
                    "error": "connection_failed",
                    "message": str(ping_exc),
                }
        return {
            "ok": False,
            "provider": str(provider or "").strip(),
            "base_url": base,
            "models": [],
            "error": "connection_failed",
            "message": str(exc),
        }

    selected = str(model or "").strip()
    return {
        "ok": True,
        "provider": str(provider or "").strip(),
        "base_url": base,
        "models": models,
        "selected_model": selected,
        "model_available": (not selected) or (not models) or selected in models,
        "error": "",
        "message": "Connected.",
    }


def _content_from_json(payload: Any, api_key: str = "") -> str:
    if not isinstance(payload, dict):
        return ""
    error = payload.get("error")
    if error:
        if isinstance(error, dict):
            message = error.get("message") or error.get("code") or "provider error"
        else:
            message = str(error)
        raise LLMError(f"Online LLM error: {_scrub(str(message), api_key)}")
    choices = payload.get("choices") or []
    if not choices or not isinstance(choices[0], dict):
        return ""
    choice = choices[0]
    message = choice.get("message")
    if isinstance(message, dict) and message.get("content"):
        return str(message["content"])
    delta = choice.get("delta")
    if isinstance(delta, dict) and delta.get("content"):
        return str(delta["content"])
    if choice.get("text"):
        return str(choice["text"])
    return ""


class OpenAICompatibleBackend(LLMBackend):
    """Streaming chat backend for OpenAI-compatible HTTP endpoints."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str = "",
        provider: str = "",
        context_size: int = DEFAULT_CONTEXT_SIZE,
        timeout: float = DEFAULT_ONLINE_TIMEOUT,
        default_options: GenerationOptions | None = None,
        opener: Callable[..., Any] | None = None,
    ) -> None:
        if not str(model or "").strip():
            raise OnlineConfigError("An online model must be selected")
        if int(context_size) < 128:
            raise ValueError("context_size must be at least 128 tokens")
        self.base_url = normalize_base_url(base_url)
        self.endpoint = chat_completions_url(self.base_url)
        self.model = str(model).strip()
        self.provider = str(provider or "").strip() or "Online"
        self._api_key = str(api_key or "").strip()
        self._context_size = int(context_size)
        self.timeout = max(1.0, float(timeout))
        self.default_options = default_options or GenerationOptions()
        self._opener = opener or urllib.request.urlopen

    @property
    def model_name(self) -> str:
        return self.model

    @property
    def context_size(self) -> int:
        return self._context_size

    @property
    def device(self) -> str:
        return "online"

    @property
    def has_api_key(self) -> bool:
        return bool(self._api_key)

    def count_tokens(self, text: str) -> int:
        from apps.llm.base import estimate_tokens

        return estimate_tokens(text)

    def context_usage(
        self,
        messages: Sequence[ChatMessage | dict[str, Any]],
        *,
        options: GenerationOptions | None = None,
    ) -> dict[str, int]:
        opts = options or self.default_options
        prompt_tokens = estimate_message_tokens(messages)
        return {
            "prompt_tokens": prompt_tokens,
            "max_tokens": opts.max_tokens,
            "context_size": self._context_size,
            "available_tokens": max(0, self._context_size - prompt_tokens),
        }

    def _payload(
        self,
        messages: Sequence[ChatMessage],
        options: GenerationOptions,
    ) -> dict[str, Any]:
        stop = [item for item in options.stop if item and not str(item).startswith("<|")]
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [message.as_dict() for message in messages],
            "stream": True,
            "temperature": float(options.temperature),
            "top_p": float(options.top_p),
            "max_tokens": int(options.max_tokens),
        }
        if stop:
            payload["stop"] = stop
        if int(options.seed) >= 0:
            payload["seed"] = int(options.seed)
        return payload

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

        if estimate_message_tokens(normalized) + opts.max_tokens > self._context_size:
            raise LLMContextOverflowError(
                estimate_message_tokens(normalized) + opts.max_tokens,
                self._context_size,
            )

        request = urllib.request.Request(
            self.endpoint,
            data=json.dumps(self._payload(normalized, opts), ensure_ascii=False).encode("utf-8"),
            headers={
                **_headers(self._api_key, accept="text/event-stream"),
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            response = self._opener(request, timeout=self.timeout)
        except urllib.error.HTTPError as exc:
            detail = _provider_error(exc, self._api_key)
            logger.warning(
                "Online LLM HTTP error %s from provider %s",
                getattr(exc, "code", "?"),
                self.provider,
            )
            raise LLMError(
                f"Online LLM request failed (HTTP {getattr(exc, 'code', '?')}): {detail}"
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            detail = _network_error(exc, api_key=self._api_key)
            logger.warning("Online LLM connection failed for provider %s", self.provider)
            raise LLMUnavailableError(
                f"Could not reach online LLM provider {self.provider}: {detail}"
            ) from exc

        try:
            content_type = ""
            headers = getattr(response, "headers", None)
            if headers is not None and hasattr(headers, "get"):
                content_type = str(headers.get("Content-Type") or "").lower()
            if "application/json" in content_type and "event-stream" not in content_type:
                raw = response.read()
                try:
                    payload = json.loads(raw.decode("utf-8", errors="replace"))
                except ValueError as exc:
                    raise LLMError("Online LLM returned invalid JSON") from exc
                content = _content_from_json(payload, self._api_key)
                if content and (cancellation is None or not cancellation.is_cancelled):
                    yield content
                return

            for raw_line in response:
                if cancellation is not None and cancellation.is_cancelled:
                    break
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line or line.startswith(":"):
                    continue
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    payload = json.loads(data)
                except ValueError:
                    continue
                content = _content_from_json(payload, self._api_key)
                if content:
                    yield content
        except GeneratorExit:
            raise
        except LLMError:
            raise
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            detail = _network_error(exc, api_key=self._api_key)
            raise LLMUnavailableError(f"Online LLM stream interrupted: {detail}") from exc
        finally:
            close = getattr(response, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:  # noqa: BLE001 - best effort
                    pass


def online_config_from_settings(settings_obj) -> dict[str, Any]:
    """Read sanitized online-provider configuration from Django settings."""

    return {
        "enabled": bool(getattr(settings_obj, "ONLINE_LLM_ENABLED", False)),
        "provider": str(getattr(settings_obj, "ONLINE_LLM_PROVIDER", "") or "").strip(),
        "base_url": str(getattr(settings_obj, "ONLINE_LLM_BASE_URL", "") or "").strip(),
        "api_key": str(getattr(settings_obj, "ONLINE_LLM_API_KEY", "") or "").strip(),
        "model": str(getattr(settings_obj, "ONLINE_LLM_MODEL", "") or "").strip(),
        "timeout": float(
            getattr(settings_obj, "ONLINE_LLM_TIMEOUT", DEFAULT_ONLINE_TIMEOUT)
            or DEFAULT_ONLINE_TIMEOUT
        ),
        "context_size": int(
            getattr(settings_obj, "LLM_CONTEXT_SIZE", DEFAULT_CONTEXT_SIZE) or DEFAULT_CONTEXT_SIZE
        ),
    }


def validate_online_config(config: dict[str, Any]) -> tuple[bool, str]:
    """Return ``(ready, reason)`` for the configured online provider."""

    try:
        normalize_base_url(config.get("base_url"))
    except OnlineConfigError as exc:
        return False, str(exc)
    if not str(config.get("model") or "").strip():
        return False, "No online model is selected"
    return True, ""


__all__ = [
    "DEFAULT_MODELS_TIMEOUT",
    "DEFAULT_ONLINE_TIMEOUT",
    "OnlineConfigError",
    "OpenAICompatibleBackend",
    "chat_completions_url",
    "list_online_models",
    "models_url",
    "normalize_base_url",
    "online_config_from_settings",
    "ping_online_model",
    "test_online_connection",
    "validate_online_config",
]
