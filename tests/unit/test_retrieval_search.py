"""Indexing, hybrid search, scope filters and citation context (M7)."""

from __future__ import annotations

import hashlib

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings

from apps.documents.models import Document, DocumentChunk
from apps.documents.services import register_upload
from apps.ingestion.chunking import ChunkDraft, ChunkingResult, persist_chunks
from apps.nlp.normalize import make_text_forms
from apps.retrieval import fts
from apps.retrieval.embeddings import HashingEmbeddingBackend
from apps.retrieval.faiss_store import FaissChunkStore
from apps.retrieval.indexing import index_document
from apps.retrieval.rerank import HeuristicReranker
from apps.retrieval.search import RetrievalFilters, search_documents
from tests.unit.retrieval_helpers import build_document


def _backend(dimension: int = 128) -> HashingEmbeddingBackend:
    return HashingEmbeddingBackend(dimension)


@pytest.mark.django_db
def test_index_document_builds_hybrid_index_and_search_survives_variants():
    backend = _backend()
    built = build_document(
        "history.txt",
        [
            "می\u200cخواهم دربارهٔ کتاب‌های تاریخی بدانم. سال ۱۲۳۴ برای این موضوع مهم است.",
            "پادشاهان ایران در دورهٔ صفویه حکومت می‌کردند.",
        ],
        language="fa",
    )
    result = index_document(built.document, embedding_backend=backend)
    assert result.mode == "hybrid"
    assert result.lexical_count == 2
    assert result.dense_count == 2
    built.document.refresh_from_db()
    assert built.document.status == Document.Status.READY
    assert built.document.progress == 100
    assert built.document.indexed_at is not None
    assert built.document.metadata["retrieval"]["mode"] == "hybrid"
    for chunk in built.chunks:
        chunk.refresh_from_db()
        assert chunk.fts_rowid == chunk.pk
        assert chunk.embedding_id == chunk.pk

    filters = RetrievalFilters(document_ids=(built.document.pk,))
    reranker = HeuristicReranker()
    for query in ("کتاب", "كتاب", "کِتَاب", "می خواهم", "می\u200cخواهم", "1234", "۱۲۳۴"):
        response = search_documents(
            query,
            filters=filters,
            embedding_backend=backend,
            reranker=reranker,
        )
        assert response.hits, f"no hybrid hit for {query!r}"
        assert response.hits[0].document_id == built.document.pk
        assert response.hits[0].citation.quote
        assert response.mode == "hybrid"
        assert response.evidence_sufficient is True
        assert response.hits[0].rerank_score is not None
        assert response.hits[0].dense_score is not None
        assert response.hits[0].lexical_score is not None


@pytest.mark.django_db
def test_scope_filters_none_all_and_empty_none():
    backend = _backend()
    first = build_document("first.txt", ["کتاب اول درباره تاریخ است."])
    second = build_document("second.txt", ["کتاب دوم درباره جغرافیا است."])
    index_document(first.document, embedding_backend=backend)
    index_document(second.document, embedding_backend=backend)
    reranker = HeuristicReranker()

    everything = search_documents(
        "کتاب", embedding_backend=backend, reranker=reranker, top_k=10
    )
    assert {hit.document_id for hit in everything.hits} == {
        first.document.pk,
        second.document.pk,
    }

    scoped = search_documents(
        "کتاب",
        filters=RetrievalFilters(document_ids=(first.document.pk,)),
        embedding_backend=backend,
        reranker=reranker,
    )
    assert scoped.hits
    assert {hit.document_id for hit in scoped.hits} == {first.document.pk}

    empty = search_documents(
        "کتاب",
        filters=RetrievalFilters(document_ids=()),
        embedding_backend=backend,
        reranker=reranker,
    )
    assert empty.hits == []
    assert empty.refusal_reason == "empty_document_scope"
    assert empty.evidence_sufficient is False


@pytest.mark.django_db
def test_scope_filters_multiple_documents_excludes_others():
    backend = _backend()
    selected_one = build_document("one.txt", ["کتاب اول درباره تاریخ است."])
    selected_two = build_document("two.txt", ["کتاب دوم درباره جغرافیا است."])
    excluded = build_document("three.txt", ["کتاب سوم درباره هنر است."])
    for built in (selected_one, selected_two, excluded):
        index_document(built.document, embedding_backend=backend)

    scoped = search_documents(
        "کتاب",
        filters=RetrievalFilters(
            document_ids=(selected_one.document.pk, selected_two.document.pk)
        ),
        embedding_backend=backend,
        reranker=HeuristicReranker(),
        top_k=10,
    )
    document_ids = {hit.document_id for hit in scoped.hits}
    assert scoped.hits
    assert document_ids == {selected_one.document.pk, selected_two.document.pk}
    assert excluded.document.pk not in document_ids


