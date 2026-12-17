"""Factory, process-wide model cache and readiness snapshot for the local LLM.

Loading a multi-gigabyte GGUF on every request is impossible, so one backend is
cached per process.  The cache key contains every setting that affects the
loaded model; changing a setting reloads on the next call.  Tests and tools that
need isolation call :func:`reset_llm_backend`.

``llm_status()`` never loads the model: it checks the runtime package, resolves
the local file and validates the GGUF header.  This is what the UI/health page
uses before generation is enabled.
"""

from __future__ import annotations

import hashlib
import importlib.util
import logging
import threading
from pathlib import Path

from django.conf import settings

from apps.llm.base import (
    DEFAULT_CONTEXT_SIZE,
    DEFAULT_MAX_TOKENS,
    GenerationOptions,
    LLMBackend,
    LLMStatus,
    LLMUnavailableError,
)
from apps.llm.llama_cpp_backend import LlamaCppBackend
from apps.llm.openai_compatible import (
    OnlineConfigError,
    OpenAICompatibleBackend,
    online_config_from_settings,
    validate_online_config,
)
from apps.llm.profiles import (
    ModelProfileError,
    human_size,
    normalize_profile,
    resolve_model_file,
)

logger = logging.getLogger(__name__)

ONLINE_BACKEND = "openai_compatible"
SUPPORTED_BACKENDS = frozenset({"llama_cpp", ONLINE_BACKEND})
DISABLED_BACKENDS = frozenset({"disabled", "none"})

_backend_lock = threading.RLock()
_cached_backend: LLMBackend | None = None
_cached_key: tuple | None = None


def _setting(name: str, default):
    return getattr(settings, name, default)


def _selected_backend(backend: str | None = None) -> str:
    if backend is None and bool(_setting("ONLINE_LLM_ENABLED", False)):
        return ONLINE_BACKEND
    value = str(backend if backend is not None else _setting("LLM_BACKEND", "llama_cpp"))
    return value.strip().lower()


def _online_status(selected_backend: str, raw_profile: str) -> LLMStatus:
    config = online_config_from_settings(settings)
    ready, reason = validate_online_config(config)
    return LLMStatus(
        backend=selected_backend,
        profile="online",
        model_path="",
        model_name=config["model"],
        model_size_bytes=0,
        context_size=int(config["context_size"]),
        available=ready,
        reason=reason,
        package_available=True,
        gpu_layers=0,
        device="online",
        provider=config["provider"],
        online=True,
    )


def package_available() -> bool:
    return importlib.util.find_spec("llama_cpp") is not None


def default_generation_options() -> GenerationOptions:
    """Grounding-friendly sampling defaults shared by QA and direct mode."""

    return GenerationOptions(
        max_tokens=int(_setting("LLM_MAX_TOKENS", DEFAULT_MAX_TOKENS)),
        temperature=float(_setting("LLM_TEMPERATURE", 0.0)),
        top_p=float(_setting("LLM_TOP_P", 0.95)),
        repeat_penalty=float(_setting("LLM_REPEAT_PENALTY", 1.05)),
        stop=tuple(_setting("LLM_STOP_SEQUENCES", ()) or ()),
        seed=int(_setting("LLM_SEED", -1)),
    )


# Backwards-compatible private alias used inside this module and by tests.
_default_options = default_generation_options


