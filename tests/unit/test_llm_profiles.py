"""GGUF profile resolution and local-file validation (M8)."""

from __future__ import annotations

import pytest
from django.test import override_settings

from apps.llm.profiles import (
    PROFILE_FILENAMES,
    ModelProfileError,
    human_size,
    inspect_gguf,
    normalize_profile,
    resolve_model_file,
)


def make_gguf(path, *, magic: bytes = b"GGUF", version: int = 3, size: int = 2048):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(magic + version.to_bytes(4, "little") + b"\0" * size)
    return path


def test_canonical_profile_file_is_resolved_and_validated(tmp_path):
    model_dir = tmp_path / "llm"
    path = make_gguf(model_dir / PROFILE_FILENAMES["small"])
    info = resolve_model_file("small", explicit_path="", model_dir=model_dir)
    assert info.available is True
    assert info.path == path
    assert info.source == "profile"
    assert info.gguf_version == 3
    assert info.size_bytes == path.stat().st_size
    assert info.as_dict()["available"] is True
    assert inspect_gguf(path) == (True, 3, "")


def test_missing_directory_and_unknown_profile_are_explicit(tmp_path):
    info = resolve_model_file("medium", explicit_path="", model_dir=tmp_path / "absent")
    assert info.available is False
    assert "Model directory not found" in info.reason
    assert info.expected_filename == PROFILE_FILENAMES["medium"]

    with pytest.raises(ModelProfileError, match="Unknown LLM profile"):
        normalize_profile("huge")
    with pytest.raises(ModelProfileError):
        resolve_model_file("huge", explicit_path="", model_dir=tmp_path)


def test_explicit_url_is_rejected_and_never_treated_as_a_model(tmp_path):
    info = resolve_model_file(
        "small",
        explicit_path="https://example.invalid/model.gguf",
        model_dir=tmp_path,
    )
    assert info.available is False
    assert info.path is None
    assert "local files" in info.reason
    assert info.source == "override"


def test_explicit_local_path_and_missing_file(tmp_path):
    path = make_gguf(tmp_path / "custom.gguf")
    info = resolve_model_file("small", explicit_path=path, model_dir=tmp_path / "llm")
    assert info.available is True
    assert info.source == "override"

    missing = resolve_model_file(
        "small", explicit_path=tmp_path / "nope.gguf", model_dir=tmp_path / "llm"
    )
    assert missing.available is False
    assert "not found" in missing.reason


def test_discovery_prefers_profile_size_instruct_q4_and_rejects_other_sizes(tmp_path):
    model_dir = tmp_path / "llm"
    make_gguf(model_dir / "Qwen2.5-7B-Instruct-Q8_0.gguf")
    chosen = make_gguf(model_dir / "Qwen2.5-7B-Instruct-Q4_K_M.gguf")
    make_gguf(model_dir / "Qwen2.5-14B-Instruct-Q4_K_M.gguf")
    make_gguf(model_dir / "some-base-model.gguf")

    info = resolve_model_file("medium", explicit_path="", model_dir=model_dir)
    assert info.available is True
    assert info.path == chosen
    assert info.source == "discovered"

    small = resolve_model_file("small", explicit_path="", model_dir=model_dir)
    assert small.available is False
    assert "No GGUF model" in small.reason


def test_invalid_magic_and_tiny_file_are_unavailable(tmp_path):
    model_dir = tmp_path / "llm"
    bad = make_gguf(model_dir / PROFILE_FILENAMES["small"], magic=b"NOPE")
    info = resolve_model_file("small", explicit_path="", model_dir=model_dir)
    assert info.available is False
    assert "magic" in info.reason
    assert bad.exists()

    tiny = model_dir / PROFILE_FILENAMES["medium"]
    tiny.write_bytes(b"GGUF" + b"\0" * 20)
    tiny_info = resolve_model_file("medium", explicit_path="", model_dir=model_dir)
    assert tiny_info.available is False
    assert "too small" in tiny_info.reason


def test_settings_overrides_choose_a_profile_specific_file(tmp_path):
    path = make_gguf(tmp_path / "medium.gguf")
    with override_settings(
        LLM_MODEL_DIR=str(tmp_path / "empty"),
        LLM_MODEL_PATH="",
        LLM_MODEL_PATH_MEDIUM=str(path),
        LLM_MODEL_PATH_SMALL="",
    ):
        info = resolve_model_file("medium")
    assert info.available is True
    assert info.path == path
    assert info.source == "override"


def test_global_override_loses_to_explicit_argument(tmp_path):
    global_path = make_gguf(tmp_path / "global.gguf")
    argument_path = make_gguf(tmp_path / "argument.gguf")
    with override_settings(
        LLM_MODEL_DIR=str(tmp_path / "llm"),
        LLM_MODEL_PATH=str(global_path),
        LLM_MODEL_PATH_SMALL="",
    ):
        chosen = resolve_model_file("small", explicit_path=argument_path)
    assert chosen.path == argument_path


def test_human_size_is_readable():
    assert human_size(0) == "0 B"
    assert human_size(1536).startswith("1.5 KiB")
    assert human_size(2_000_000_000).endswith("GiB")
