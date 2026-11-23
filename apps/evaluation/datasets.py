"""Gold-set loading/validation and deterministic corpus construction.

The evaluation corpus is built from the JSON gold set instead of uploaded files
so retrieval quality is reproducible and the fixtures stay tiny.  Each block
becomes one child chunk with real normalization forms and real metadata, then
the normal indexing path produces FTS and FAISS rows.  No network, OCR or
document parsing is involved.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from apps.documents.models import Document, DocumentChunk
from apps.nlp.normalize import make_text_forms
from apps.nlp.tokenize import tokenize_words
from apps.retrieval.embeddings import EmbeddingBackend
from apps.retrieval.faiss_store import FaissChunkStore
from apps.retrieval.indexing import index_document

SUPPORTED_LANGUAGES = frozenset({"fa", "ar", "en", "mixed"})
BLOCK_KINDS = frozenset({"text", "question"})
EXAM_FORMATS = frozenset({"multiple_choice", "true_false", "fill_blank", "descriptive"})
MAX_PAGE = 100000


class GoldSetError(ValueError):
    """The gold set is missing required data or is internally inconsistent."""


@dataclass(frozen=True)
class GoldBlock:
    kind: str
    text: str
    section: str = ""
    page: int | None = None
    metadata: dict = field(default_factory=dict)


@dataclass(frozen=True)
class GoldDocument:
    id: str
    filename: str
    language: str
    blocks: tuple[GoldBlock, ...]


@dataclass(frozen=True)
class RetrievalItem:
    id: str
    language: str
    question: str
    document: str
    evidence: str
    answer_terms: tuple[str, ...] = ()
    requires_dense: bool = False


@dataclass(frozen=True)
class UnanswerableItem:
    id: str
    language: str
    question: str
    note: str = ""


@dataclass(frozen=True)
class ExamItem:
    id: str
    language: str
    question: str
    format: str
    expected: str = ""
    expect_match: bool = True
    note: str = ""


@dataclass(frozen=True)
class GoldSet:
    version: int
    license: str
    description: str
    documents: tuple[GoldDocument, ...]
    retrieval: tuple[RetrievalItem, ...]
    unanswerable: tuple[UnanswerableItem, ...]
    exam: tuple[ExamItem, ...]
    source_path: Path | None = None

    @property
    def block_count(self) -> int:
        return sum(len(document.blocks) for document in self.documents)


@dataclass
class EvaluationCorpus:
    """Documents created for one evaluation run, keyed by gold-set id."""

    gold: GoldSet
    documents: dict[str, Document]
    chunk_count: int
    embedding_backend: EmbeddingBackend | None = None

    @property
    def document_ids(self) -> tuple[int, ...]:
        return tuple(document.pk for document in self.documents.values())


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise GoldSetError(message)


def _text(value: Any, where: str) -> str:
    _require(isinstance(value, str) and bool(value.strip()), f"{where} must be a non-empty string")
    return value.strip()


def _optional_text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _id(value: Any, where: str) -> str:
    result = _text(value, where)
    _require(len(result) <= 120, f"{where} is too long")
    return result


def _language(value: Any, where: str) -> str:
    result = _text(value, where).lower()
    _require(result in SUPPORTED_LANGUAGES, f"{where} must be one of {sorted(SUPPORTED_LANGUAGES)}")
    return result


def _page(value: Any, where: str) -> int | None:
    if value is None:
        return None
    _require(isinstance(value, int) and not isinstance(value, bool), f"{where} must be an integer")
    _require(1 <= value <= MAX_PAGE, f"{where} is out of range")
    return int(value)


def _options(value: Any, where: str) -> list[dict]:
    _require(isinstance(value, list) and len(value) >= 2, f"{where}.options needs at least two options")
    options: list[dict] = []
    labels: set[str] = set()
    for index, raw in enumerate(value):
        _require(isinstance(raw, dict), f"{where}.options[{index}] must be an object")
        label = _text(raw.get("label"), f"{where}.options[{index}].label")
        text = _text(raw.get("text"), f"{where}.options[{index}].text")
        _require(label not in labels, f"{where} has duplicate option label {label!r}")
        labels.add(label)
        options.append({"label": label, "text": text})
    return options


def _block(raw: Any, where: str) -> GoldBlock:
    _require(isinstance(raw, dict), f"{where} must be an object")
    kind = _text(raw.get("kind"), f"{where}.kind")
    _require(kind in BLOCK_KINDS, f"{where}.kind must be one of {sorted(BLOCK_KINDS)}")
    text = _text(raw.get("text"), f"{where}.text")
    section = _optional_text(raw.get("section"))
    page = _page(raw.get("page"), f"{where}.page")
    metadata_raw = raw.get("metadata") or {}
    _require(isinstance(metadata_raw, dict), f"{where}.metadata must be an object")
    metadata = dict(metadata_raw)
    if kind == "question":
        question_format = _text(
            metadata.get("question_format"), f"{where}.metadata.question_format"
        )
        _require(
            question_format in EXAM_FORMATS,
            f"{where}.metadata.question_format must be one of {sorted(EXAM_FORMATS)}",
        )
        _text(metadata.get("answer"), f"{where}.metadata.answer")
        if question_format == "multiple_choice":
            metadata["options"] = _options(metadata.get("options"), where)
            metadata["option_count"] = len(metadata["options"])
        metadata["has_answer"] = True
        metadata["question_format"] = question_format
    return GoldBlock(kind=kind, text=text, section=section, page=page, metadata=metadata)


def _document(raw: Any, where: str) -> GoldDocument:
    _require(isinstance(raw, dict), f"{where} must be an object")
    doc_id = _id(raw.get("id"), f"{where}.id")
    filename = _text(raw.get("filename"), f"{where}.filename")
    language = _language(raw.get("language"), f"{where}.language")
    blocks_raw = raw.get("blocks")
    _require(isinstance(blocks_raw, list) and blocks_raw, f"{where}.blocks must be a non-empty list")
    blocks = tuple(
        _block(block, f"{where}.blocks[{index}]") for index, block in enumerate(blocks_raw)
    )
    return GoldDocument(
        id=doc_id, filename=filename, language=language, blocks=blocks
    )


def load_gold_set(path: str | Path) -> GoldSet:
    """Load and validate a gold-set JSON document."""

    source = Path(path)
    try:
        raw = json.loads(source.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise GoldSetError(f"gold set not found: {source}") from exc
    except json.JSONDecodeError as exc:
        raise GoldSetError(f"gold set is not valid JSON: {exc}") from exc
    _require(isinstance(raw, dict), "gold set must be a JSON object")

    version = raw.get("version")
    _require(
        isinstance(version, int) and not isinstance(version, bool) and version >= 1,
        "version must be a positive integer",
    )
    license_name = _text(raw.get("license"), "license")
    description = _optional_text(raw.get("description"))

    documents_raw = raw.get("documents")
    _require(isinstance(documents_raw, list) and documents_raw, "documents must be a non-empty list")
    documents = tuple(
        _document(item, f"documents[{index}]")
        for index, item in enumerate(documents_raw)
    )

    document_ids: set[str] = set()
    filenames: set[str] = set()
    for index, document in enumerate(documents):
        _require(document.id not in document_ids, f"documents[{index}].id {document.id!r} is duplicated")
        normalized_filename = document.filename.casefold()
        _require(
            normalized_filename not in filenames,
            f"documents[{index}].filename {document.filename!r} is duplicated",
        )
        document_ids.add(document.id)
        filenames.add(normalized_filename)

    retrieval_raw = raw.get("retrieval") or []
    _require(isinstance(retrieval_raw, list), "retrieval must be a list")
    retrieval: list[RetrievalItem] = []
    for index, item in enumerate(retrieval_raw):
        where = f"retrieval[{index}]"
        _require(isinstance(item, dict), f"{where} must be an object")
        item_id = _id(item.get("id"), f"{where}.id")
        language = _language(item.get("language"), f"{where}.language")
        question = _text(item.get("question"), f"{where}.question")
        document = _text(item.get("document"), f"{where}.document")
        _require(document in document_ids, f"{where}.document {document!r} does not exist")
        evidence = _text(item.get("evidence"), f"{where}.evidence")
        _require(len(evidence) >= 6, f"{where}.evidence is too short to identify a passage")
        raw_terms = item.get("answer_terms") or []
        _require(isinstance(raw_terms, list), f"{where}.answer_terms must be a list")
        answer_terms = tuple(
            _text(term, f"{where}.answer_terms[{term_index}]")
            for term_index, term in enumerate(raw_terms)
        )
        requires_dense = item.get("requires_dense", False)
        _require(isinstance(requires_dense, bool), f"{where}.requires_dense must be a boolean")
        retrieval.append(
            RetrievalItem(
                id=item_id,
                language=language,
                question=question,
                document=document,
                evidence=evidence,
                answer_terms=answer_terms,
                requires_dense=requires_dense,
            )
        )

    unanswerable_raw = raw.get("unanswerable") or []
    _require(isinstance(unanswerable_raw, list), "unanswerable must be a list")
    unanswerable: list[UnanswerableItem] = []
    for index, item in enumerate(unanswerable_raw):
        where = f"unanswerable[{index}]"
        _require(isinstance(item, dict), f"{where} must be an object")
        unanswerable.append(
            UnanswerableItem(
                id=_id(item.get("id"), f"{where}.id"),
                language=_language(item.get("language"), f"{where}.language"),
                question=_text(item.get("question"), f"{where}.question"),
                note=_optional_text(item.get("note")),
            )
        )

    exam_raw = raw.get("exam") or []
    _require(isinstance(exam_raw, list), "exam must be a list")
    exam: list[ExamItem] = []
    for index, item in enumerate(exam_raw):
        where = f"exam[{index}]"
        _require(isinstance(item, dict), f"{where} must be an object")
        question_format = _text(item.get("format"), f"{where}.format")
        _require(
            question_format in EXAM_FORMATS,
            f"{where}.format must be one of {sorted(EXAM_FORMATS)}",
        )
        expect_match = item.get("expect_match", True)
        _require(isinstance(expect_match, bool), f"{where}.expect_match must be a boolean")
        expected = _optional_text(item.get("expected"))
        if expect_match:
            _text(expected, f"{where}.expected")
        exam.append(
            ExamItem(
                id=_id(item.get("id"), f"{where}.id"),
                language=_language(item.get("language"), f"{where}.language"),
                question=_text(item.get("question"), f"{where}.question"),
                format=question_format,
                expected=expected,
                expect_match=expect_match,
                note=_optional_text(item.get("note")),
            )
        )

    all_ids = [item.id for item in retrieval] + [item.id for item in unanswerable] + [
        item.id for item in exam
    ]
    _require(len(all_ids) == len(set(all_ids)), "item ids must be unique across all sections")
    _require(
        bool(retrieval) or bool(unanswerable) or bool(exam),
        "gold set has no questions to evaluate",
    )

    return GoldSet(
        version=version,
        license=license_name,
        description=description,
        documents=documents,
        retrieval=tuple(retrieval),
        unanswerable=tuple(unanswerable),
        exam=tuple(exam),
        source_path=source,
    )


def _content_hash(document: GoldDocument) -> str:
    payload = json.dumps(
        [
            {
                "kind": block.kind,
                "text": block.text,
                "section": block.section,
                "page": block.page,
                "metadata": block.metadata,
            }
            for block in document.blocks
        ],
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_corpus(
    gold: GoldSet,
    *,
    embedding_backend: EmbeddingBackend | None = None,
    faiss_store: FaissChunkStore | None = None,
) -> EvaluationCorpus:
    """Create READY documents and indexes from the gold set."""

    documents: dict[str, Document] = {}
    chunk_count = 0
    for gold_document in gold.documents:
        digest = _content_hash(gold_document)
        document = Document.objects.create(
            filename=gold_document.filename,
            content_hash=digest,
            file=f"evaluation/{digest[:12]}-{gold_document.filename}",
            file_size=sum(len(block.text.encode("utf-8")) for block in gold_document.blocks),
            mime_type="text/plain",
            extension="txt",
            status=Document.Status.EXTRACTING,
            stage="evaluation",
            language=gold_document.language,
            page_count=max(
                (block.page or 1 for block in gold_document.blocks), default=1
            ),
        )
        children: list[DocumentChunk] = []
        for ordinal, block in enumerate(gold_document.blocks):
            forms = make_text_forms(block.text)
            chunk = DocumentChunk.objects.create(
                document=document,
                ordinal=ordinal,
                text=forms.display,
                normalized_text=forms.search.text,
                strict_text=forms.strict.text,
                language=gold_document.language,
                chunk_type=(
                    DocumentChunk.ChunkType.QUESTION
                    if block.kind == "question"
                    else DocumentChunk.ChunkType.TEXT
                ),
                page_start=block.page,
                page_end=block.page,
                section_path=block.section,
                source_start=0,
                source_end=len(forms.display),
                content_hash=hashlib.sha256(block.text.encode("utf-8")).hexdigest(),
                token_count=len(tokenize_words(block.text)),
                metadata=dict(block.metadata),
                parent=None,
                is_parent=False,
            )
            children.append(chunk)
        Document.objects.filter(pk=document.pk).update(
            chunk_count=len(children), progress=100
        )
        index_document(
            document,
            embedding_backend=embedding_backend,
            faiss_store=faiss_store,
            use_dense=embedding_backend is not None,
        )
        documents[gold_document.id] = document
        chunk_count += len(children)
    return EvaluationCorpus(
        gold=gold,
        documents=documents,
        chunk_count=chunk_count,
        embedding_backend=embedding_backend,
    )


__all__ = [
    "ExamItem",
    "EvaluationCorpus",
    "GoldBlock",
    "GoldDocument",
    "GoldSet",
    "GoldSetError",
    "RetrievalItem",
    "UnanswerableItem",
    "build_corpus",
    "load_gold_set",
]
