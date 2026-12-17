"""Model profiles and local GGUF resolution.

The application never downloads a model.  ``scripts/download_models.sh`` (M11)
places files under ``MODELS_DIR/llm`` and this module resolves which file a
profile means:

1. an explicit per-profile path (``LLM_MODEL_PATH_SMALL`` …) or the global
   ``LLM_MODEL_PATH`` override;
2. the canonical filename for the profile;
3. otherwise a deterministic scan of the model directory for a ``.gguf`` whose
   name identifies the profile size, ``instruct`` and ``q4_k_m``.

A URL or any path with a scheme is rejected.  Files are validated by extension,
size and the GGUF magic header before the runtime ever sees them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings

PROFILES = ("small", "medium", "large")

# Qwen2.5-Instruct GGUF, Apache-2.0. Lower-case names match the official
# Hugging Face repositories.
PROFILE_FILENAMES = {
    "small": "qwen2.5-3b-instruct-q4_k_m.gguf",
    "medium": "qwen2.5-7b-instruct-q4_k_m.gguf",
    "large": "qwen2.5-14b-instruct-q4_k_m.gguf",
}
PROFILE_SIZE_TOKENS = {"small": "3B", "medium": "7B", "large": "14B"}
PROFILE_APPROX_BYTES = {
    "small": 2_100_000_000,
    "medium": 4_800_000_000,
    "large": 9_200_000_000,
}
GGUF_MAGIC = b"GGUF"
MIN_GGUF_BYTES = 1024


class ModelProfileError(ValueError):
    """An unknown profile or an invalid (non-local) model path."""


@dataclass(frozen=True)
class ModelInfo:
    """Resolution result; ``available`` is true only for a readable GGUF file."""

    profile: str
    path: Path | None
    expected_filename: str
    exists: bool = False
    size_bytes: int = 0
    gguf_version: int = 0
    reason: str = ""
    source: str = ""

    @property
    def available(self) -> bool:
        return self.path is not None and self.exists and not self.reason

    @property
    def model_name(self) -> str:
        return self.path.stem if self.path is not None else ""

    def as_dict(self) -> dict:
        return {
            "profile": self.profile,
            "path": str(self.path) if self.path is not None else "",
            "expected_filename": self.expected_filename,
            "exists": self.exists,
            "size_bytes": self.size_bytes,
            "gguf_version": self.gguf_version,
            "available": self.available,
            "reason": self.reason,
            "source": self.source,
        }


def _setting(name: str, default):
    return getattr(settings, name, default)


def _base_dir() -> Path:
    return Path(str(_setting("BASE_DIR", Path.cwd())))


def local_path(value: str | Path, *, base_dir: Path | None = None) -> Path:
    """Expand a configured path and resolve relative values against BASE_DIR."""

    raw = str(value).strip()
    if "://" in raw or raw.startswith(("http:", "https:", "hf:", "s3:")):
        raise ModelProfileError(
            "Model paths must be local files; URLs are not supported in offline mode"
        )
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = (base_dir or _base_dir()) / path
    return path


def model_directory(model_dir: str | Path | None = None) -> Path:
    if model_dir is not None:
        return local_path(model_dir)
    configured = _setting("LLM_MODEL_DIR", "")
    if configured:
        return local_path(configured)
    models_dir = Path(str(_setting("MODELS_DIR", _base_dir() / "models"))).expanduser()
    return models_dir / "llm"


def normalize_profile(profile: str | None = None) -> str:
    selected = str(profile if profile is not None else _setting("LLM_PROFILE", "small"))
    selected = selected.strip().lower()
    if selected not in PROFILES:
        raise ModelProfileError(
            f"Unknown LLM profile {selected!r}; expected one of {', '.join(PROFILES)}"
        )
    return selected


def inspect_gguf(path: Path) -> tuple[bool, int, str]:
    """Return ``(magic_ok, version, reason)`` without loading the model."""

    try:
        size = path.stat().st_size
    except OSError as exc:
        return False, 0, f"Model file is not readable: {exc}"
    if not path.is_file():
        return False, 0, "Model path is not a regular file"
    if size < MIN_GGUF_BYTES:
        return False, 0, f"Model file is too small to be GGUF ({size} bytes)"
    try:
        with path.open("rb") as handle:
            header = handle.read(8)
    except OSError as exc:
        return False, 0, f"Model file is not readable: {exc}"
    if header[:4] != GGUF_MAGIC:
        return False, 0, "Model file does not start with the GGUF magic header"
    version = int.from_bytes(header[4:8], "little") if len(header) >= 8 else 0
    return True, version, ""


def _profile_tokens(profile: str) -> tuple[str, ...]:
    return (profile, PROFILE_SIZE_TOKENS[profile].lower())


def _discover(directory: Path, profile: str) -> Path | None:
    if not directory.is_dir():
        return None
    size_token = PROFILE_SIZE_TOKENS[profile].lower()
    pattern = re.compile(rf"(?<![0-9]){re.escape(size_token)}(?![0-9])")
    matches: list[Path] = []
    for candidate in sorted(directory.rglob("*.gguf")):
        lowered = candidate.name.lower()
        if not pattern.search(lowered):
            continue
        if "instruct" not in lowered and "chat" not in lowered:
            continue
        matches.append(candidate)
    if not matches:
        return None
    quantized = [path for path in matches if "q4_k_m" in path.name.lower()]
    return (quantized or matches)[0]


def _profile_override(profile: str) -> str:
    return str(_setting(f"LLM_MODEL_PATH_{profile.upper()}", "") or "").strip()


def discover_local_models(model_dir: str | Path | None = None) -> list[dict]:
    """List local GGUF files under the model directory for the model picker."""

    directory = model_directory(model_dir)
    if not directory.is_dir():
        return []
    base = directory.resolve()
    found: list[dict] = []
    for candidate in sorted(directory.rglob("*.gguf")):
        try:
            resolved = candidate.resolve()
            relative = resolved.relative_to(base).as_posix()
        except (OSError, ValueError):
            continue
        magic_ok, version, reason = inspect_gguf(resolved)
        try:
            size_bytes = resolved.stat().st_size
        except OSError:
            size_bytes = 0
        found.append(
            {
                "name": candidate.name,
                "relative_path": relative,
                "size_bytes": size_bytes,
                "size_label": human_size(size_bytes),
                "available": magic_ok,
                "gguf_version": version,
                "reason": reason,
            }
        )
    return found


def resolve_local_model_choice(
    name: str,
    model_dir: str | Path | None = None,
) -> ModelInfo | None:
    """Resolve a model-picker relative path safely under the model directory."""

    raw = str(name or "").strip().replace("\\", "/")
    if not raw or raw.startswith("/") or ".." in raw.split("/"):
        return None
    directory = model_directory(model_dir)
    if not directory.is_dir():
        return None
    base = directory.resolve()
    candidate = (directory / raw).resolve()
    try:
        candidate.relative_to(base)
    except ValueError:
        return None
    if not candidate.is_file() or candidate.suffix.lower() != ".gguf":
        return None
    return _inspect("selected", candidate, candidate.name, source="selected")


def resolve_model_file(
    profile: str | None = None,
    *,
    explicit_path: str | Path | None = None,
    model_dir: str | Path | None = None,
) -> ModelInfo:
    """Resolve a profile to a validated local GGUF file."""

    selected = normalize_profile(profile)
    directory = model_directory(model_dir)
    expected = PROFILE_FILENAMES[selected]

    if explicit_path is not None:
        # An explicit path (even an empty string) disables environment and
        # Settings overrides; callers use this for strict profile resolution.
        explicit = str(explicit_path).strip()
        if explicit:
            try:
                candidate = local_path(explicit)
            except ModelProfileError as exc:
                return ModelInfo(selected, None, expected, reason=str(exc), source="override")
            return _inspect(selected, candidate, expected, source="override")
    else:
        # An explicit choice from the Settings model picker overrides the
        # environment profile path, so the user can switch models from the UI.
        selected_local = str(_setting("LLM_LOCAL_MODEL", "") or "").strip()
        if selected_local:
            chosen = resolve_local_model_choice(selected_local, directory)
            if chosen is None:
                return ModelInfo(
                    selected,
                    None,
                    expected,
                    reason=f"Selected local model is not available: {selected_local}",
                    source="selected",
                )
            return ModelInfo(
                selected,
                chosen.path,
                expected,
                exists=chosen.exists,
                size_bytes=chosen.size_bytes,
                gguf_version=chosen.gguf_version,
                reason=chosen.reason,
                source="selected",
            )

        override = _profile_override(selected) or str(_setting("LLM_MODEL_PATH", "")).strip()
        if override:
            try:
                candidate = local_path(override)
            except ModelProfileError as exc:
                return ModelInfo(selected, None, expected, reason=str(exc), source="override")
            return _inspect(selected, candidate, expected, source="override")

    canonical = directory / expected
    if canonical.exists():
        return _inspect(selected, canonical, expected, source="profile")

    discovered = _discover(directory, selected)
    if discovered is not None:
        return _inspect(selected, discovered, expected, source="discovered")

    if not directory.is_dir():
        reason = f"Model directory not found: {directory}"
    else:
        reason = (
            f"No GGUF model for profile {selected!r} in {directory} "
            f"(expected {expected}). Run scripts/download_models.sh or copy the "
            "file manually."
        )
    return ModelInfo(selected, None, expected, reason=reason, source="missing")


def _inspect(profile: str, path: Path, expected: str, *, source: str) -> ModelInfo:
    if not path.exists():
        return ModelInfo(
            profile,
            path,
            expected,
            reason=f"Model file not found: {path}",
            source=source,
        )
    try:
        size = path.stat().st_size
    except OSError as exc:
        return ModelInfo(
            profile, path, expected, reason=f"Model file is not readable: {exc}", source=source
        )
    magic_ok, version, reason = inspect_gguf(path)
    return ModelInfo(
        profile,
        path,
        expected,
        exists=magic_ok,
        size_bytes=size,
        gguf_version=version,
        reason=reason,
        source=source,
    )


def human_size(size_bytes: int) -> str:
    value = float(max(0, int(size_bytes)))
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024.0 or unit == "TiB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024.0
    return f"{value:.1f} TiB"


__all__ = [
    "GGUF_MAGIC",
    "MIN_GGUF_BYTES",
    "PROFILES",
    "PROFILE_APPROX_BYTES",
    "PROFILE_FILENAMES",
    "PROFILE_SIZE_TOKENS",
    "ModelInfo",
    "ModelProfileError",
    "discover_local_models",
    "human_size",
    "inspect_gguf",
    "local_path",
    "model_directory",
    "normalize_profile",
    "resolve_local_model_choice",
    "resolve_model_file",
]
