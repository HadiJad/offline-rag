"""Local OCR engine abstraction with a Tesseract implementation.

The rest of ingestion only depends on :class:`OCREngine`, which makes OCR
swappable (for example with a future local vision model) and lets tests inject
a deterministic fake.  The Tesseract engine adds the pieces the project needs:

- installed-language discovery and graceful fallback (this machine may not
  have ``ara.traineddata`` yet);
- light, deterministic preprocessing for scanned pages;
- line/paragraph boxes with confidence so low-quality text can be flagged
  instead of silently cited;
- content-addressed caching keyed by image bytes and recognition parameters.
"""

from __future__ import annotations

import hashlib
import io
import logging
from abc import ABC, abstractmethod
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from django.conf import settings
from PIL import Image, ImageOps

from apps.ingestion.cache import OCRCache, cache_key

logger = logging.getLogger(__name__)

PREPROCESS_VERSION = "gray-deskew-v2"
DEFAULT_PSM = 6
DEFAULT_PAGE_PSM = 3
DEFAULT_IMAGE_PSM = 6
MIN_USABLE_CONFIDENCE = 20.0


class OCRError(Exception):
    """Base class for OCR failures."""


class OCRUnavailableError(OCRError):
    """Raised when no OCR binary/model is installed."""


@dataclass(frozen=True)
class PreprocessOptions:
    """Deterministic image preparation shared by every OCR backend.

    Tesseract is sensitive to scale, skew and background noise.  The defaults
    are intentionally conservative: deskew only when the estimated angle is
    small and credible, never crop more than a modest border, and keep
    grayscale unless the caller explicitly asks for binarisation.
    """

    min_width: int = 1000
    max_scale: float = 2.0
    remove_borders: bool = True
    denoise: bool = True
    deskew: bool = True
    binarize: bool = False
    autocontrast: bool = True
    border_padding: int = 12

    def cache_token(self, *, auto_rotate: bool) -> str:
        return (
            f"{PREPROCESS_VERSION}:mw={self.min_width}:ms={self.max_scale}:"
            f"rb={int(self.remove_borders)}:dn={int(self.denoise)}:"
            f"dk={int(self.deskew)}:bn={int(self.binarize)}:"
            f"ac={int(self.autocontrast)}:bp={self.border_padding}:"
            f"ar={int(auto_rotate)}"
        )


@dataclass(frozen=True)
class OCRBlock:
    """One recognised paragraph/line group with its own confidence."""

    text: str
    confidence: float
    bbox: tuple[float, float, float, float] | None = None
    line_count: int = 1
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "confidence": round(self.confidence, 2),
            "bbox": list(self.bbox) if self.bbox else None,
            "line_count": self.line_count,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> OCRBlock:
        bbox = payload.get("bbox")
        return cls(
            text=str(payload.get("text", "")),
            confidence=float(payload.get("confidence", 0.0)),
            bbox=tuple(float(value) for value in bbox) if bbox else None,
            line_count=int(payload.get("line_count", 1)),
            metadata=dict(payload.get("metadata") or {}),
        )


@dataclass(frozen=True)
class OCRResult:
    text: str
    blocks: tuple[OCRBlock, ...] = ()
    confidence: float = 0.0
    languages: tuple[str, ...] = ()
    psm: int = DEFAULT_PSM
    cached: bool = False
    warnings: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def word_count(self) -> int:
        return len(self.text.split())

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "blocks": [block.to_dict() for block in self.blocks],
            "confidence": round(self.confidence, 2),
            "languages": list(self.languages),
            "psm": self.psm,
            "warnings": list(self.warnings),
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any], *, cached: bool = False) -> OCRResult:
        return cls(
            text=str(payload.get("text", "")),
            blocks=tuple(OCRBlock.from_dict(item) for item in payload.get("blocks") or ()),
            confidence=float(payload.get("confidence", 0.0)),
            languages=tuple(payload.get("languages") or ()),
            psm=int(payload.get("psm", DEFAULT_PSM)),
            cached=cached,
            warnings=tuple(payload.get("warnings") or ()),
            metadata=dict(payload.get("metadata") or {}),
        )


def normalize_language_spec(languages: str | Iterable[str] | None) -> list[str]:
    if languages is None:
        languages = getattr(settings, "OCR_LANGUAGES", "eng")
    if isinstance(languages, str):
        parts = languages.replace(",", "+").replace(" ", "+").split("+")
    else:
        parts = []
        for item in languages:
            parts.extend(str(item).replace(",", "+").split("+"))
    seen: list[str] = []
    for part in parts:
        code = part.strip().lower()
        if code and code not in seen:
            seen.append(code)
    return seen


