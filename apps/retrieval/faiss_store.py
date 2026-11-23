"""Persistent FAISS index with database-id vectors.

Chunk vectors live in a normalized inner-product ``IndexFlatIP`` wrapped in an
``IndexIDMap`` so the FAISS id is exactly ``DocumentChunk.id``.  This makes
deletion deterministic (no positional shift) and avoids a second id→vector table.

Persistence touches two files (the index and a small JSON sidecar).  Writes are
serialized with an ``fcntl`` lock, written to temporary files in the same
directory, fsynced, and moved into place with ``os.replace``.  The sidecar stores
the dimension, model name, vector count and index size; a mismatched pair is
reported as corruption instead of silently searching the wrong space.
"""

from __future__ import annotations

import fcntl
import json
import logging
import os
import threading
import uuid
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime
from datetime import timezone as dt_timezone
from pathlib import Path

import faiss
import numpy as np
from django.conf import settings

logger = logging.getLogger(__name__)

FAISS_FORMAT_VERSION = 1


class FaissStoreError(RuntimeError):
    """Base class for persistent dense-index failures."""


class FaissIndexIntegrityError(FaissStoreError):
    """The FAISS file and its JSON sidecar disagree or are damaged."""


class FaissModelMismatchError(FaissStoreError):
    """The configured embedding model/dimension differs from the stored index."""


def _setting_path(name: str, default: str) -> Path:
    return Path(str(getattr(settings, name, default))).expanduser()


