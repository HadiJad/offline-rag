"""Evidence packing: budgets, truncation, dedup, labels and citations."""

from __future__ import annotations

import pytest

from apps.qa.context import (
    ContextBudgetError,
    build_context,
    truncate_text_to_tokens,
)
from tests.unit.qa_helpers import CharTokenBackend, make_hit, make_response


def test_build_context_labels_sources_and_keeps_exact_citation_quote():
    hit = make_hit(
        "The capital of France is Paris.",
        context="France is in Europe. The capital of France is Paris.",
        title="geo.pdf",
        page=7,
        section="Cities",
    )
    bundle = build_context(
        make_response([hit]),
        CharTokenBackend(context_size=4096),
        output_tokens=100,
        safety_tokens=10,
    )

    assert bundle.source_count == 1
    source = bundle.sources[0]
    assert source.label() == "S1"
    assert source.filename == "geo.pdf"
    assert source.page_start == 7
    assert source.section_path == "Cities"
    assert source.quote == "The capital of France is Paris."
    assert "France is in Europe." in bundle.evidence
    assert '[S1] file="geo.pdf" page=7 section="Cities"' in bundle.evidence
    assert source.citation()["document_id"] == hit.document_id
    assert bundle.tokens <= bundle.budget_tokens
    assert bundle.truncated is False
    assert bundle.dropped == []


def test_multiple_sources_get_stable_labels():
    hits = [
        make_hit("First passage.", chunk_id=1, title="a.pdf"),
        make_hit("Second passage.", chunk_id=2, title="b.pdf"),
    ]
    bundle = build_context(
        make_response(hits), CharTokenBackend(), output_tokens=100, safety_tokens=10
    )
    assert [source.label() for source in bundle.sources] == ["S1", "S2"]
    assert bundle.evidence.count("[S1]") == 1
    assert bundle.evidence.count("[S2]") == 1
    assert bundle.source(1).chunk_id == 1
    assert bundle.source(2).chunk_id == 2
    assert bundle.source(99) is None
    assert [item["source_index"] for item in bundle.citations()] == [1, 2]


def test_max_sources_drops_the_remainder_with_a_reason():
    hits = [make_hit(f"Passage number {index}.", chunk_id=index) for index in range(1, 4)]
    bundle = build_context(
        make_response(hits),
        CharTokenBackend(),
        output_tokens=100,
        safety_tokens=10,
        max_sources=2,
    )
    assert bundle.source_count == 2
    assert bundle.dropped == [
        {"chunk_id": 3, "reason": "max_sources", "document_id": 1}
    ]


def test_duplicate_and_empty_context_are_dropped_not_packed_twice():
    first = make_hit("A unique passage about treaties.", chunk_id=1)
    duplicate = make_hit("A unique passage about treaties.", chunk_id=2)
    empty = make_hit("", chunk_id=3, context="")
    bundle = build_context(
        make_response([first, duplicate, empty]),
        CharTokenBackend(),
        output_tokens=100,
        safety_tokens=10,
    )
    assert bundle.source_count == 1
    reasons = sorted(item["reason"] for item in bundle.dropped)
    assert reasons == ["duplicate_context", "empty"]


def test_long_source_is_truncated_at_a_word_boundary_with_warning():
    text = " ".join(["alpha", "beta", "gamma", "delta", "epsilon"] * 12)
    bundle = build_context(
        make_response([make_hit(text)]),
        CharTokenBackend(),
        output_tokens=100,
        safety_tokens=10,
        max_tokens=120,
    )
    source = bundle.sources[0]
    assert source.truncated is True
    assert source.text.endswith("…")
    assert len(source.text) < len(text)
    assert f"source_truncated: S{source.index}" in bundle.warnings
    assert bundle.truncated is True
    assert source.tokens <= bundle.budget_tokens


def test_no_fitting_evidence_raises_instead_of_sending_an_empty_prompt():
    with pytest.raises(ContextBudgetError, match="No retrieval hit fits"):
        build_context(
            make_response([make_hit("", context="")]),
            CharTokenBackend(),
            output_tokens=100,
            safety_tokens=10,
        )


def test_context_window_too_small_raises_a_clear_error():
    with pytest.raises(ContextBudgetError, match="too small for any evidence"):
        build_context(
            make_response([make_hit("Some evidence.")]),
            CharTokenBackend(context_size=20),
            output_tokens=10,
            safety_tokens=10,
        )
    with pytest.raises(ContextBudgetError, match="too small"):
        build_context(
            make_response([make_hit("Some evidence.")]),
            CharTokenBackend(),
            output_tokens=100,
            safety_tokens=10,
            max_tokens=10,
        )


def test_truncate_text_to_tokens_keeps_whole_words_and_reports_change():
    backend = CharTokenBackend()
    text = "alpha beta gamma delta"
    cut, truncated = truncate_text_to_tokens(text, backend, 15)
    assert truncated is True
    assert cut == "alpha beta …"
    assert backend.count_tokens(cut) <= 20
    same, changed = truncate_text_to_tokens("short", backend, 50)
    assert (same, changed) == ("short", False)
    assert truncate_text_to_tokens("", backend, 10) == ("", False)


def test_bundle_dict_contains_budget_and_dropped_details():
    bundle = build_context(
        make_response([make_hit("Evidence text.")]),
        CharTokenBackend(),
        output_tokens=64,
        safety_tokens=8,
    )
    data = bundle.as_dict()
    assert data["output_tokens"] == 64
    assert data["budget_tokens"] == 4096 - 64 - 8
    assert data["sources"][0]["label"] == "S1"
    assert data["sources"][0]["chunk_id"] == 1
    assert data["dropped"] == []
    assert data["warnings"] == []
