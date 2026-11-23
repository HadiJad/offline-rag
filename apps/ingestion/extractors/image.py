"""Standalone image extraction via the pluggable OCR engine."""

from __future__ import annotations

import logging

from PIL import Image, ImageOps, ImageSequence

from apps.ingestion.extractors.base import (
    ExtractionContext,
    ExtractionError,
    Extractor,
    ocr_blocks_to_text_blocks,
    page_with_blocks,
)
from apps.ingestion.types import ExtractionResult

logger = logging.getLogger(__name__)


class ImageExtractor(Extractor):
    name = "pillow-tesseract"
    families = ("png", "jpeg", "tiff", "webp", "gif", "bmp")

    def extract(self, context: ExtractionContext) -> ExtractionResult:
        try:
            image = Image.open(context.path)
            image.load()
        except Exception as exc:
            raise ExtractionError(f"Could not open image: {exc}") from exc

        engine = context.ocr()
        if engine is None:
            raise ExtractionError(
                "OCR is required for image documents, but Tesseract is not available "
                "or OCR is disabled in settings."
            )

        result = ExtractionResult(
            metadata={
                "format": image.format or context.path.suffix.lstrip("."),
                "extractor": self.name,
                "mode": image.mode,
                "frames": getattr(image, "n_frames", 1),
                "paginated": getattr(image, "n_frames", 1) > 1,
            }
        )
        try:
            for index, frame in enumerate(ImageSequence.Iterator(image), start=1):
                frame = ImageOps.exif_transpose(frame.copy())
                width, height = frame.size
                if width * height > context.options.max_image_pixels:
                    result.warnings.append(f"image_frame_too_large:{index}")
                    continue
                try:
                    ocr = engine.recognize(
                        frame,
                        psm=context.options.ocr_image_psm,
                        auto_rotate=context.options.ocr_auto_rotate,
                    )
                except Exception as exc:
                    logger.warning("OCR failed for image frame %s: %s", index, exc)
                    result.warnings.append(f"image_ocr_failed:{index}")
                    continue
                blocks = ocr_blocks_to_text_blocks(
                    ocr,
                    page_number=index,
                    metadata={"source": "image", "frame": index},
                    options=context.options,
                )
                result.blocks.extend(blocks)
                result.pages.append(
                    page_with_blocks(
                        index,
                        blocks,
                        width=float(width),
                        height=float(height),
                        used_ocr=True,
                        ocr_confidence=ocr.confidence,
                        ocr_quality=None,
                        warnings=ocr.warnings,
                        metadata={
                            "image_width": width,
                            "image_height": height,
                            "frame": index,
                            "ocr_languages": list(ocr.languages),
                            "ocr_script": ocr.metadata.get("script", ""),
                        },
                    )
                )
                result.warnings.extend(
                    warning for warning in ocr.warnings if warning not in result.warnings
                )
                if not blocks:
                    result.warnings.append(f"image_has_no_recognizable_text:{index}")
            result.page_count = len(result.pages)
            return result
        finally:
            image.close()
