"""LLM factory, process cache and readiness snapshot (M8)."""

from __future__ import annotations

import json
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, override_settings
from django.urls import reverse

from apps.llm import registry
from apps.llm.base import LLMUnavailableError
from apps.llm.profiles import PROFILE_FILENAMES
from apps.llm.registry import (
    describe_status,
    get_llm_backend,
    llm_status,
    public_llm_status,
    reset_llm_backend,
    resolve_llm_backend,
)


def make_model(tmp_path, profile: str = "small"):
    path = tmp_path / "llm" / PROFILE_FILENAMES[profile]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"GGUF" + (3).to_bytes(4, "little") + b"\0" * 2048)
    return path


def settings_for(tmp_path, **overrides):
    values = {
        "LLM_MODEL_DIR": str(tmp_path / "llm"),
        "LLM_PROFILE": "small",
        "LLM_BACKEND": "llama_cpp",
        "LLM_MODEL_PATH": "",
        "LLM_MODEL_PATH_SMALL": "",
        "LLM_MODEL_PATH_MEDIUM": "",
        "LLM_MODEL_PATH_LARGE": "",
        "LLM_CONTEXT_SIZE": 4096,
        "LLM_THREADS": 2,
        "LLM_GPU_LAYERS": 0,
        "LLM_MAX_TOKENS": 64,
        "LLM_TEMPERATURE": "0.0",
        "LLM_TOP_P": 0.95,
        "LLM_REPEAT_PENALTY": 1.05,
        "LLM_SEED": -1,
        "LLM_BATCH_SIZE": 512,
        "LLM_CHAT_FORMAT": "auto",
        "LLM_STOP_SEQUENCES": ["<|im_end|>"],
        "LLM_VERBOSE": False,
    }
    values.update(overrides)
    return override_settings(**values)


@pytest.fixture(autouse=True)
def isolated_backend_cache():
    reset_llm_backend()
    yield
    reset_llm_backend()


def test_status_reports_missing_model_without_loading(tmp_path, monkeypatch):
    monkeypatch.setattr(registry, "package_available", lambda: True)
    with settings_for(tmp_path):
        status = llm_status()
    assert status.available is False
    assert "Model directory not found" in status.reason
    assert status.profile == "small"
    assert status.model_path == ""
    assert status.package_available is True
    assert "unavailable" in describe_status(status)


def test_status_reports_missing_runtime_and_model(tmp_path, monkeypatch):
    path = make_model(tmp_path)
    monkeypatch.setattr(registry, "package_available", lambda: False)
    with settings_for(tmp_path):
        status = llm_status()
    assert status.available is False
    assert "llama-cpp-python is not installed" in status.reason
    assert status.model_size_bytes == path.stat().st_size
    assert status.model_name == path.stem


def test_status_reports_ready_local_model(tmp_path, monkeypatch):
    path = make_model(tmp_path)
    monkeypatch.setattr(registry, "package_available", lambda: True)
    with settings_for(tmp_path, LLM_GPU_LAYERS=8):
        status = llm_status()
        public = public_llm_status()
    assert status.available is True
    assert status.reason == ""
    assert status.device == "gpu"
    assert status.gpu_layers == 8
    assert "LLM ready" in describe_status(status)
    assert "model_path" not in public
    assert public["available"] is True
    assert public["model_name"] == path.stem


def test_disabled_and_unsupported_backends_are_explicit(tmp_path, monkeypatch):
    make_model(tmp_path)
    monkeypatch.setattr(registry, "package_available", lambda: True)
    with settings_for(tmp_path, LLM_BACKEND="disabled"):
        disabled = llm_status()
        with pytest.raises(LLMUnavailableError, match="disabled"):
            resolve_llm_backend()
    assert disabled.available is False
    assert "disabled" in disabled.reason

    with settings_for(tmp_path, LLM_BACKEND="transformers"):
        unsupported = llm_status()
        with pytest.raises(ValueError, match="Unsupported"):
            resolve_llm_backend()
    assert unsupported.available is False
    assert "Unsupported" in unsupported.reason


def test_resolve_builds_lazy_backend_with_settings(tmp_path, monkeypatch):
    path = make_model(tmp_path)
    monkeypatch.setattr(registry, "package_available", lambda: True)
    with settings_for(tmp_path, LLM_THREADS=5, LLM_CONTEXT_SIZE=2048):
        backend = resolve_llm_backend()
    assert backend.model_path == str(path)
    assert backend.context_size == 2048
    assert backend.threads == 5
    assert backend.is_loaded is False
    assert backend.default_options.temperature == 0.0
    assert backend.default_options.max_tokens == 64
    backend.close()


def test_resolve_without_runtime_raises_actionable_error(tmp_path, monkeypatch):
    make_model(tmp_path)
    monkeypatch.setattr(registry, "package_available", lambda: False)
    with settings_for(tmp_path), pytest.raises(LLMUnavailableError, match="requirements-llm"):
        resolve_llm_backend()


def test_backend_cache_reuses_and_resets(tmp_path, monkeypatch):
    make_model(tmp_path)
    monkeypatch.setattr(registry, "package_available", lambda: True)
    with settings_for(tmp_path):
        first = get_llm_backend()
        second = get_llm_backend()
        assert first is second
        reset_llm_backend()
        third = get_llm_backend()
        assert third is not first
    third.close()


def test_health_endpoint_exposes_sanitized_llm_status(tmp_path, monkeypatch):
    monkeypatch.setattr(registry, "package_available", lambda: False)
    with settings_for(tmp_path):
        response = Client().get(reverse("ui:health"))
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    llm = payload["llm"]
    assert isinstance(llm["available"], bool)
    assert llm["profile"] == "small"
    assert "model_path" not in llm
    assert "reason" in llm


def test_llm_status_command_reports_json_and_fails_when_missing(tmp_path, monkeypatch):
    path = make_model(tmp_path)
    monkeypatch.setattr(registry, "package_available", lambda: True)
    stdout = StringIO()
    with settings_for(tmp_path):
        call_command("llm_status", "--json", stdout=stdout)
    payload = json.loads(stdout.getvalue())
    assert payload["available"] is True
    assert payload["model_name"] == path.stem
    assert payload["model_size_bytes"] == path.stat().st_size

    with settings_for(tmp_path, LLM_MODEL_DIR=str(tmp_path / "absent")):
        with pytest.raises(CommandError, match="not ready"):
            call_command("llm_status", stdout=StringIO())