def resolve_languages(
    requested: Iterable[str], installed: Iterable[str]
) -> tuple[list[str], list[str]]:
    """Filter requested languages to installed ones, with a safe fallback."""

    installed_set = set(installed)
    requested_list = list(requested)
    resolved = [code for code in requested_list if code in installed_set]
    missing = [code for code in requested_list if code not in installed_set]
    if not resolved:
        if "eng" in installed_set:
            resolved = ["eng"]
        elif installed_set:
            resolved = [sorted(installed_set)[0]]
        else:
            raise OCRUnavailableError("No Tesseract language data is installed")
    return resolved, missing


class OCREngine(ABC):
    """Interface implemented by local OCR backends."""

    name = "ocr"

    @abstractmethod
    def available(self) -> bool:
        ...

    @abstractmethod
    def installed_languages(self) -> list[str]:
        ...

    @abstractmethod
    def recognize(
        self,
        image: str | Path | bytes | Image.Image,
        *,
        languages: str | Iterable[str] | None = None,
        psm: int = DEFAULT_PSM,
        use_cache: bool = True,
    ) -> OCRResult:
        ...


def _load_image(source: str | Path | bytes | Image.Image) -> tuple[Image.Image, bytes]:
    """Return a detached RGB image plus the bytes used for the cache key."""

    if isinstance(source, Image.Image):
        image = source.copy()
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        raw = buffer.getvalue()
    elif isinstance(source, (bytes, bytearray)):
        raw = bytes(source)
        image = Image.open(io.BytesIO(raw))
    else:
        path = Path(source)
        raw = path.read_bytes()
        image = Image.open(path)
    image.load()
    if image.mode not in {"L", "RGB"}:
        image = image.convert("RGB")
    return image, raw


def _trim_borders(gray: Image.Image, padding: int) -> Image.Image:
    """Crop a nearly uniform scan border without cutting page content."""

    try:
        import numpy as np
    except ImportError:  # pragma: no cover - numpy is a hard dependency
        return gray
    array = np.asarray(gray)
    foreground = array < 245
    rows = np.flatnonzero(foreground.any(axis=1))
    columns = np.flatnonzero(foreground.any(axis=0))
    if rows.size == 0 or columns.size == 0:
        return gray
    top = max(0, int(rows[0]) - padding)
    bottom = min(gray.height, int(rows[-1]) + 1 + padding)
    left = max(0, int(columns[0]) - padding)
    right = min(gray.width, int(columns[-1]) + 1 + padding)
    # Do not crop almost the whole page: that usually means the detector saw a
    # scanner edge or a full-page watermark rather than a real border.
    cropped_area = (right - left) * (bottom - top)
    if cropped_area < gray.width * gray.height * 0.35:
        return gray
    return gray.crop((left, top, right, bottom))


def _deskew(gray: Image.Image) -> tuple[Image.Image, float]:
    """Estimate and correct small page skew using the foreground mask."""

    try:
        import cv2
        import numpy as np
    except ImportError:  # pragma: no cover - optional acceleration
        return gray, 0.0
    array = np.asarray(gray)
    try:
        _, binary = cv2.threshold(
            array, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU
        )
        coordinates = cv2.findNonZero(binary)
        if coordinates is None or len(coordinates) < 50:
            return gray, 0.0
        angle = float(cv2.minAreaRect(coordinates)[-1])
        if angle < -45:
            angle = -(90 + angle)
        else:
            angle = -angle
        if abs(angle) < 0.25 or abs(angle) > 15:
            return gray, 0.0
        height, width = array.shape[:2]
        matrix = cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1.0)
        rotated = cv2.warpAffine(
            array,
            matrix,
            (width, height),
            flags=cv2.INTER_CUBIC,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=255,
        )
        return Image.fromarray(rotated), round(angle, 3)
    except Exception:  # pragma: no cover - never let preprocessing break OCR
        logger.debug("Deskew failed; continuing with the original image", exc_info=True)
        return gray, 0.0


