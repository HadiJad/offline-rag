"""OCR engine, preprocessing and cache tests (Milestone 4)."""

from __future__ import annotations

import io
import json

import pytest
from PIL import Image

from apps.ingestion.cache import OCRCache, RasterCache, cache_key, raster_key
from apps.ingestion.ocr import (
    OCRUnavailableError,
    PreprocessOptions,
    TesseractOCREngine,
    normalize_language_spec,
    preprocess_image,
    resolve_languages,
)
from tests.unit.ingestion_helpers import png_with_text


def test_normalize_language_spec():
    assert normalize_language_spec("fas, ara + eng") == ["fas", "ara", "eng"]
    assert normalize_language_spec(["fas+ara", "eng"]) == ["fas", "ara", "eng"]
    assert normalize_language_spec("fas+fas+eng") == ["fas", "eng"]


def test_resolve_languages_falls_back_to_english():
    resolved, missing = resolve_languages(["ara", "fas"], ["fas", "eng"])
    assert resolved == ["fas"]
    assert missing == ["ara"]
    resolved, missing = resolve_languages(["ara"], ["fas", "eng"])
    assert resolved == ["eng"]
    assert missing == ["ara"]


def test_resolve_languages_raises_without_any_data():
    with pytest.raises(OCRUnavailableError):
        resolve_languages(["eng"], [])


def test_preprocess_image_upscales_and_converts_to_grayscale(tmp_path):
    source = Image.open(io.BytesIO(png_with_text("Hi", size=(100, 50), font_size=20)))
    options = PreprocessOptions(
        min_width=400,
        max_scale=4.0,
        remove_borders=False,
        deskew=False,
        denoise=False,
        autocontrast=False,
    )
    prepared = preprocess_image(source, options=options)
    assert prepared.mode == "L"
    assert prepared.width >= 400
    assert prepared.height >= 200


def test_ocr_cache_roundtrip_and_corruption(tmp_path):
    cache = OCRCache(tmp_path / "cache")
    key = cache_key(b"image", languages="eng", psm=6)
    cache.set(key, {"text": "hello", "confidence": 90})
    assert cache.get(key)["text"] == "hello"
    path = cache._path(key)
    path.write_text("{not json", encoding="utf-8")
    assert cache.get(key) is None
    assert not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": "old", "text": "stale"}), encoding="utf-8")
    assert cache.get(key) is None


def test_raster_cache_roundtrip(tmp_path):
    cache = RasterCache(tmp_path / "rasters")
    key = raster_key("hash", 3, dpi=300)
    cache.set(key, b"\x89PNG\r\n\x1a\nfake")
    assert cache.get(key).startswith(b"\x89PNG")
    assert cache.get(raster_key("other", 3, dpi=300)) is None
    assert cache.clear() == 1


def test_tesseract_recognizes_english_and_reuses_cache(tmp_path):
    engine = TesseractOCREngine(
        languages="eng",
        auto_rotate=False,
        cache=OCRCache(tmp_path / "ocr"),
    )
    if not engine.available():
        pytest.skip("Tesseract is not installed")
    if "eng" not in engine.installed_languages():
        pytest.skip("Tesseract English language data is not installed")
    image = png_with_text("Hello OCR test", size=(900, 220), font_size=44)
    result = engine.recognize(image, psm=6)
    assert "Hello" in result.text
    assert result.confidence > 0
    assert result.blocks
    assert result.cached is False
    again = engine.recognize(image, psm=6)
    assert again.cached is True
    assert again.text == result.text


def test_tesseract_missing_arabic_language_is_reported(tmp_path):
    engine = TesseractOCREngine(
        languages="ara+fas+eng",
        auto_rotate=False,
        cache=OCRCache(tmp_path / "ocr"),
    )
    if not engine.available():
        pytest.skip("Tesseract is not installed")
    resolved, missing = engine.resolve_languages()
    assert resolved
    if "ara" not in engine.installed_languages():
        assert "ara" in missing