@pytest.mark.django_db
def test_not_found_has_zero_confidence_and_refuses():
    backend = _backend()
    built = build_document("facts.txt", ["The capital of France is Paris."], language="en")
    index_document(built.document, embedding_backend=backend)
    response = search_documents(
        "zzzz-unrelated-token",
        filters=RetrievalFilters(document_ids=(built.document.pk,)),
        embedding_backend=backend,
        reranker=HeuristicReranker(),
    )
    assert response.evidence_sufficient is False
    assert response.confidence < 0.35
    assert response.refusal_reason in {"no_results", "query_terms_not_found", "low_confidence"}
    assert all(hit.coverage == 0 for hit in response.hits)


@pytest.mark.django_db
def test_lexical_only_mode_is_explicit_and_never_auto_hashes(tmp_path):
    with override_settings(
        RETRIEVAL_EMBEDDING_BACKEND="disabled",
        RETRIEVAL_RERANKER_BACKEND="disabled",
        EMBEDDING_MODEL_PATH=str(tmp_path / "missing"),
    ):
        built = build_document("lexical.txt", ["کتابخانهٔ عمومی شهر باز است."])
        result = index_document(built.document)
        built.document.refresh_from_db()
        assert result.mode == "lexical_only"
        assert result.dense_count == 0
        assert built.document.status == Document.Status.READY
        assert built.document.metadata["retrieval"]["dense"] is None
        assert any("lexical_only" in warning for warning in result.warnings)
        assert not FaissChunkStore().exists()

        response = search_documents(
            "کتابخانه", filters=RetrievalFilters(document_ids=(built.document.pk,))
        )
        assert response.hits
        assert response.mode == "lexical_only"
        assert response.hits[0].dense_score is None
        assert any("lexical_only" in warning for warning in response.warnings)


@pytest.mark.django_db
def test_parent_context_is_expanded_within_budget_and_citation_quote_stays_exact():
    backend = _backend()
    built = build_document(
        "section.txt",
        ["این جملهٔ فرزند دربارهٔ کشف تازه است."],
        language="fa",
    )
    child = built.chunks[0]
    parent_text = (
        "بخش تاریخ علم\n\n"
        "این بخش دربارهٔ دانشمندان گذشته و کشف‌های آنان است. "
        "متن والد برای زمینهٔ پاسخ استفاده می‌شود و نباید نقل قول را تغییر دهد."
    )
    parent = DocumentChunk.objects.create(
        document=built.document,
        ordinal=child.ordinal + 1,
        text=parent_text,
        normalized_text=make_text_forms(parent_text).search.text,
        strict_text=make_text_forms(parent_text).strict.text,
        language="fa",
        chunk_type=DocumentChunk.ChunkType.PARENT,
        section_path="تاریخ علم",
        content_hash=hashlib.sha256(parent_text.encode()).hexdigest(),
        token_count=40,
        is_parent=True,
        metadata={"retrieval_eligible": False},
    )
    child.parent = parent
    child.save(update_fields=["parent"])
    index_document(built.document, embedding_backend=backend)

    response = search_documents(
        "کشف تازه",
        filters=RetrievalFilters(document_ids=(built.document.pk,)),
        embedding_backend=backend,
        reranker=HeuristicReranker(),
    )
    assert response.hits
    hit = response.hits[0]
    assert hit.chunk_id == child.pk
    assert hit.text == "این جملهٔ فرزند دربارهٔ کشف تازه است."
    assert hit.context == parent.text
    assert parent.pk in hit.context_chunk_ids
    assert hit.citation.quote == hit.text
    assert hit.citation.section_path == child.section_path or hit.citation.section_path == ""


@pytest.mark.django_db
def test_reindex_is_idempotent_and_delete_or_dense_disable_removes_vectors():
    backend = _backend()
    built = build_document("cleanup.txt", ["متن کوتاه برای آزمون پاک‌سازی نمایه."])
    index_document(built.document, embedding_backend=backend)
    store = FaissChunkStore()
    first_count = store.count()
    assert first_count == 1

    index_document(built.document, embedding_backend=backend)
    assert FaissChunkStore().count() == first_count
    assert fts.count_rows() == 1

    index_document(built.document, use_dense=False)
    built.document.refresh_from_db()
    built.chunks[0].refresh_from_db()
    assert built.document.metadata["retrieval"]["mode"] == "lexical_only"
    assert built.chunks[0].embedding_id is None
    assert FaissChunkStore().count() == 0
    assert fts.count_rows() == 1

    index_document(built.document, embedding_backend=backend)
    built.document.delete()
    assert fts.count_rows() == 0
    assert FaissChunkStore().count() == 0