def preprocess_image(
    image: Image.Image,
    *,
    options: PreprocessOptions | None = None,
    min_width: int | None = None,
    max_scale: float | None = None,
) -> Image.Image:
    """Deterministic preparation: borders, scale, denoise, deskew, contrast.

    ``min_width``/``max_scale`` remain as keyword arguments for callers and
    tests written against the first implementation; new code should pass a
    :class:`PreprocessOptions` instance.
    """

    if options is None:
        options = PreprocessOptions(
            min_width=min_width if min_width is not None else 1000,
            max_scale=max_scale if max_scale is not None else 2.0,
        )
    prepared = image.convert("L")
    if options.remove_borders:
        prepared = _trim_borders(prepared, options.border_padding)

    width, height = prepared.size
    if width and width < options.min_width:
        scale = min(options.max_scale, options.min_width / width)
        prepared = prepared.resize(
            (max(1, int(width * scale)), max(1, int(height * scale))),
            Image.Resampling.LANCZOS,
        )

    if options.deskew:
        prepared, _ = _deskew(prepared)

    if options.denoise:
        try:
            import cv2
            import numpy as np

            array = np.asarray(prepared)
            if array.size <= 40_000_000:
                array = cv2.fastNlMeansDenoising(
                    array, None, h=7, templateWindowSize=7, searchWindowSize=21
                )
                prepared = Image.fromarray(array)
        except ImportError:  # pragma: no cover - optional acceleration
            pass
        except Exception:  # pragma: no cover - never fail OCR on cleanup
            logger.debug("Denoising failed; continuing", exc_info=True)

    if options.autocontrast:
        prepared = ImageOps.autocontrast(prepared, cutoff=1)

    if options.binarize:
        try:
            import cv2
            import numpy as np

            array = np.asarray(prepared)
            array = cv2.adaptiveThreshold(
                array,
                255,
                cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                cv2.THRESH_BINARY,
                31,
                15,
            )
            prepared = Image.fromarray(array)
        except ImportError:  # pragma: no cover
            pass
        except Exception:  # pragma: no cover
            logger.debug("Binarisation failed; continuing", exc_info=True)

    return prepared


def estimate_orientation(
    image: Image.Image, *, min_confidence: float = 1.0
) -> tuple[int, float]:
    """Return ``(clockwise_rotation, confidence)`` using Tesseract OSD.

    A failure or an uncertain result is reported as ``(0, 0.0)``; orientation
    correction is an optimisation, never a correctness requirement.
    """

    try:
        import pytesseract

        osd = pytesseract.image_to_osd(image.convert("L"))
    except Exception:  # pragma: no cover - depends on host installation
        return 0, 0.0
    rotation = 0
    confidence = 0.0
    for line in osd.splitlines():
        key, _, value = line.partition(":")
        key = key.strip().lower()
        value = value.strip()
        try:
            if key == "rotate":
                rotation = int(value)
            elif key == "orientation confidence":
                confidence = float(value)
        except ValueError:
            continue
    if rotation not in {0, 90, 180, 270} or confidence < min_confidence:
        return 0, 0.0
    return rotation, confidence


def _bbox(values: list[tuple[int, int, int, int]]) -> tuple[float, float, float, float] | None:
    if not values:
        return None
    left = min(value[0] for value in values)
    top = min(value[1] for value in values)
    right = max(value[0] + value[2] for value in values)
    bottom = max(value[1] + value[3] for value in values)
    return (float(left), float(top), float(right), float(bottom))