def llm_status(
    profile: str | None = None,
    *,
    backend: str | None = None,
    model_path: str | Path | None = None,
) -> LLMStatus:
    """Return a cheap readiness snapshot without importing/loading llama.cpp."""

    selected_backend = _selected_backend(backend)
    raw_profile = str(profile if profile is not None else _setting("LLM_PROFILE", "small"))
    if selected_backend == ONLINE_BACKEND:
        return _online_status(selected_backend, raw_profile)
    try:
        selected_profile = normalize_profile(raw_profile)
        info = resolve_model_file(selected_profile, explicit_path=model_path)
    except (ModelProfileError, ValueError) as exc:
        return LLMStatus(
            backend=selected_backend,
            profile=raw_profile,
            model_path=str(model_path or ""),
            model_name="",
            model_size_bytes=0,
            context_size=int(_setting("LLM_CONTEXT_SIZE", DEFAULT_CONTEXT_SIZE)),
            available=False,
            reason=str(exc),
            package_available=package_available(),
            gpu_layers=int(_setting("LLM_GPU_LAYERS", 0)),
            device="gpu" if int(_setting("LLM_GPU_LAYERS", 0)) > 0 else "cpu",
        )

    package_ok = package_available()
    reasons: list[str] = []
    if selected_backend in DISABLED_BACKENDS:
        reasons.append("LLM backend is disabled by configuration")
    elif selected_backend not in SUPPORTED_BACKENDS:
        reasons.append(
            f"Unsupported LLM backend {selected_backend!r}; expected llama_cpp"
        )
    if not info.available and info.reason:
        reasons.append(info.reason)
    if selected_backend == "llama_cpp" and not package_ok:
        reasons.append(
            "llama-cpp-python is not installed; install requirements-llm.txt"
        )
    gpu_layers = int(_setting("LLM_GPU_LAYERS", 0))
    return LLMStatus(
        backend=selected_backend,
        profile=selected_profile,
        model_path=str(info.path) if info.path is not None else "",
        model_name=info.model_name,
        model_size_bytes=info.size_bytes,
        context_size=int(_setting("LLM_CONTEXT_SIZE", DEFAULT_CONTEXT_SIZE)),
        available=not reasons,
        reason="; ".join(reasons),
        package_available=package_ok,
        gpu_layers=gpu_layers,
        device="gpu" if gpu_layers > 0 else "cpu",
    )


def describe_status(status: LLMStatus) -> str:
    """One-line log/CLI description (no secret data)."""

    if status.available:
        if status.online:
            return (
                f"LLM ready: online {status.provider or 'provider'} "
                f"{status.model_name} (context {status.context_size})"
            )
        return (
            f"LLM ready: {status.profile} {status.model_name} "
            f"({human_size(status.model_size_bytes)}, {status.device}, "
            f"context {status.context_size})"
        )
    return f"LLM unavailable ({status.profile}): {status.reason}"


def public_llm_status(
    profile: str | None = None,
    *,
    backend: str | None = None,
    model_path: str | Path | None = None,
) -> dict:
    """Sanitized status for health/UI JSON (never exposes local paths)."""

    status = llm_status(profile, backend=backend, model_path=model_path)
    return {
        "backend": status.backend,
        "profile": status.profile,
        "model_name": status.model_name,
        "model_size_bytes": status.model_size_bytes,
        "context_size": status.context_size,
        "available": status.available,
        "reason": status.reason,
        "package_available": status.package_available,
        "device": status.device,
        "provider": status.provider,
        "online": status.online,
    }


