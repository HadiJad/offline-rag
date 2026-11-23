"""Shared builders for retrieval/indexing tests."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from apps.documents.models import Document, DocumentChunk
from apps.nlp.normalize import make_text_forms
from apps.nlp.tokenize import tokenize_words


@dataclass
class BuiltDocument:
    document: Document
    chunks: list[DocumentChunk]

    @property
    def children(self) -> list[DocumentChunk]:
        return [chunk for chunk in self.chunks if not chunk.is_parent]


def build_document(
    name: str,
    texts: list[str],
    *,
    language: str = "fa",
    status: str = Document.Status.EXTRACTING,
    chunk_type: str = DocumentChunk.ChunkType.TEXT,
    parent: DocumentChunk | None = None,
    metadata: dict | None = None,
) -> BuiltDocument:
    digest = hashlib.sha256(f"{name}:{'|'.join(texts)}".encode()).hexdigest()
    document = Document.objects.create(
        filename=name,
        content_hash=digest,
        file=f"documents/{digest[:8]}-{name}",
        status=status,
        language=language,
    )
    chunks: list[DocumentChunk] = []
    ordinal = 0
    if parent is not None:
        chunks.append(parent)
        ordinal = parent.ordinal + 1
    for index, text in enumerate(texts):
        forms = make_text_forms(text)
        chunk = DocumentChunk.objects.create(
            document=document,
            ordinal=ordinal + index,
            text=forms.display,
            normalized_text=forms.search.text,
            strict_text=forms.strict.text,
            language=language,
            chunk_type=chunk_type,
            content_hash=hashlib.sha256(text.encode()).hexdigest(),
            token_count=len(tokenize_words(text)),
            parent=parent,
            is_parent=False,
            metadata=dict(metadata or {}),
        )
        chunks.append(chunk)
    return BuiltDocument(document=document, chunks=chunks)