class FaissChunkStore:
    """Lazy, process-safe wrapper around one persistent FAISS index."""

    def __init__(
        self,
        path: str | Path | None = None,
        *,
        metadata_path: str | Path | None = None,
        lock_path: str | Path | None = None,
    ) -> None:
        default_path = _setting_path(
            "RETRIEVAL_FAISS_INDEX_PATH",
            str(Path(getattr(settings, "INDEX_DIR", "data/indexes")) / "faiss" / "chunks.faiss"),
        )
        self.path = Path(path) if path is not None else default_path
        self.metadata_path = (
            Path(metadata_path)
            if metadata_path is not None
            else Path(str(self.path) + ".meta.json")
        )
        self.lock_path = (
            Path(lock_path) if lock_path is not None else Path(str(self.path) + ".lock")
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.metadata_path.parent.mkdir(parents=True, exist_ok=True)
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        self._index: faiss.Index | None = None
        self._metadata: dict | None = None
        self._signature: tuple[int, int] | None = None
        self._thread_lock = threading.RLock()

    # ------------------------------------------------------------------
    # Locking / loading
    # ------------------------------------------------------------------
    @contextmanager
    def _locked(self) -> Iterator[None]:
        with self._thread_lock:
            with self.lock_path.open("a+", encoding="utf-8") as handle:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    def _file_signature(self) -> tuple[int, int] | None:
        try:
            stat = self.path.stat()
        except FileNotFoundError:
            return None
        return (int(stat.st_mtime_ns), int(stat.st_size))

    def _read_metadata(self) -> dict:
        try:
            with self.metadata_path.open("r", encoding="utf-8") as handle:
                metadata = json.load(handle)
        except FileNotFoundError as exc:
            raise FaissIndexIntegrityError(
                f"FAISS metadata is missing for {self.path}; rebuild the dense index"
            ) from exc
        except (OSError, json.JSONDecodeError) as exc:
            raise FaissIndexIntegrityError(
                f"FAISS metadata is unreadable for {self.path}: {exc}"
            ) from exc
        if not isinstance(metadata, dict):
            raise FaissIndexIntegrityError("FAISS metadata must be a JSON object")
        if metadata.get("version") != FAISS_FORMAT_VERSION:
            raise FaissIndexIntegrityError(
                f"Unsupported FAISS metadata version: {metadata.get('version')!r}"
            )
        return metadata

    def _load_locked(self) -> faiss.Index | None:
        signature = self._file_signature()
        if signature is None:
            if self.metadata_path.exists():
                raise FaissIndexIntegrityError(
                    f"FAISS index is missing but metadata exists: {self.metadata_path}"
                )
            self._index = None
            self._metadata = None
            self._signature = None
            return None
        if self._index is not None and signature == self._signature:
            return self._index
        metadata = self._read_metadata()
        if not self.metadata_path.exists():  # pragma: no cover - race defensive
            raise FaissIndexIntegrityError("FAISS metadata disappeared during read")
        if int(metadata.get("index_size", -1)) != signature[1]:
            raise FaissIndexIntegrityError(
                "FAISS index size does not match its metadata; rebuild the dense index"
            )
        try:
            index = faiss.read_index(str(self.path))
        except Exception as exc:  # noqa: BLE001 - faiss raises RuntimeError variants
            raise FaissIndexIntegrityError(f"Could not read FAISS index: {exc}") from exc
        expected_dimension = int(metadata.get("dimension", 0) or 0)
        expected_count = int(metadata.get("count", -1))
        if expected_dimension <= 0 or index.d != expected_dimension:
            raise FaissIndexIntegrityError(
                f"FAISS dimension {index.d} does not match metadata {expected_dimension}"
            )
        if int(index.ntotal) != expected_count:
            raise FaissIndexIntegrityError(
                f"FAISS count {index.ntotal} does not match metadata {expected_count}"
            )
        if not metadata.get("model"):
            raise FaissIndexIntegrityError("FAISS metadata has no embedding model name")
        self._index = index
        self._metadata = metadata
        self._signature = signature
        return index

    def _ensure_index_locked(
        self, dimension: int, model_name: str, *, create: bool
    ) -> faiss.Index | None:
        index = self._load_locked()
        if index is None:
            if not create:
                return None
            if dimension <= 0:
                raise ValueError("dimension must be positive")
            index = faiss.IndexIDMap(faiss.IndexFlatIP(int(dimension)))
            self._index = index
            self._metadata = {
                "version": FAISS_FORMAT_VERSION,
                "model": str(model_name),
                "dimension": int(dimension),
                "count": 0,
                "metric": "ip",
            }
            return index
        assert self._metadata is not None
        stored_model = str(self._metadata.get("model", ""))
        stored_dimension = int(self._metadata.get("dimension", 0))
        if stored_model != str(model_name) or stored_dimension != int(dimension):
            raise FaissModelMismatchError(
                "The existing dense index was built with "
                f"{stored_model!r} ({stored_dimension} dimensions), but the configured "
                f"model is {model_name!r} ({dimension} dimensions). Rebuild the dense index "
                "for all documents before indexing new ones."
            )
        return index

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------
    @staticmethod
    def _fsync_directory(directory: Path) -> None:
        try:
            descriptor = os.open(directory, os.O_RDONLY)
        except OSError:  # pragma: no cover - platform/filesystem dependent
            return
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)

    def _save_locked(self) -> None:
        if self._index is None or self._metadata is None:
            return
        token = f"{os.getpid()}-{uuid.uuid4().hex}"
        temporary_index = self.path.with_name(f".{self.path.name}.{token}.tmp")
        temporary_metadata = self.metadata_path.with_name(
            f".{self.metadata_path.name}.{token}.tmp"
        )
        metadata = dict(self._metadata)
        metadata["version"] = FAISS_FORMAT_VERSION
        metadata["count"] = int(self._index.ntotal)
        metadata["updated_at"] = datetime.now(dt_timezone.utc).isoformat()
        try:
            faiss.write_index(self._index, str(temporary_index))
            with temporary_index.open("rb") as handle:
                os.fsync(handle.fileno())
            metadata["index_size"] = temporary_index.stat().st_size
            with temporary_metadata.open("w", encoding="utf-8") as handle:
                json.dump(metadata, handle, ensure_ascii=False, sort_keys=True)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary_index, self.path)
            os.replace(temporary_metadata, self.metadata_path)
            self._fsync_directory(self.path.parent)
            self._metadata = metadata
            self._signature = self._file_signature()
        finally:
            temporary_index.unlink(missing_ok=True)
            temporary_metadata.unlink(missing_ok=True)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    @property
    def metadata(self) -> dict | None:
        with self._locked():
            self._load_locked()
            return dict(self._metadata) if self._metadata else None

    def reset(self) -> None:
        """Remove the dense index (used by explicit rebuilds)."""

        with self._locked():
            self.path.unlink(missing_ok=True)
            self.metadata_path.unlink(missing_ok=True)
            self._index = None
            self._metadata = None
            self._signature = None

    def upsert(
        self,
        ids: Iterable[int],
        vectors: np.ndarray,
        *,
        model_name: str,
        dimension: int,
    ) -> int:
        """Add or replace vectors for ``ids``; returns the number stored."""

        id_array = np.asarray(list(ids), dtype=np.int64)
        matrix = np.asarray(vectors, dtype=np.float32)
        if matrix.ndim == 1:
            matrix = matrix.reshape(1, -1)
        if len(id_array) != matrix.shape[0]:
            raise ValueError("ids and vectors must have the same length")
        if matrix.shape[0] == 0:
            return 0
        if matrix.shape[1] != int(dimension):
            raise ValueError(
                f"vector dimension {matrix.shape[1]} does not match {dimension}"
            )
        matrix = np.ascontiguousarray(matrix, dtype=np.float32)
        with self._locked():
            index = self._ensure_index_locked(int(dimension), model_name, create=True)
            assert index is not None
            index.remove_ids(faiss.IDSelectorBatch(id_array))
            index.add_with_ids(matrix, id_array)
            self._save_locked()
            logger.info(
                "FAISS upserted %s vectors with %s (%s total)",
                len(id_array),
                model_name,
                index.ntotal,
            )
            return len(id_array)

    def remove(self, ids: Iterable[int]) -> int:
        """Remove vectors by chunk id. Missing ids are ignored."""

        id_array = np.asarray(list(ids), dtype=np.int64)
        if id_array.size == 0:
            return 0
        with self._locked():
            index = self._load_locked()
            if index is None:
                return 0
            removed = int(index.remove_ids(faiss.IDSelectorBatch(id_array)))
            if removed:
                self._save_locked()
            return removed

    def search(
        self,
        query_vector: np.ndarray,
        top_k: int,
        *,
        allowed_ids: Iterable[int] | None = None,
    ) -> list[tuple[int, float]]:
        """Return ``(chunk_id, cosine_score)`` pairs, highest score first."""

        if top_k <= 0:
            return []
        vector = np.asarray(query_vector, dtype=np.float32).reshape(1, -1)
        id_selector = None
        if allowed_ids is not None:
            allowed = np.asarray(sorted({int(value) for value in allowed_ids}), dtype=np.int64)
            if allowed.size == 0:
                return []
            id_selector = faiss.IDSelectorBatch(allowed)
        with self._locked():
            index = self._load_locked()
            if index is None or index.ntotal == 0:
                return []
            if vector.shape[1] != index.d:
                raise FaissStoreError(
                    f"Query dimension {vector.shape[1]} does not match index dimension {index.d}"
                )
            count = min(max(1, int(top_k)), int(index.ntotal))
            params = faiss.SearchParameters()
            if id_selector is not None:
                params.sel = id_selector
            scores, ids = index.search(vector, count, params=params)
        results: list[tuple[int, float]] = []
        for identifier, score in zip(ids[0].tolist(), scores[0].tolist(), strict=True):
            if int(identifier) < 0:
                continue
            if score == float("-inf"):
                continue
            results.append((int(identifier), float(score)))
        return results

    def count(self) -> int:
        with self._locked():
            index = self._load_locked()
            return int(index.ntotal) if index is not None else 0

    def exists(self) -> bool:
        return self.path.exists() and self.metadata_path.exists()


__all__ = [
    "FAISS_FORMAT_VERSION",
    "FaissChunkStore",
    "FaissIndexIntegrityError",
    "FaissModelMismatchError",
    "FaissStoreError",
]
