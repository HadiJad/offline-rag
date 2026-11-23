"""Content-addressed extraction cache.

Extraction (especially OCR) is expensive, but it is also deterministic for a
given file and option set.  The full block list is stored as JSON keyed by the
content hash plus an options fingerprint.  This makes retries and later
chunking runs cheap and gives the ingestion pipeline a resumable boundary
without stuffing large block payloads into SQLite.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from django.conf import settings

from apps.ingestion.extractors.base import EXTRACTION_VERSION, ExtractionOptions
from apps.ingestion.types import ExtractionResult

logger = logging.getLogger(__name__)


def extraction_key(content_hash: str, options: ExtractionOptions) -> str:
    digest = hashlib.sha256()
    digest.update(EXTRACTION_VERSION.encode("utf-8"))
    digest.update(b"\x00")
    digest.update(str(content_hash).encode("utf-8"))
    digest.update(b"\x00")
    digest.update(options.fingerprint().encode("ascii"))
    return digest.hexdigest()


class ExtractionStore:
    """Small JSON store with atomic writes and corruption tolerance."""

    def __init__(self, directory: str | Path | None = None, *, enabled: bool = True) -> None:
        default = Path(getattr(settings, "EXTRACTION_STORE_DIR", Path(settings.INDEX_DIR) / "extracted"))
        self.directory = Path(directory) if directory is not None else default
        self.enabled = enabled

    def _path(self, key: str) -> Path:
        return self.directory / key[:2] / f"{key}.json"

    def load(
        self, content_hash: str, options: ExtractionOptions
    ) -> ExtractionResult | None:
        if not self.enabled or not content_hash:
            return None
        key = extraction_key(content_hash, options)
        path = self._path(key)
        try:
            with path.open("r", encoding="utf-8") as handle:
                payload = json.load(handle)
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            logger.warning("Discarding unreadable extraction cache entry %s", path)
            path.unlink(missing_ok=True)
            return None
        if not isinstance(payload, dict):
            return None
        if payload.get("version") != EXTRACTION_VERSION:
            return None
        if payload.get("options_fingerprint") != options.fingerprint():
            return None
        result_payload = payload.get("result")
        if not isinstance(result_payload, dict):
            return None
        try:
            result = ExtractionResult.from_dict(result_payload)
        except (TypeError, ValueError, KeyError):
            logger.warning("Discarding malformed extraction cache entry %s", path)
            path.unlink(missing_ok=True)
            return None
        result.metadata["cached"] = True
        return result

    def save(
        self, content_hash: str, options: ExtractionOptions, result: ExtractionResult
    ) -> Path | None:
        if not self.enabled or not content_hash:
            return None
        key = extraction_key(content_hash, options)
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload: dict[str, Any] = {
            "version": EXTRACTION_VERSION,
            "content_hash": content_hash,
            "options_fingerprint": options.fingerprint(),
            "created_at": datetime.now(timezone.utc).isoformat(),
            "result": result.to_dict(),
        }
        descriptor, temp_name = tempfile.mkstemp(
            prefix=f".{key[:8]}-", suffix=".tmp", dir=path.parent
        )
        temp_path = Path(temp_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_path, path)
            return path
        except Exception:
            temp_path.unlink(missing_ok=True)
            logger.exception("Could not write extraction cache entry %s", path)
            return None

    def clear(self) -> int:
        if not self.directory.is_dir():
            return 0
        removed = 0
        for path in self.directory.rglob("*.json"):
            try:
                path.unlink()
                removed += 1
            except OSError:  # pragma: no cover
                logger.warning("Could not remove extraction cache entry %s", path)
        return removed
