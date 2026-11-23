"""Structure-aware chunking and question grouping (Milestone 5)."""

from __future__ import annotations

import pytest

from apps.documents.models import Document, DocumentChunk
from apps.ingestion.chunking import (
    ChunkingOptions,
    HeuristicTokenCounter,
    _split_sentences,
    build_chunks,
    chunk_document,
)
from apps.ingestion.types import BlockType, ExtractionResult, PageResult, TextBlock

COUNTER = HeuristicTokenCounter()
SMALL = ChunkingOptions(
    target_tokens=40,
    max_tokens=60,
    min_tokens=10,
    overlap_ratio=0.2,
    parent_target_tokens=200,
)
TINY = ChunkingOptions(
    target_tokens=20,
    max_tokens=20,
    min_tokens=3,
    overlap_ratio=0,
    parent_target_tokens=100,
)


def result_with(blocks: list[TextBlock], *, language: str = "en") -> ExtractionResult:
    pages = sorted({block.page_number for block in blocks if block.page_number is not None})
    return ExtractionResult(
        blocks=blocks,
        pages=[PageResult(page_number=page) for page in pages],
        page_count=len(pages),
        language=language,
    )


def block(
    text: str,
    *,
    kind: BlockType = BlockType.TEXT,
    page: int = 1,
    section: str = "",
    start: int | None = None,
    end: int | None = None,
    language: str = "",
    metadata: dict | None = None,
) -> TextBlock:
    return TextBlock(
        text=text,
        block_type=kind,
        page_number=page,
        section_path=section,
        source_start=start,
        source_end=end,
        language=language,
        metadata=metadata or {},
    )


def test_sentence_split_respects_quotes_decimals_and_abbreviations():
    text = (
        'Dr. Ahmadi said "This is one sentence. This is still the quote." '
        "Then the price was 3.5 dollars. Final sentence!"
    )
    spans = _split_sentences(text)
    sentences = [text[start:end] for start, end in spans]
    assert len(sentences) == 3
    assert sentences[0].endswith("quote.\"")
    assert "3.5" in sentences[1]
    assert sentences[2] == "Final sentence!"


def test_long_english_chunks_respect_max_and_overlap():
    sentences = [f"Sentence number {index} contains useful factual content." for index in range(30)]
    extraction = result_with([block(" ".join(sentences))])
    chunking = build_chunks(extraction, options=SMALL, counter=COUNTER)
    children = chunking.children
    assert len(children) > 2
    assert all(child.token_count <= SMALL.max_tokens for child in children)
    # At least one pair shares an overlapping sentence.
    overlaps = 0
    for previous, current in zip(children, children[1:], strict=False):
        previous_tail = previous.text.rsplit("\n\n", 1)[-1]
        if previous_tail and previous_tail[:40] in current.text:
            overlaps += 1
    assert overlaps >= 1
    assert chunking.stats["child_chunks"] == len(children)


def test_persian_arabic_display_is_preserved_and_sentences_split():
    text = (
        "می‌خواهم بدانم که این جمله چیست. این جملهٔ دوم است؟ "
        "العِلْمُ نُورٌ. وَالجَهْلُ ظَلَامٌ!"
    )
    extraction = result_with([block(text, language="mixed")], language="mixed")
    chunking = build_chunks(
        extraction,
        options=ChunkingOptions(target_tokens=20, max_tokens=30, min_tokens=5, overlap_ratio=0),
        counter=COUNTER,
    )
    joined = "\n\n".join(child.text for child in chunking.children)
    assert "می‌خواهم" in joined  # ZWNJ preserved in display text
    assert "العِلْمُ نُورٌ" in joined  # harakat preserved in display text
    assert "؟" in joined


def test_multiple_choice_question_with_options_and_answer_stays_one_chunk():
    blocks = [
        block("1) کدام گزینه پایتخت ایران است؟", page=3),
        block("الف) شیراز", page=3),
        block("ب) تهران", page=3),
        block("ج) اصفهان", page=3),
        block("د) تبریز", page=3),
        block("پاسخ: ب", page=3),
        block("This prose belongs to the next section and is long enough to be ordinary text.", page=4),
    ]
    extraction = result_with(blocks, language="mixed")
    chunking = build_chunks(extraction, options=TINY, counter=COUNTER)
    questions = [c for c in chunking.children if c.chunk_type == DocumentChunk.ChunkType.QUESTION]
    assert len(questions) == 1
    question = questions[0]
    assert question.metadata["option_count"] == 4
    assert question.metadata["answer"] == "پاسخ: ب"
    assert question.metadata["question_format"] == "multiple_choice"
    assert question.metadata["question_number"] == "1"
    for option in ("شیراز", "تهران", "اصفهان", "تبریز"):
        assert option in question.text
    assert question.page_start == 3
    assert question.token_count > TINY.max_tokens  # allowed for question integrity
    assert not any(
        c.chunk_type == DocumentChunk.ChunkType.QUESTION
        for c in chunking.children
        if "This prose" in c.text
    )


