"""Shared pytest fixtures."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from django.conf import settings


@pytest.fixture(autouse=True)
def clean_media_root():
    """Keep file-system and dense-index assertions deterministic between tests."""

    root = Path(settings.MEDIA_ROOT)
    shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True, exist_ok=True)
    faiss_dir = Path(settings.RETRIEVAL_FAISS_INDEX_PATH).parent
    shutil.rmtree(faiss_dir, ignore_errors=True)
    faiss_dir.mkdir(parents=True, exist_ok=True)
    yield
    shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(faiss_dir, ignore_errors=True)
    faiss_dir.mkdir(parents=True, exist_ok=True)