class TesseractOCREngine(OCREngine):
    """Tesseract via ``pytesseract`` with confidence-aware grouping."""

    name = "tesseract"

    def __init__(
        self,
        *,
        languages: str | Iterable[str] | None = None,
        dpi: int | None = None,
        min_confidence: float | None = None,
        cache: OCRCache | None = None,
        timeout: int = 180,
        auto_rotate: bool | None = None,
        preprocess_options: PreprocessOptions | None = None,
    ) -> None:
        self.requested_languages = normalize_language_spec(languages)
        self.dpi = int(dpi if dpi is not None else getattr(settings, "OCR_DPI", 300))
        self.min_confidence = float(
            min_confidence
            if min_confidence is not None
            else getattr(settings, "OCR_MIN_CONFIDENCE", 55)
        )
        self.cache = cache if cache is not None else OCRCache()
        self.timeout = timeout
        self.auto_rotate = bool(
            auto_rotate
            if auto_rotate is not None
            else getattr(settings, "OCR_AUTO_ROTATE", True)
        )
        self.preprocess_options = preprocess_options or PreprocessOptions(
            binarize=bool(getattr(settings, "OCR_BINARIZE", False))
        )
        self._installed: list[str] | None = None

    # -- capability discovery -------------------------------------------------
    def available(self) -> bool:
        try:
            import pytesseract

            pytesseract.get_tesseract_version()
            return True
        except Exception:  # pragma: no cover - depends on host installation
            return False

    def installed_languages(self) -> list[str]:
        if self._installed is None:
            try:
                import pytesseract

                self._installed = list(pytesseract.get_languages(config=""))
            except Exception:  # pragma: no cover - depends on host installation
                self._installed = []
        return list(self._installed)

    def resolve_languages(
        self, languages: str | Iterable[str] | None = None
    ) -> tuple[list[str], list[str]]:
        requested = (
            normalize_language_spec(languages)
            if languages is not None
            else list(self.requested_languages)
        )
        return resolve_languages(requested, self.installed_languages())

    # -- recognition ----------------------------------------------------------
    def recognize(
        self,
        image: str | Path | bytes | Image.Image,
        *,
        languages: str | Iterable[str] | None = None,
        psm: int = DEFAULT_PSM,
        use_cache: bool = True,
        auto_rotate: bool | None = None,
    ) -> OCRResult:
        try:
            import pytesseract
            from pytesseract import Output
        except ImportError as exc:  # pragma: no cover - dependency is pinned
            raise OCRUnavailableError("pytesseract is not installed") from exc

        image_obj, raw = _load_image(image)
        resolved, missing = self.resolve_languages(languages)
        language_spec = "+".join(resolved)
        should_rotate = self.auto_rotate if auto_rotate is None else bool(auto_rotate)
        cache_version = self.preprocess_options.cache_token(auto_rotate=should_rotate)
        key = cache_key(
            raw,
            languages=language_spec,
            psm=psm,
            preprocess_version=cache_version,
        )
        if use_cache:
            cached = self.cache.get(key)
            if cached is not None:
                return OCRResult.from_dict(cached, cached=True)

        rotation = 0
        if should_rotate:
            rotation, _ = estimate_orientation(image_obj)
            if rotation:
                # PIL rotates counter-clockwise for positive angles; Tesseract's
                # "Rotate" value is the clockwise correction.
                image_obj = image_obj.rotate(-rotation, expand=True)

        prepared = preprocess_image(image_obj, options=self.preprocess_options)
        try:
            data = pytesseract.image_to_data(
                prepared,
                lang=language_spec,
                config=f"--psm {int(psm)}",
                output_type=Output.DICT,
                timeout=self.timeout,
            )
        except Exception as exc:
            raise OCRError(f"Tesseract failed for languages {language_spec!r}: {exc}") from exc

        blocks, warnings = self._build_blocks(data)
        text = "\n".join(block.text for block in blocks)
        confidence = (
            round(sum(block.confidence for block in blocks) / len(blocks), 2) if blocks else 0.0
        )
        if missing:
            warnings.append("missing_languages:" + ",".join(missing))
        if not blocks:
            warnings.append("no_text")
        elif confidence < self.min_confidence:
            warnings.append("low_confidence")

        from apps.nlp.language import detect_script

        metadata = {
            "engine": self.name,
            "languages": resolved,
            "missing_languages": missing,
            "script": detect_script(text),
            "psm": int(psm),
            "rotation": rotation,
            "preprocessed_size": list(prepared.size),
            "original_size": list(image_obj.size),
            "block_count": len(blocks),
        }
        result = OCRResult(
            text=text,
            blocks=tuple(blocks),
            confidence=confidence,
            languages=tuple(resolved),
            psm=int(psm),
            warnings=tuple(warnings),
            metadata=metadata,
        )
        if use_cache:
            self.cache.set(key, result.to_dict())
        return result

    def _build_blocks(
        self, data: dict[str, list[Any]]
    ) -> tuple[list[OCRBlock], list[str]]:
        count = len(data.get("text") or [])
        groups: dict[tuple[int, int], list[dict[str, Any]]] = {}
        for index in range(count):
            word = str(data["text"][index] or "").strip()
            if not word:
                continue
            try:
                confidence = float(data["conf"][index])
            except (TypeError, ValueError):
                confidence = -1.0
            if confidence < 0:
                continue
            key = (int(data.get("block_num", [0] * count)[index]), int(data.get("par_num", [0] * count)[index]))
            groups.setdefault(key, []).append(
                {
                    "text": word,
                    "confidence": confidence,
                    "left": int(data.get("left", [0] * count)[index]),
                    "top": int(data.get("top", [0] * count)[index]),
                    "width": int(data.get("width", [0] * count)[index]),
                    "height": int(data.get("height", [0] * count)[index]),
                    "line": int(data.get("line_num", [0] * count)[index]),
                }
            )

        blocks: list[OCRBlock] = []
        for key in sorted(groups):
            words = groups[key]
            lines: dict[int, list[dict[str, Any]]] = {}
            for word in words:
                lines.setdefault(word["line"], []).append(word)
            line_texts: list[str] = []
            for line_number in sorted(lines):
                line_words = sorted(lines[line_number], key=lambda item: item["left"])
                line_texts.append(" ".join(item["text"] for item in line_words))
            text = "\n".join(line_texts).strip()
            if not text:
                continue
            confidence = sum(item["confidence"] for item in words) / len(words)
            boxes = [
                (item["left"], item["top"], item["width"], item["height"]) for item in words
            ]
            blocks.append(
                OCRBlock(
                    text=text,
                    confidence=round(confidence, 2),
                    bbox=_bbox(boxes),
                    line_count=len(line_texts),
                    metadata={"block": key[0], "paragraph": key[1]},
                )
            )
        return blocks, []


def image_digest(source: str | Path | bytes | Image.Image) -> str:
    """Public helper used by tests/diagnostics to reason about cache keys."""

    _, raw = _load_image(source)
    return hashlib.sha256(raw).hexdigest()
