"""Text-quality scoring and reversal repair (Milestone 4)."""

from __future__ import annotations

from apps.ingestion.quality import (
    DEFAULT_ACCEPT_THRESHOLD,
    needs_ocr,
    prefer_candidate,
    repair_reversed_text,
    score_text_quality,
)

PERSIAN = "این یک متن فارسی است که برای آزمایش کیفیت نوشته شده است."
ARABIC = "العِلْمُ نُورٌ وَالْجَهْلُ ظَلَامٌ وَالْعِلْمُ يَرْفَعُ الْإِنْسَانَ."
ENGLISH = "This is a well-formed English paragraph with several ordinary words."


def test_good_text_scores_above_threshold():
    for text in (PERSIAN, ARABIC, ENGLISH):
        quality = score_text_quality(text)
        assert quality.score >= DEFAULT_ACCEPT_THRESHOLD, (text, quality)
        assert quality.valid_ratio > 0.95
        assert quality.replacement_ratio == 0


def test_empty_text_needs_ocr_and_scores_zero():
    quality = score_text_quality("")
    assert quality.score == 0.0
    assert quality.reasons == ("empty",)
    assert needs_ocr("") is True
    assert needs_ocr("   \n\t ") is True


def test_presentation_forms_are_penalised():
    normal = score_text_quality("السلام عليكم")
    presentation = score_text_quality("ﺍﻟﺴﻼﻡ ﻋﻠﻴﻜﻢ")
    assert presentation.presentation_ratio > 0
    assert presentation.score < normal.score


def test_replacement_and_control_characters_are_penalised():
    clean = score_text_quality(ENGLISH)
    damaged = score_text_quality("This is \ufffd\ufffd\ufffd text with \u0001 control")
    assert damaged.replacement_ratio > 0
    assert damaged.control_ratio > 0
    assert damaged.score < clean.score
    assert needs_ocr("A normal sentence.\ufffd") is True


def test_high_presentation_ratio_triggers_ocr_even_when_score_is_mediocre():
    text = "ﺍﻟﺴﻼﻡ ﻋﻠﻴﻜﻢ ﻭﺭﺣﻤﺔ ﺍﻟﻠﻪ"
    assert needs_ocr(text, threshold=0.0) is True


def test_reversal_repair_preserves_line_order():
    source = ".تسا یسراف نتم کی نیا\n.مهاوخ\u200cیم و اه\u200cباتک"
    repaired = repair_reversed_text(source)
    assert repaired.changed is True
    assert repaired.method == "line_char_reverse"
    lines = repaired.repaired.splitlines()
    assert lines[0] == "این یک متن فارسی است."
    assert lines[1] == "کتاب\u200cها و می\u200cخواهم."
    assert repaired.repaired_score > repaired.original_score


def test_reversal_repair_leaves_normal_text_alone():
    repaired = repair_reversed_text(PERSIAN)
    assert repaired.changed is False
    assert repaired.repaired == PERSIAN


def test_reversal_repair_skips_short_or_non_arabic_text():
    assert repair_reversed_text("hello").changed is False
    assert repair_reversed_text("کتاب").changed is False


def test_prefer_candidate():
    assert prefer_candidate("", ENGLISH) is True
    assert prefer_candidate(ENGLISH, "") is False
    assert prefer_candidate(ENGLISH, ENGLISH + " more words here") is False
    assert prefer_candidate("bad \ufffd", ENGLISH) is True