def test_persian_digit_question_and_numeric_options():
    blocks = [
        block("۲- کدام یک از موارد زیر فلز است؟"),
        block("۱) چوب"),
        block("۲) آهن"),
        block("۳) شیشه"),
        block("۴) پلاستیک"),
        block("پاسخ: ۲"),
    ]
    chunking = build_chunks(result_with(blocks, language="fa"), options=SMALL, counter=COUNTER)
    question = next(c for c in chunking.children if c.chunk_type == "question")
    assert question.metadata["question_number"] == "۲"
    assert [option["label"] for option in question.metadata["options"]] == ["۱", "۲", "۳", "۴"]
    assert question.metadata["answer"] == "پاسخ: ۲"


def test_true_false_question_with_answer_is_grouped():
    blocks = [
        block("3. آب در فشار یک اتمسفر در ۱۰۰ درجه می‌جوشد. (درست/غلط)"),
        block("پاسخ: درست"),
    ]
    chunking = build_chunks(result_with(blocks, language="fa"), options=SMALL, counter=COUNTER)
    question = next(c for c in chunking.children if c.chunk_type == "question")
    assert question.metadata["question_format"] == "true_false"
    assert "درست" in question.metadata["answer"]


def test_options_inside_one_block_are_parsed_once():
    text = (
        "4) نهاد اصلی جمله کدام است؟\n"
        "الف) فعل\n"
        "ب) فاعل\n"
        "ج) مفعول\n"
        "د) قید\n"
        "پاسخ: ب"
    )
    chunking = build_chunks(
        result_with([block(text, language="fa")], language="fa"),
        options=TINY,
        counter=COUNTER,
    )
    question = next(c for c in chunking.children if c.chunk_type == "question")
    assert question.metadata["option_count"] == 4
    assert question.metadata["answer"] == "پاسخ: ب"
    assert question.text.count("فاعل") == 1


def test_fill_in_the_blank_question_is_grouped_with_answer():
    blocks = [
        block("5. Complete the sentence: The capital of France is ___."),
        block("Answer: Paris"),
    ]
    chunking = build_chunks(result_with(blocks), options=TINY, counter=COUNTER)
    question = next(c for c in chunking.children if c.chunk_type == "question")
    assert question.metadata["question_format"] == "fill_blank"
    assert "Paris" in question.metadata["answer"]


def test_english_mcq_grouping():
    blocks = [
        block("2. Which planet is known as the Red Planet?"),
        block("A) Venus"),
        block("B) Mars"),
        block("C) Jupiter"),
        block("D) Saturn"),
        block("Answer: B"),
    ]
    chunking = build_chunks(result_with(blocks), options=SMALL, counter=COUNTER)
    question = next(c for c in chunking.children if c.chunk_type == "question")
    assert question.metadata["question_number"] == "2"
    assert question.metadata["option_count"] == 4
    assert question.metadata["answer"].lower().startswith("answer: b")


def test_numbered_list_is_not_misclassified_as_question():
    blocks = [
        block("1. First step of the procedure."),
        block("2. Second step of the procedure."),
        block("3. Third step of the procedure."),
    ]
    chunking = build_chunks(result_with(blocks), options=SMALL, counter=COUNTER)
    assert not any(c.chunk_type == "question" for c in chunking.children)


def test_heading_updates_section_path_and_is_included():
    blocks = [
        block("Chapter One", kind=BlockType.HEADING, page=1, metadata={"level": 1}),
        block("A paragraph about the first chapter.", page=1),
        block("Chapter Two", kind=BlockType.HEADING, page=2, metadata={"level": 1}),
        block("A paragraph about the second chapter.", page=2),
    ]
    chunking = build_chunks(result_with(blocks), options=SMALL, counter=COUNTER)
    sections = {child.section_path for child in chunking.children}
    assert "Chapter One" in sections
    assert "Chapter Two" in sections
    assert any("A paragraph about the first chapter." in child.text for child in chunking.children)