@pytest.mark.django_db
def test_search_does_not_return_unready_or_parent_chunks():
    backend = _backend()
    ready = build_document("ready.txt", ["متن آماده دربارهٔ موضوع."])
    unready = build_document(
        "unready.txt", ["متن آماده‌نشده دربارهٔ موضوع."], status=Document.Status.UPLOADED
    )
    index_document(ready.document, embedding_backend=backend)
    fts.upsert_chunks(unready.chunks)
    parent = DocumentChunk.objects.create(
        document=ready.document,
        ordinal=99,
        text="متن والد",
        normalized_text="متن والد",
        strict_text="متن والد",
        language="fa",
        chunk_type=DocumentChunk.ChunkType.PARENT,
        content_hash=hashlib.sha256(b"parent").hexdigest(),
        is_parent=True,
    )
    fts.upsert_chunks([parent])

    response = search_documents(
        "موضوع", embedding_backend=backend, reranker=HeuristicReranker(), top_k=10
    )
    assert response.hits
    assert {hit.document_id for hit in response.hits} == {ready.document.pk}
    assert all(hit.chunk_id != parent.pk for hit in response.hits)


@pytest.mark.django_db
def test_upload_replacement_removes_old_index_rows_and_metadata():
    backend = _backend()
    built = build_document("replace.txt", ["متن قدیمی دربارهٔ تاریخ ایران."])
    index_document(built.document, embedding_backend=backend)
    assert fts.count_rows() == 1
    assert FaissChunkStore().count() == 1
    old_ids = set(built.document.chunks.values_list("id", flat=True))

    result = register_upload(
        SimpleUploadedFile(
            "replace.txt",
            "جملهٔ تازه دربارهٔ جغرافیا و شهرها.".encode(),
            content_type="text/plain",
        ),
        original_name="replace.txt",
    )

    assert result.replaced is True
    document = result.document
    document.refresh_from_db()
    assert document.pk == built.document.pk
    assert document.version == 2
    assert document.status == Document.Status.UPLOADED
    assert document.indexed_at is None
    assert "retrieval" not in document.metadata
    assert document.chunks.count() == 0
    assert fts.count_rows() == 0
    assert not (set(document.chunks.values_list("id", flat=True)) & old_ids)
    assert FaissChunkStore().count() == 0
    response = search_documents(
        "جغرافیا",
        filters=RetrievalFilters(document_ids=(document.pk,)),
        embedding_backend=backend,
        reranker=HeuristicReranker(),
    )
    assert response.hits == []
    assert response.refusal_reason == "no_indexed_chunks"


@pytest.mark.django_db
def test_rechunking_removes_old_index_rows_before_reindex():
    backend = _backend()
    built = build_document("rechunk.txt", ["متن نخست دربارهٔ تاریخ ایران."])
    index_document(built.document, embedding_backend=backend)
    old_ids = set(built.document.chunks.values_list("id", flat=True))
    assert fts.count_rows() == 1
    assert FaissChunkStore().count() == 1

    draft = ChunkDraft(text="متن تازه دربارهٔ جغرافیا.", language="fa", token_count=5)
    chunking = ChunkingResult(
        orphan_children=[draft],
        stats={"child_chunks": 1, "parent_chunks": 0},
    )
    persist_chunks(built.document, chunking, progress=65)

    built.document.refresh_from_db()
    assert built.document.indexed_at is None
    assert "retrieval" not in built.document.metadata
    new_ids = set(built.document.chunks.values_list("id", flat=True))
    assert len(new_ids) == 1
    assert new_ids.isdisjoint(old_ids)
    assert fts.count_rows() == 0
    assert FaissChunkStore().count() == 0

    # A fresh index makes the new chunk retrievable and the old text gone.
    index_document(built.document, embedding_backend=backend)
    response = search_documents(
        "جغرافیا",
        filters=RetrievalFilters(document_ids=(built.document.pk,)),
        embedding_backend=backend,
        reranker=HeuristicReranker(),
    )
    assert response.hits
    assert response.hits[0].chunk_id in new_ids
    old = search_documents(
        "نخست",
        filters=RetrievalFilters(document_ids=(built.document.pk,)),
        embedding_backend=backend,
        reranker=HeuristicReranker(),
    )
    assert old.evidence_sufficient is False
    assert all(hit.coverage == 0 for hit in old.hits)
    assert old.refusal_reason in {"no_results", "query_terms_not_found", "low_confidence"}