def resolve_llm_backend(
    *,
    profile: str | None = None,
    backend: str | None = None,
    model_path: str | Path | None = None,
    context_size: int | None = None,
    threads: int | None = None,
    gpu_layers: int | None = None,
    batch_size: int | None = None,
    chat_format: str | None = None,
    options: GenerationOptions | None = None,
) -> LLMBackend:
    """Build a backend instance; does not load the GGUF until first generation."""

    selected_backend = _selected_backend(backend)
    if selected_backend in DISABLED_BACKENDS:
        raise LLMUnavailableError("LLM backend is disabled by configuration")
    if selected_backend not in SUPPORTED_BACKENDS:
        raise ValueError(
            f"Unsupported LLM backend {selected_backend!r}; expected llama_cpp "
            f"or {ONLINE_BACKEND}"
        )
    if selected_backend == ONLINE_BACKEND:
        config = online_config_from_settings(settings)
        ready, reason = validate_online_config(config)
        if not ready:
            raise LLMUnavailableError(reason or "Online LLM provider is not configured")
        try:
            return OpenAICompatibleBackend(
                base_url=config["base_url"],
                model=config["model"],
                api_key=config["api_key"],
                provider=config["provider"],
                context_size=int(
                    context_size if context_size is not None else config["context_size"]
                ),
                timeout=float(config["timeout"]),
                default_options=options or _default_options(),
            )
        except (OnlineConfigError, ValueError) as exc:
            raise LLMUnavailableError(str(exc)) from exc
    selected_profile = normalize_profile(profile)
    info = resolve_model_file(selected_profile, explicit_path=model_path)
    if not info.available:
        raise LLMUnavailableError(info.reason or "Local GGUF model is not available")
    if not package_available():
        raise LLMUnavailableError(
            "llama-cpp-python is not installed; install requirements-llm.txt"
        )
    return LlamaCppBackend(
        info,
        context_size=int(
            context_size
            if context_size is not None
            else _setting("LLM_CONTEXT_SIZE", DEFAULT_CONTEXT_SIZE)
        ),
        threads=int(
            threads if threads is not None else _setting("LLM_THREADS", 2)
        ),
        gpu_layers=int(
            gpu_layers if gpu_layers is not None else _setting("LLM_GPU_LAYERS", 0)
        ),
        batch_size=int(
            batch_size if batch_size is not None else _setting("LLM_BATCH_SIZE", 512)
        ),
        chat_format=str(
            chat_format if chat_format is not None else _setting("LLM_CHAT_FORMAT", "auto")
        ),
        default_options=options or _default_options(),
        verbose=bool(_setting("LLM_VERBOSE", False)),
    )


def get_llm_backend(**kwargs) -> LLMBackend:
    """Return the cached process-wide backend, reloading when its key changes."""

    global _cached_backend, _cached_key
    selected_profile = normalize_profile(kwargs.get("profile"))
    online = online_config_from_settings(settings)
    api_key_hash = hashlib.sha256(online["api_key"].encode("utf-8")).hexdigest()
    key = (
        _selected_backend(kwargs.get("backend")),
        selected_profile,
        str(kwargs.get("model_path") or _setting("LLM_MODEL_PATH", "")),
        str(_setting("LLM_LOCAL_MODEL", "") or ""),
        int(kwargs.get("context_size") or _setting("LLM_CONTEXT_SIZE", DEFAULT_CONTEXT_SIZE)),
        int(kwargs.get("threads") or _setting("LLM_THREADS", 2)),
        int(kwargs.get("gpu_layers") if kwargs.get("gpu_layers") is not None else _setting("LLM_GPU_LAYERS", 0)),
        int(kwargs.get("batch_size") or _setting("LLM_BATCH_SIZE", 512)),
        str(kwargs.get("chat_format") or _setting("LLM_CHAT_FORMAT", "auto")),
        online["enabled"],
        online["provider"],
        online["base_url"],
        api_key_hash,
        online["model"],
        online["timeout"],
    )
    with _backend_lock:
        if _cached_backend is not None and _cached_key == key:
            return _cached_backend
        if _cached_backend is not None:
            _cached_backend.close()
            _cached_backend = None
            _cached_key = None
        backend_instance = resolve_llm_backend(**kwargs)
        _cached_backend = backend_instance
        _cached_key = key
        logger.info(
            "LLM backend configured: %s profile=%s path=%s",
            key[0],
            selected_profile,
            getattr(backend_instance, "model_path", ""),
        )
        return backend_instance


def reset_llm_backend() -> None:
    """Drop and close the cached backend (settings change/tests/shutdown)."""

    global _cached_backend, _cached_key
    with _backend_lock:
        if _cached_backend is not None:
            _cached_backend.close()
        _cached_backend = None
        _cached_key = None


__all__ = [
    "DISABLED_BACKENDS",
    "ONLINE_BACKEND",
    "SUPPORTED_BACKENDS",
    "describe_status",
    "default_generation_options",
    "get_llm_backend",
    "llm_status",
    "package_available",
    "public_llm_status",
    "reset_llm_backend",
    "resolve_llm_backend",
]