def test_table_rows_are_never_split_and_header_is_repeated():
    rows = [f"| item{index} | {index} |" for index in range(60)]
    table = "\n".join(["| Name | Score |", "| --- | --- |", *rows])
    extraction = result_with(
        [block(table, kind=BlockType.TABLE)]
    )
    options = ChunkingOptions(target_tokens=30, max_tokens=45, min_tokens=5, overlap_ratio=0)
    chunking = build_chunks(extraction, options=options, counter=COUNTER)
    assert len(chunking.children) > 1
    for child in chunking.children:
        assert "| Name | Score |" in child.text
        for line in child.text.splitlines():
            if line.startswith("| item"):
                assert line.count("|") == 3
    seen_rows = set()
    for child in chunking.children:
        for line in child.text.splitlines():
            if line.startswith("| item"):
                seen_rows.add(line)
    assert len(seen_rows) == 60


def test_parent_child_grouping_and_persistence(db):
    paragraph = " ".join(
        f"Fact {index} explains the subject in a clear and complete sentence." for index in range(30)
    )
    extraction = result_with(
        [
            block("Main Section", kind=BlockType.HEADING, page=1, metadata={"level": 1}, start=0, end=12),
            block(paragraph, page=1, start=14, end=14 + len(paragraph)),
        ]
    )
    document = Document.objects.create(
        filename="sample.txt",
        content_hash="a" * 64,
        file="documents/sample.txt",
        status=Document.Status.EXTRACTING,
    )
    chunking = chunk_document(document, extraction, options=SMALL, counter=COUNTER)
    document.refresh_from_db()

    rows = list(DocumentChunk.objects.filter(document=document).order_by("ordinal"))
    assert len(rows) == document.chunk_count + len(chunking.parents)
    assert document.stage == "chunked"
    assert document.progress == 30
    parents = [row for row in rows if row.is_parent]
    children = [row for row in rows if not row.is_parent]
    assert len(parents) == len(chunking.parents)
    assert len(children) == document.chunk_count
    assert any(child.parent_id == parents[0].id for child in children)
    assert all(child.normalized_text for child in children)
    assert all(child.strict_text for child in children)
    assert all(len(child.content_hash) == 64 for child in children)
    assert parents[0].metadata["retrieval_eligible"] is False
    assert parents[0].chunk_type == DocumentChunk.ChunkType.PARENT
    assert document.metadata["chunking"]["child_chunks"] == len(children)
    assert len({row.ordinal for row in rows}) == len(rows)

    # Re-chunking replaces, never duplicates.
    chunk_document(document, extraction, options=SMALL, counter=COUNTER)
    assert DocumentChunk.objects.filter(document=document).count() == len(rows)

    document.delete()
    assert DocumentChunk.objects.count() == 0


def test_chunk_offsets_pages_and_language(db):
    fa = "این یک پاراگراف فارسی است که باید بخشی از یک قطعه باشد."
    en = "This is an English paragraph that should be part of the same document."
    extraction = result_with(
        [
            block(fa, page=2, start=100, end=100 + len(fa), language="fa"),
            block(en, page=3, start=200, end=200 + len(en), language="en"),
        ],
        language="mixed",
    )
    document = Document.objects.create(
        filename="mixed.txt",
        content_hash="b" * 64,
        file="documents/mixed.txt",
    )
    chunking = chunk_document(
        document,
        extraction,
        options=ChunkingOptions(target_tokens=20, max_tokens=25, min_tokens=5, overlap_ratio=0),
        counter=COUNTER,
    )
    first = chunking.children[0]
    assert first.page_start == 2
    assert first.page_end == 2
    assert first.source_start == 100
    assert first.source_end == 100 + len(fa)
    assert first.language == "fa"
    second = chunking.children[-1]
    assert second.page_start == 3
    assert second.source_start == 200


def test_options_validation():
    with pytest.raises(ValueError):
        ChunkingOptions(target_tokens=10)
    with pytest.raises(ValueError):
        ChunkingOptions(target_tokens=400, max_tokens=300)
    with pytest.raises(ValueError):
        ChunkingOptions(overlap_ratio=0.9)
