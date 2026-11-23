"""Content-addressed cache for OCR results.

OCR is the slowest part of ingestion, so results are cached by a hash of the
rendered image bytes plus the recognition parameters.  The cache stores plain
JSON (no pickle) and writes atomically, which keeps it safe to share between a
crashed worker and the next run.  Cache files are disposable: deleting the
directory only costs time, never correctness.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any

from django.conf import settings

logger = logging.getLogger(__name__)

CACHE_VERSION = "1"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def cache_key(
    image_bytes: bytes,
    *,
    languages: str,
    psm: int,
    preprocess_version: str = CACHE_VERSION,
) -> str:
    digest = hashlib.sha256()
    digest.update(preprocess_version.encode("utf-8"))
    digest.update(b"\x00")
    digest.update(languages.encode("utf-8"))
    digest.update(b"\x00")
    digest.update(str(psm).encode("ascii"))
    digest.update(b"\x00")
    digest.update(image_bytes)
    return digest.hexdigest()


class OCRCache:
    """Small JSON cache with atomic writes and corruption tolerance."""

    def __init__(self, directory: str | Path | None = None, *, enabled: bool = True) -> None:
        self.directory = Path(directory or getattr(settings, "OCR_CACHE_DIR", "data/ocr_cache"))
        self.enabled = enabled

    def _path(self, key: str) -> Path:
        return self.directory / key[:2] / f"{key}.json"

    def get(self, key: str) -> dict[str, Any] | None:
        if not self.enabled:
            return None
        path = self._path(key)
        try:
            with path.open("r", encoding="utf-8") as handle:
                payload = json.load(handle)
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            logger.warning("Discarding unreadable OCR cache entry %s", path)
            path.unlink(missing_ok=True)
            return None
        if not isinstance(payload, dict) or payload.get("version") != CACHE_VERSION:
            return None
        return payload

    def set(self, key: str, payload: dict[str, Any]) -> None:
        if not self.enabled:
            return
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        record = {**payload, "version": CACHE_VERSION}
        descriptor, temp_name = tempfile.mkstemp(
            prefix=f".{key[:8]}-", suffix=".tmp", dir=path.parent
        )
        temp_path = Path(temp_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(record, handle, ensure_ascii=False, separators=(",", ":"))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_path, path)
        except Exception:
            temp_path.unlink(missing_ok=True)
            logger.exception("Could not write OCR cache entry %s", path)

    def clear(self) -> int:
        if not self.directory.is_dir():
            return 0
        removed = 0
        for path in self.directory.rglob("*.json"):
            try:
                path.unlink()
                removed += 1
            except OSError:  # pragma: no cover - permission problems
                logger.warning("Could not remove OCR cache entry %s", path)
        return removed


def raster_key(content_hash: str, page_number: int, *, dpi: int, colorspace: str = "gray") -> str:
    """Stable key for a rendered PDF page or other rasterised source."""

    digest = hashlib.sha256()
    digest.update(str(content_hash).encode("utf-8"))
    digest.update(b"\x00")
    digest.update(str(int(page_number)).encode("ascii"))
    digest.update(b"\x00")
    digest.update(str(int(dpi)).encode("ascii"))
    digest.update(b"\x00")
    digest.update(colorspace.encode("ascii"))
    return digest.hexdigest()


class RasterCache:
    """Content-addressed PNG cache for rasterised PDF pages.

    Re-rendering a 300 DPI page is relatively cheap compared with OCR, but it is
    still wasteful when a job is retried.  Caching the rendered PNG also keeps
    OCR input byte-identical across runs, which makes the OCR cache hit rate
    high and keeps evaluation reproducible.
    """

    def __init__(self, directory: str | Path | None = None, *, enabled: bool = True) -> None:
        base = Path(getattr(settings, "OCR_CACHE_DIR", "data/ocr_cache"))
        self.directory = Path(directory) if directory is not None else base / "rasters"
        self.enabled = enabled

    def _path(self, key: str) -> Path:
        return self.directory / key[:2] / f"{key}.png"

    def get(self, key: str) -> bytes | None:
        if not self.enabled:
            return None
        path = self._path(key)
        try:
            return path.read_bytes()
        except FileNotFoundError:
            return None
        except OSError:
            logger.warning("Could not read raster cache entry %s", path)
            return None

    def set(self, key: str, png_bytes: bytes) -> None:
        if not self.enabled or not png_bytes:
            return
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temp_name = tempfile.mkstemp(
            prefix=f".{key[:8]}-", suffix=".tmp", dir=path.parent
        )
        temp_path = Path(temp_name)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(png_bytes)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_path, path)
        except Exception:
            temp_path.unlink(missing_ok=True)
            logger.exception("Could not write raster cache entry %s", path)

    def clear(self) -> int:
        if not self.directory.is_dir():
            return 0
        removed = 0
        for path in self.directory.rglob("*.png"):
            try:
                path.unlink()
                removed += 1
            except OSError:  # pragma: no cover
                logger.warning("Could not remove raster cache entry %s", path)
        return removed
