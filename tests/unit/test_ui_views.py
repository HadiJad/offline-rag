"""Milestone 10 UI tests: pages, JSON APIs, SSE, settings and Exit contract."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.sessions.backends.db import SessionStore
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings
from django.urls import reverse

from apps.documents.models import Document, DocumentChunk
from apps.ingestion.models import IngestionJob
from apps.llm import registry
from apps.qa.models import Conversation, QATurn
from apps.ui import views
from config import runtime_preferences

PERSIAN_TEXT = "پایتخت ایران تهران است.\nاین جملهٔ دوم است.\n".encode()


def make_document(name="notes.txt", content=PERSIAN_TEXT, status=Document.Status.READY):
    document = Document.objects.create(
        filename=name,
        normalized_filename=name.lower(),
        content_hash="a" * 64,
        file=f"documents/{name}",
        file_size=len(content),
        mime_type="text/plain",
        extension="txt",
        status=status,
        stage="ready" if status == Document.Status.READY else "upload",
        progress=100 if status == Document.Status.READY else 0,
        page_count=1,
        chunk_count=2,
    )
    return document


def make_chunk(document, text="پایتخت ایران تهران است.", ordinal=1):
    return DocumentChunk.objects.create(
        document=document,
        ordinal=ordinal,
        text=text,
        normalized_text=text,
        strict_text=text,
        language="fa",
        chunk_type=DocumentChunk.ChunkType.TEXT,
        page_start=1,
        page_end=1,
        content_hash=f"chunk-{document.pk}-{ordinal}",
        token_count=8,
    )


def scripted_pipeline(monkeypatch, events, answer=None):
    class Pipeline:
        def __init__(self, conversation=None):
            self.conversation = conversation

        def stream_answer(self, *args, **kwargs):
            yield from events

        def answer(self, *args, **kwargs):
            return answer

    monkeypatch.setattr(views, "_build_pipeline", lambda conversation: Pipeline(conversation))
    return Pipeline


def sse_payload(response):
    return b"".join(response.streaming_content).decode("utf-8")


# ---------------------------------------------------------------------------
# Pages, language and theme
# ---------------------------------------------------------------------------
@pytest.mark.django_db
def test_documents_page_renders_embedded_library_and_scope_controls():
    document = make_document()
    response = Client().get(reverse("ui:documents"))
    assert response.status_code == 200
    body = response.content.decode()
    assert "notes.txt" in body
    assert 'id="initial-documents"' in body
    assert 'name="scope-mode"' in body
    assert 'value="all"' in body
    assert 'value="selected"' in body
    assert 'value="none"' in body
    assert '<div class="scope-selection" id="scope-selection">' in body
    assert "Start chat" in body
    assert "Chat with this scope" not in body
    assert "data-upload-url" in body
    assert "documents.js" in body
    assert document.pk


@pytest.mark.django_db
def test_documents_page_selected_scope_has_per_document_enable_controls_and_persian_label():
    make_document()
    client = Client()
    client.post(
        reverse("ui:set_language"),
        {"language": "fa", "next": reverse("ui:documents")},
    )
    body = client.get(reverse("ui:documents")).content.decode()
    assert "شروع گفتگو" in body
    assert "گفتگو با این دامنه" not in body
    assert "یک یا چند سند آماده را در ادامه برای جست‌وجو و گفتگو فعال کنید." in body
    assert '<div class="scope-selection" id="scope-selection">' in body

    script = (Path(settings.BASE_DIR) / "static" / "js" / "documents.js").read_text(
        encoding="utf-8"
    )
    assert "scopeToggleButton" in script
    assert '"toggle-scope"' in script
    assert "enabledScopeIds" in script
    assert "docs.scope_enable_document" in script
    assert "docs.scope_disable_document" in script
    assert "scope-led-dot" in script
    assert "is-scope-on" in script
    assert "is-scope-off" in script
    assert 'data-scope-state' in script
    assert "if (!document.ready) return null;" in script
    # One declaration in the card header and one in the table action cell.
    assert script.count("const scopeToggle = scopeToggleButton(document);") == 2

    css = (Path(settings.BASE_DIR) / "static" / "css" / "app.css").read_text(
        encoding="utf-8"
    )
    assert ".document-card.is-scope-on" in css
    assert ".document-card.is-scope-off" in css
    assert "border-right-color: var(--good)" in css
    assert "border-right-color: var(--danger)" in css
    assert ".scope-led.is-enabled .scope-led-dot" in css
    assert ".scope-led.is-disabled .scope-led-dot" in css


@pytest.mark.django_db
def test_chat_page_renders_existing_turns_and_sources():
    conversation = Conversation.objects.create(title="Persian question", session_key="")
    QATurn.objects.create(
        conversation=conversation,
        sequence=1,
        question="پایتخت ایران چیست؟",
        answer="پایتخت ایران تهران است.",
        mode=QATurn.Mode.GROUNDED,
        status=QATurn.Status.ANSWERED,
        grounded=True,
        verified=True,
        sources=[
            {
                "source_index": 1,
                "label": "S1",
                "document_id": 4,
                "filename": "notes.txt",
                "chunk_id": 9,
                "page_start": 1,
                "page_end": 1,
                "section_path": "بخش یک",
                "quote": "پایتخت ایران تهران است.",
            }
        ],
    )
    response = Client().get(reverse("ui:chat_conversation", args=[conversation.pk]))
    assert response.status_code == 200
    body = response.content.decode()
    assert "پایتخت ایران چیست؟" in body
    assert "پایتخت ایران تهران است." in body
    assert "data-source-document=\"4\"" in body
    assert "data-source-chunk=\"9\"" in body
    assert "data-copy-question" in body
    assert "data-copy-answer" in body
    assert "data-copy-sources" in body
    assert '<details class="sources">' in body
    assert '<summary class="sources-head"' in body
    assert 'class="sources-summary"' in body
    assert (
        '<button class="icon-button icon-button-small copy-button" type="button" '
        "data-copy-question title="
    ) in body
    assert (
        '<button class="icon-button icon-button-small copy-button" type="button" '
        "data-copy-answer title="
    ) in body
    assert (
        '<button class="icon-button icon-button-small copy-button" type="button" '
        "data-copy-sources title="
    ) in body
    assert '<button class="text-button" type="button" data-copy' not in body
    assert 'id="chat-form"' in body
    assert 'id="stop-button"' in body
    assert 'id="chat-model-select"' in body
    assert 'id="model-connection"' in body
    assert 'class="composer-footer"' in body
    assert body.index('id="question-input"') < body.index('id="chat-model-select"')
    assert 'data-chat-model-url="' in body
    assert "chat-models" in body


@pytest.mark.django_db
def test_set_language_switches_rtl_and_back_to_ltr():
    client = Client()
    response = client.post(
        reverse("ui:set_language"),
        {"language": "fa", "next": reverse("ui:home")},
    )
    assert response.status_code == 302
    assert response.cookies[settings.LANGUAGE_COOKIE_NAME].value == "fa"

    response = client.get(reverse("ui:home"))
    body = response.content.decode()
    assert '<html lang="fa" dir="rtl">' in body
    assert "پرسش و پاسخ آفلاین اسناد" in body

    client.post(reverse("ui:set_language"), {"language": "en", "next": "/"})
    body = client.get(reverse("ui:home")).content.decode()
    assert '<html lang="en" dir="ltr">' in body


def test_set_language_rejects_unknown_value():
    response = Client().post(reverse("ui:set_language"), {"language": "de"})
    assert response.status_code == 400
    assert response.json()["error"] == "invalid_language"


@pytest.mark.django_db
def test_theme_no_flash_script_precedes_stylesheet_and_static_assets_are_local():
    body = Client().get(reverse("ui:home")).content.decode()
    script = body.index("offline-rag-theme")
    stylesheet = body.index("css/app.css")
    assert script < stylesheet
    assert "prefers-color-scheme: dark" in body
    css = (Path(settings.BASE_DIR) / "static" / "css" / "app.css").read_text(encoding="utf-8")
    assert '@font-face' in css
    assert "../fonts/Vazirmatn-Regular.ttf" in css
    assert "../fonts/NotoNaskhArabic-Regular.ttf" in css
    assert "http://" not in css and "https://" not in css
    theme = (Path(settings.BASE_DIR) / "static" / "js" / "theme.js").read_text(encoding="utf-8")
    assert "localStorage" in theme
    assert "offline-rag-theme" not in theme  # key comes from common.js


@pytest.mark.django_db
def test_settings_page_renders_safe_fields_and_llm_status():
    response = Client().get(reverse("ui:settings"))
    body = response.content.decode()
    assert response.status_code == 200
    assert "setting-LLM_PROFILE" in body
    assert "setting-RETRIEVAL_CONFIDENCE_THRESHOLD" in body
    assert 'name="QA_MODEL_ONLY_MODE"' in body
    assert "settings/save/" in body
    assert "settings/reset/" in body


@pytest.mark.django_db
def test_chat_page_shows_model_only_disclosure_only_for_model_only_turns():
    conversation = Conversation.objects.create(title="Model answers", session_key="")
    QATurn.objects.create(
        conversation=conversation,
        sequence=1,
        question="Model-only question",
        answer="Model-only answer.",
        mode=QATurn.Mode.DIRECT,
        status=QATurn.Status.ANSWERED,
        grounded=False,
        metadata={"model_only": True},
    )
    QATurn.objects.create(
        conversation=conversation,
        sequence=2,
        question="Confirmed direct question",
        answer="Confirmed direct answer.",
        mode=QATurn.Mode.DIRECT,
        status=QATurn.Status.ANSWERED,
        grounded=False,
        metadata={"direct_confirmed": True},
    )
    body = Client().get(
        reverse("ui:chat_conversation", args=[conversation.pk])
    ).content.decode()
    notice = "This answer was not found in your documents and was generated by the model."
    markup = f'<p class="notice notice-warn">{notice}</p>'
    assert body.count(markup) == 1
    assert body.index("Model-only answer.") < body.index(markup)
    assert body.index(markup) < body.index("Confirmed direct question")


@pytest.mark.django_db
def test_settings_save_enables_model_only_mode():
    data = _valid_settings_form({"QA_MODEL_ONLY_MODE": True})
    response = Client().post(reverse("ui:settings_save"), data)
    assert response.status_code == 302
    saved = json.loads(Path(settings.RUNTIME_SETTINGS_FILE).read_text(encoding="utf-8"))
    assert saved["QA_MODEL_ONLY_MODE"] is True
    assert settings.QA_MODEL_ONLY_MODE is True
    Client().post(reverse("ui:settings_reset"))


# ---------------------------------------------------------------------------
# Documents API
# ---------------------------------------------------------------------------
@pytest.mark.django_db
def test_document_upload_creates_document_job_and_progress_payload():
    response = Client().post(
        reverse("ui:api_document_upload"),
        {"files": SimpleUploadedFile("sample.txt", PERSIAN_TEXT, content_type="text/plain")},
    )
    assert response.status_code == 201
    payload = response.json()
    assert payload["ok"] is True
    assert payload["created"] == 1
    result = payload["results"][0]
    assert result["document"]["filename"] == "sample.txt"
    assert result["document"]["status"] in {"uploaded", "queued"}
    assert result["job"]["id"] > 0

    job = IngestionJob.objects.get(pk=result["job"]["id"])
    job_response = Client().get(reverse("ui:api_job", args=[job.pk]))
    data = job_response.json()
    assert 0 <= data["job"]["progress"] <= 100
    assert data["job"]["stage_label"]["fa"]
    assert data["document"]["job"]["id"] == job.pk


@pytest.mark.django_db
def test_document_list_payload_and_detail_report():
    document = make_document()
    response = Client().get(reverse("ui:api_documents"))
    payload = response.json()
    assert payload["counts"]["total"] == 1
    assert payload["documents"][0]["status_label"]["en"] == "Ready"
    assert payload["documents"][0]["status_label"]["fa"] == "آماده"

    document.extraction_report = {"format": "text", "block_count": 3, "ocr": {"pages": 0}}
    document.save(update_fields=["extraction_report"])
    detail = Client().get(reverse("ui:api_document_detail", args=[document.pk])).json()
    assert detail["document"]["report_available"] is True
    report = Client().get(reverse("ui:api_document_report", args=[document.pk])).json()
    assert report["available"] is True
    assert report["report"]["format"] == "text"


@pytest.mark.django_db
def test_document_delete_and_reindex_endpoints():
    document = make_document()
    response = Client().post(reverse("ui:api_document_reindex", args=[document.pk]))
    assert response.status_code == 200
    assert response.json()["job"]["kind"] == IngestionJob.Kind.REINDEX

    response = Client().post(reverse("ui:api_document_delete", args=[document.pk]))
    assert response.status_code == 200
    assert not Document.objects.filter(pk=document.pk).exists()


@pytest.mark.django_db
def test_source_chunk_endpoint_highlights_normalized_quote():
    document = make_document()
    chunk = make_chunk(document, "سلام بر شما، پایتخت ایران تهران است.")
    response = Client().get(
        reverse("ui:api_document_chunk", args=[document.pk, chunk.pk]),
        {"quote": "سلام بر شما"},
    )
    payload = response.json()
    assert payload["ok"] is True
    assert payload["matched"] is True
    assert payload["highlight"]["start"] == 0
    assert payload["chunk"]["page_start"] == 1

    missing = Client().get(
        reverse("ui:api_document_chunk", args=[document.pk, chunk.pk]),
        {"quote": "این عبارت وجود ندارد"},
    ).json()
    assert missing["matched"] is False


# ---------------------------------------------------------------------------
# Chat SSE, stop, conversations and direct-mode confirmation
# ---------------------------------------------------------------------------
@pytest.mark.django_db
def test_chat_stream_yields_sources_deltas_and_result(monkeypatch):
    result = {
        "status": "answered",
        "mode": "grounded",
        "grounded": True,
        "verified": True,
        "answer": "تهران.",
        "sources": [
            {
                "source_index": 1,
                "label": "S1",
                "document_id": 1,
                "filename": "notes.txt",
                "chunk_id": 2,
                "page_start": 1,
                "section_path": "",
                "quote": "پایتخت ایران تهران است.",
            }
        ],
        "confidence_label": "high",
        "requires_confirmation": False,
    }
    scripted_pipeline(
        monkeypatch,
        [
            {"type": "sources", "sources": result["sources"]},
            {"type": "status", "status": "generating", "mode": "grounded"},
            {"type": "delta", "text": "تهر"},
            {"type": "delta", "text": "ان."},
            {"type": "result", "result": result},
        ],
    )
    client = Client()
    response = client.post(
        reverse("ui:api_chat_stream"),
        data=json.dumps({"question": "پایتخت ایران چیست؟", "scope": "all"}),
        content_type="application/json",
    )
    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/event-stream")
    body = sse_payload(response)
    assert "event: open" in body
    assert "event: sources" in body
    assert 'event: delta\ndata: {"type":"delta","text":"تهر"}' in body
    assert "event: result" in body
    assert '"conversation_id"' in body
    assert Conversation.objects.count() == 1

    conversations = client.get(reverse("ui:api_conversations")).json()
    assert len(conversations["conversations"]) == 1


@pytest.mark.django_db
@pytest.mark.parametrize("document_ids", [[2], [2, 7]])
def test_chat_stream_selected_scope_passes_document_ids_to_pipeline(
    monkeypatch, document_ids
):
    captured = []

    class Pipeline:
        def __init__(self, conversation=None):
            self.conversation = conversation

        def stream_answer(self, question, **kwargs):
            captured.append({"question": question, **kwargs})
            yield {
                "type": "result",
                "result": {
                    "status": "answered",
                    "mode": "grounded",
                    "grounded": True,
                    "verified": True,
                    "answer": "Scoped answer.",
                    "sources": [],
                    "requires_confirmation": False,
                },
            }

    monkeypatch.setattr(views, "_build_pipeline", lambda conversation: Pipeline(conversation))
    response = Client().post(
        reverse("ui:api_chat_stream"),
        data=json.dumps(
            {
                "question": "Only selected documents?",
                "scope": "selected",
                "document_ids": document_ids,
                "persist": False,
            }
        ),
        content_type="application/json",
    )
    assert response.status_code == 200
    body = sse_payload(response)
    assert "Scoped answer." in body
    assert captured
    assert captured[0]["document_ids"] == tuple(document_ids)
    assert captured[0]["persist"] is False


@pytest.mark.django_db
def test_chat_stream_selected_scope_accepts_form_document_ids(monkeypatch):
    captured = []

    class Pipeline:
        def __init__(self, conversation=None):
            self.conversation = conversation

        def stream_answer(self, question, **kwargs):
            captured.append(kwargs)
            yield {"type": "result", "result": {"status": "answered", "answer": "ok", "sources": []}}

    monkeypatch.setattr(views, "_build_pipeline", lambda conversation: Pipeline(conversation))
    response = Client().post(
        reverse("ui:api_chat_stream"),
        {
            "question": "Scoped?",
            "scope": "selected",
            "document_ids[]": ["3", "8"],
            "persist": "false",
        },
    )
    assert response.status_code == 200
    assert sse_payload(response)
    assert captured[0]["document_ids"] == (3, 8)


@pytest.mark.django_db
def test_chat_stream_refusal_is_returned_as_a_result(monkeypatch):
    result = {
        "status": "refused",
        "mode": "grounded",
        "grounded": False,
        "verified": False,
        "answer": "The selected documents do not contain enough evidence.",
        "refusal_reason": "insufficient_evidence",
        "sources": [],
        "requires_confirmation": False,
    }
    scripted_pipeline(monkeypatch, [{"type": "result", "result": result}])
    response = Client().post(
        reverse("ui:api_chat_stream"),
        data=json.dumps({"question": "Unanswerable", "scope": "all"}),
        content_type="application/json",
    )
    body = sse_payload(response)
    assert '"status":"refused"' in body
    assert "insufficient_evidence" in body


@pytest.mark.django_db
def test_direct_mode_confirmation_payload_contains_bilingual_labels(monkeypatch):
    confirmation = {
        "messages": {
            "en": "No document is selected. Continue without documents?",
            "fa": "هیچ سندی انتخاب نشده است. بدون سند ادامه می‌دهید؟",
            "ar": "لم يتم اختيار أي مستند.",
        },
        "confirm_label": {
            "en": "Yes, ask the model directly",
            "fa": "بله، مستقیم از مدل بپرس",
            "ar": "نعم",
        },
        "cancel_label": {
            "en": "No, let me select documents",
            "fa": "نه، اجازه بده سند انتخاب کنم",
            "ar": "لا",
        },
    }
    result = {
        "status": "confirmation_required",
        "mode": "direct_model",
        "grounded": False,
        "answer": "",
        "requires_confirmation": True,
        "confirmation": confirmation,
    }
    scripted_pipeline(monkeypatch, [{"type": "result", "result": result}])
    response = Client().post(
        reverse("ui:api_chat_stream"),
        data=json.dumps({"question": "Who are you?", "scope": "none"}),
        content_type="application/json",
    )
    body = sse_payload(response)
    assert "confirmation_required" in body
    assert "No document is selected" in body
    assert "هیچ سندی انتخاب نشده" in body


@pytest.mark.django_db
def test_chat_ask_returns_structured_result(monkeypatch):
    result = {
        "status": "answered",
        "mode": "grounded",
        "answer": "تهران.",
        "sources": [],
    }

    class Answer:
        def as_dict(self):
            return dict(result)

    scripted_pipeline(monkeypatch, [], answer=Answer())
    response = Client().post(
        reverse("ui:api_chat_ask"),
        data=json.dumps({"question": "پایتخت؟", "scope": "all"}),
        content_type="application/json",
    )
    payload = response.json()
    assert response.status_code == 200
    assert payload["result"]["answer"] == "تهران."
    assert payload["conversation"]["id"] > 0


@pytest.mark.django_db
def test_chat_stop_cancels_the_active_generation():
    client = Client()
    generation_id, token = views._begin_generation("abcdefgh")
    try:
        response = client.post(
            reverse("ui:api_chat_stop"),
            data=json.dumps({"generation_id": generation_id}),
            content_type="application/json",
        )
        assert response.status_code == 200
        assert response.json()["cancelled"] is True
        assert token.is_cancelled is True
    finally:
        views._end_generation(generation_id)

    missing = client.post(
        reverse("ui:api_chat_stop"),
        data=json.dumps({}),
        content_type="application/json",
    )
    assert missing.status_code == 400


@pytest.mark.django_db
def test_conversation_delete_is_session_scoped():
    session = SessionStore()
    session.create()
    conversation = Conversation.objects.create(title="Mine", session_key=session.session_key)
    client = Client()
    client.cookies[settings.SESSION_COOKIE_NAME] = session.session_key
    response = client.post(reverse("ui:api_conversation_delete", args=[conversation.pk]))
    assert response.status_code == 200
    assert not Conversation.objects.filter(pk=conversation.pk).exists()

    other = Conversation.objects.create(title="Other", session_key="other-session")
    assert client.post(reverse("ui:api_conversation_delete", args=[other.pk])).status_code == 404


# ---------------------------------------------------------------------------
# Settings persistence and validation
# ---------------------------------------------------------------------------
def _valid_settings_form(overrides=None):
    values = runtime_preferences.current_values()
    data = {}
    for spec in runtime_preferences.PREFERENCES:
        value = (overrides or {}).get(spec.key, values[spec.key])
        if spec.kind == "bool":
            if runtime_preferences._coerce_bool(value):
                data[spec.key] = "1"
        else:
            data[spec.key] = str(value)
    return data


@pytest.mark.django_db
def test_settings_save_validates_persists_and_resets():
    data = _valid_settings_form({"RETRIEVAL_RERANK_TOP_K": 9})
    response = Client().post(reverse("ui:settings_save"), data)
    assert response.status_code == 302
    saved = json.loads(Path(settings.RUNTIME_SETTINGS_FILE).read_text(encoding="utf-8"))
    assert saved["RETRIEVAL_RERANK_TOP_K"] == 9
    assert settings.RETRIEVAL_RERANK_TOP_K == 9

    invalid = _valid_settings_form({"LLM_THREADS": 0})
    response = Client().post(reverse("ui:settings_save"), invalid)
    assert response.status_code == 400
    assert "field-invalid" in response.content.decode()
    persisted = json.loads(Path(settings.RUNTIME_SETTINGS_FILE).read_text(encoding="utf-8"))
    assert persisted["RETRIEVAL_RERANK_TOP_K"] == 9
    assert persisted.get("LLM_THREADS") != 0

    reset = Client().post(reverse("ui:settings_reset"))
    assert reset.status_code == 302
    assert not Path(settings.RUNTIME_SETTINGS_FILE).exists()


@pytest.mark.django_db
def test_settings_rejects_cross_field_chunk_order():
    data = _valid_settings_form({"CHUNK_TARGET_TOKENS": 900, "CHUNK_MAX_TOKENS": 800})
    response = Client().post(reverse("ui:settings_save"), data)
    assert response.status_code == 400
    body = response.content.decode()
    assert "Maximum chunk size" in body
    assert not Path(settings.RUNTIME_SETTINGS_FILE).exists()


@pytest.mark.django_db
def test_settings_online_llm_fields_are_masked_and_secret_is_preserved():
    response = Client().get(reverse("ui:settings"))
    body = response.content.decode()
    assert response.status_code == 200
    assert 'name="ONLINE_LLM_ENABLED"' in body
    assert 'name="ONLINE_LLM_PROVIDER"' in body
    assert 'name="ONLINE_LLM_BASE_URL"' in body
    assert 'name="ONLINE_LLM_API_KEY"' in body
    assert 'type="password"' in body
    assert 'id="setting-ONLINE_LLM_MODEL"' in body
    assert 'id="test-online-connection"' in body
    assert 'id="online-connection-badge"' in body
    assert "online-settings-data" in body

    data = _valid_settings_form(
        {
            "ONLINE_LLM_ENABLED": True,
            "ONLINE_LLM_PROVIDER": "Example",
            "ONLINE_LLM_BASE_URL": "https://example.test/v1",
            "ONLINE_LLM_API_KEY": "sk-secret-value",
            "ONLINE_LLM_MODEL": "gpt-test",
        }
    )
    response = Client().post(reverse("ui:settings_save"), data, follow=True)
    assert response.status_code == 200
    body = response.content.decode()
    assert "sk-secret-value" not in body
    saved = json.loads(Path(settings.RUNTIME_SETTINGS_FILE).read_text(encoding="utf-8"))
    assert saved["ONLINE_LLM_ENABLED"] is True
    assert saved["ONLINE_LLM_PROVIDER"] == "Example"
    assert saved["ONLINE_LLM_BASE_URL"] == "https://example.test/v1"
    assert saved["ONLINE_LLM_API_KEY"] == "sk-secret-value"
    assert saved["ONLINE_LLM_MODEL"] == "gpt-test"

    # Submitting a blank key keeps the stored key.
    blank = _valid_settings_form({"ONLINE_LLM_API_KEY": ""})
    response = Client().post(reverse("ui:settings_save"), blank)
    assert response.status_code == 302
    saved = json.loads(Path(settings.RUNTIME_SETTINGS_FILE).read_text(encoding="utf-8"))
    assert saved["ONLINE_LLM_API_KEY"] == "sk-secret-value"

    Client().post(reverse("ui:settings_reset"))
    assert not Path(settings.RUNTIME_SETTINGS_FILE).exists()


@pytest.mark.django_db
def test_settings_disabled_online_fields_do_not_block_save():
    data = _valid_settings_form(
        {
            "ONLINE_LLM_ENABLED": False,
            "ONLINE_LLM_PROVIDER": "",
            "ONLINE_LLM_BASE_URL": "",
            "ONLINE_LLM_API_KEY": "",
            "ONLINE_LLM_MODEL": "",
            "ONLINE_LLM_TIMEOUT": "",
        }
    )
    response = Client().post(reverse("ui:settings_save"), data)
    assert response.status_code == 302
    saved = json.loads(Path(settings.RUNTIME_SETTINGS_FILE).read_text(encoding="utf-8"))
    assert saved["ONLINE_LLM_ENABLED"] is False
    assert saved["ONLINE_LLM_PROVIDER"] == ""
    assert saved["ONLINE_LLM_BASE_URL"] == ""
    assert saved["ONLINE_LLM_MODEL"] == ""
    assert saved["ONLINE_LLM_TIMEOUT"] == 60

    # A half-filled section is also allowed while the online toggle is off.
    data = _valid_settings_form(
        {
            "ONLINE_LLM_ENABLED": False,
            "ONLINE_LLM_PROVIDER": "",
            "ONLINE_LLM_BASE_URL": "not-a-valid-url",
            "ONLINE_LLM_MODEL": "",
        }
    )
    response = Client().post(reverse("ui:settings_save"), data)
    assert response.status_code == 302
    saved = json.loads(Path(settings.RUNTIME_SETTINGS_FILE).read_text(encoding="utf-8"))
    assert saved["ONLINE_LLM_BASE_URL"] == "not-a-valid-url"

    page = Client().get(reverse("ui:settings")).content.decode()
    assert 'name="ONLINE_LLM_TIMEOUT"' in page
    assert "field-invalid" not in page
    Client().post(reverse("ui:settings_reset"))


@pytest.mark.django_db
def test_settings_rejects_bad_online_url_and_missing_model():
    invalid_url = _valid_settings_form(
        {
            "ONLINE_LLM_ENABLED": True,
            "ONLINE_LLM_BASE_URL": "ftp://bad.example",
            "ONLINE_LLM_MODEL": "gpt-test",
        }
    )
    response = Client().post(reverse("ui:settings_save"), invalid_url)
    assert response.status_code == 400
    assert "valid http:// or https:// URL" in response.content.decode()
    assert not Path(settings.RUNTIME_SETTINGS_FILE).exists()

    missing_model = _valid_settings_form(
        {
            "ONLINE_LLM_ENABLED": True,
            "ONLINE_LLM_BASE_URL": "https://example.test/v1",
            "ONLINE_LLM_MODEL": "",
        }
    )
    response = Client().post(reverse("ui:settings_save"), missing_model)
    assert response.status_code == 400
    body = response.content.decode()
    assert "field-invalid" in body
    assert not Path(settings.RUNTIME_SETTINGS_FILE).exists()


@pytest.mark.django_db
def test_settings_local_model_picker_and_traversal_validation(tmp_path):
    model_dir = tmp_path / "llm"
    model_dir.mkdir(parents=True)
    model_path = model_dir / "custom-model.gguf"
    model_path.write_bytes(b"GGUF" + (3).to_bytes(4, "little") + b"\0" * 2048)

    with override_settings(LLM_MODEL_DIR=str(model_dir)):
        body = Client().get(reverse("ui:settings")).content.decode()
        assert "custom-model.gguf" in body
        assert 'name="LLM_LOCAL_MODEL"' in body

        data = _valid_settings_form({"LLM_LOCAL_MODEL": "custom-model.gguf"})
        response = Client().post(reverse("ui:settings_save"), data)
        assert response.status_code == 302
        saved = json.loads(Path(settings.RUNTIME_SETTINGS_FILE).read_text(encoding="utf-8"))
        assert saved["LLM_LOCAL_MODEL"] == "custom-model.gguf"

        info = registry.llm_status()
        assert info.model_name == "custom-model"

        bad = _valid_settings_form({"LLM_LOCAL_MODEL": "../outside.gguf"})
        response = Client().post(reverse("ui:settings_save"), bad)
        assert response.status_code == 400
        assert "Choose one of the allowed values" in response.content.decode()

    Client().post(reverse("ui:settings_reset"))


@pytest.mark.django_db
def test_chat_model_picker_lists_and_switches_models(tmp_path):
    model_dir = tmp_path / "llm"
    model_dir.mkdir(parents=True)
    model_path = model_dir / "custom-model.gguf"
    model_path.write_bytes(b"GGUF" + (3).to_bytes(4, "little") + b"\0" * 2048)

    client = Client()
    with override_settings(LLM_MODEL_DIR=str(model_dir), LLM_LOCAL_MODEL=""):
        page = client.get(reverse("ui:chat")).content.decode()
        assert "custom-model.gguf" in page
        assert 'value="local:custom-model.gguf"' in page
        assert "chat-model-select" in page

        response = client.post(
            reverse("ui:api_chat_model"),
            data=json.dumps({"kind": "local", "model": "custom-model.gguf"}),
            content_type="application/json",
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["ok"] is True
        assert payload["models"]["selected"] == "local:custom-model.gguf"
        saved = json.loads(Path(settings.RUNTIME_SETTINGS_FILE).read_text(encoding="utf-8"))
        assert saved["LLM_LOCAL_MODEL"] == "custom-model.gguf"
        assert saved["ONLINE_LLM_ENABLED"] is False

        bad = client.post(
            reverse("ui:api_chat_model"),
            data=json.dumps({"kind": "local", "model": "../custom-model.gguf"}),
            content_type="application/json",
        )
        assert bad.status_code == 400

    with override_settings(
        LLM_MODEL_DIR=str(model_dir),
        ONLINE_LLM_BASE_URL="https://example.test/v1",
        ONLINE_LLM_MODEL="gpt-default",
        ONLINE_LLM_ENABLED=False,
    ):
        response = client.post(
            reverse("ui:api_chat_model"),
            data=json.dumps({"kind": "online", "model": "gpt-other"}),
            content_type="application/json",
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["models"]["selected"] == "online:gpt-other"
        assert payload["models"]["online"]["enabled"] is True
        saved = json.loads(Path(settings.RUNTIME_SETTINGS_FILE).read_text(encoding="utf-8"))
        assert saved["ONLINE_LLM_ENABLED"] is True
        assert saved["ONLINE_LLM_MODEL"] == "gpt-other"

        response = client.post(
            reverse("ui:api_chat_model"),
            data=json.dumps({"kind": "local", "model": "custom-model.gguf"}),
            content_type="application/json",
        )
        assert response.status_code == 200
        saved = json.loads(Path(settings.RUNTIME_SETTINGS_FILE).read_text(encoding="utf-8"))
        assert saved["ONLINE_LLM_ENABLED"] is False
        assert saved["LLM_LOCAL_MODEL"] == "custom-model.gguf"

    client.post(reverse("ui:settings_reset"))


@pytest.mark.django_db
def test_online_llm_api_endpoints_and_key_forwarding(monkeypatch):
    recorded = {}

    def fake_test(**kwargs):
        recorded.update(kwargs)
        return {
            "ok": True,
            "provider": kwargs.get("provider") or "Example",
            "base_url": kwargs["base_url"],
            "models": ["gpt-test"],
            "selected_model": kwargs.get("model") or "",
            "model_available": True,
            "error": "",
            "message": "Connected.",
        }

    def fake_models(base_url, api_key="", *, timeout=12):
        recorded.update({"models_base_url": base_url, "models_api_key": api_key})
        return ["gpt-test", "gpt-other"]

    monkeypatch.setattr(views, "test_online_connection", fake_test)
    monkeypatch.setattr(views, "list_online_models", fake_models)
    client = Client()

    with override_settings(
        ONLINE_LLM_API_KEY="sk-saved",
        ONLINE_LLM_BASE_URL="https://old.example/v1",
        ONLINE_LLM_MODEL="gpt-test",
        ONLINE_LLM_PROVIDER="Old",
        ONLINE_LLM_ENABLED=True,
    ):
        response = client.post(
            reverse("ui:api_online_llm_test"),
            data=json.dumps(
                {
                    "provider": "New",
                    "base_url": "https://new.example/v1",
                    "api_key": "",
                    "model": "gpt-test",
                }
            ),
            content_type="application/json",
        )
        assert response.status_code == 200
        assert response.json()["ok"] is True
        # Saved secret is not forwarded to a newly entered provider URL.
        assert recorded["api_key"] == ""
        assert recorded["base_url"] == "https://new.example/v1"

        response = client.post(
            reverse("ui:api_online_llm_test"),
            data=json.dumps(
                {
                    "provider": "Old",
                    "base_url": "https://old.example/v1",
                    "api_key": "",
                    "model": "gpt-test",
                }
            ),
            content_type="application/json",
        )
        assert response.status_code == 200
        assert recorded["api_key"] == "sk-saved"

        response = client.post(
            reverse("ui:api_online_llm_models"),
            data=json.dumps(
                {
                    "base_url": "https://old.example/v1",
                    "api_key": "",
                }
            ),
            content_type="application/json",
        )
        assert response.status_code == 200
        assert response.json()["models"] == ["gpt-test", "gpt-other"]
        assert recorded["models_api_key"] == "sk-saved"

        status_response = client.get(reverse("ui:api_online_llm_status"))
        payload = status_response.json()
        assert payload["enabled"] is True
        assert payload["configured"] is True
        assert payload["connected"] is True
        assert "sk-saved" not in status_response.content.decode()

    with override_settings(ONLINE_LLM_ENABLED=False):
        payload = client.get(reverse("ui:api_online_llm_status")).json()
        assert payload["enabled"] is False
        body = client.get(reverse("ui:home")).content.decode()
        assert "online-llm-indicator" not in body

    with override_settings(
        ONLINE_LLM_ENABLED=True,
        ONLINE_LLM_BASE_URL="https://old.example/v1",
        ONLINE_LLM_MODEL="gpt-test",
    ):
        body = client.get(reverse("ui:home")).content.decode()
        assert "online-llm-indicator" in body


# ---------------------------------------------------------------------------
# Exit endpoint (POST + CSRF + loopback + supervisor PID)
# ---------------------------------------------------------------------------
@pytest.mark.django_db
def test_exit_rejects_non_loopback_and_get():
    client = Client()
    response = client.post(reverse("ui:exit"), REMOTE_ADDR="10.0.0.9")
    assert response.status_code == 403
    assert client.get(reverse("ui:exit")).status_code == 405


@pytest.mark.django_db
def test_exit_requires_csrf():
    client = Client(enforce_csrf_checks=True)
    response = client.post(reverse("ui:exit"))
    assert response.status_code == 403


@pytest.mark.django_db
def test_exit_without_pid_file_reports_configuration_error():
    response = Client().post(reverse("ui:exit"))
    assert response.status_code == 503
    body = response.content.decode()
    assert "run.sh" in body


@pytest.mark.django_db
def test_exit_signals_supervisor_and_supervisor_stops_its_child(tmp_path):
    child_pid_file = tmp_path / "child.pid"
    supervisor_script = r"""
import signal
import subprocess
import sys
import time

child_pid_file = sys.argv[1]
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
with open(child_pid_file, "w", encoding="utf-8") as handle:
    handle.write(str(child.pid))

def stop(signum, frame):
    child.terminate()
    try:
        child.wait(timeout=5)
    finally:
        sys.exit(0)

signal.signal(signal.SIGTERM, stop)
print("ready", flush=True)
while True:
    time.sleep(0.1)
"""
    supervisor = subprocess.Popen(
        [sys.executable, "-c", supervisor_script, str(child_pid_file)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert supervisor.stdout.readline().strip() == "ready"
        child_pid = int(child_pid_file.read_text(encoding="utf-8"))
        Path(settings.SUPERVISOR_PID_FILE).write_text(str(supervisor.pid), encoding="utf-8")
        with override_settings(EXIT_SIGNAL_DELAY_SECONDS=0):
            response = Client().post(reverse("ui:exit"))
        assert response.status_code == 302
        supervisor.wait(timeout=5)
        with pytest.raises(ProcessLookupError):
            os.kill(child_pid, 0)
    finally:
        if supervisor.poll() is None:
            supervisor.terminate()
            supervisor.wait(timeout=5)
        if child_pid_file.exists():
            try:
                os.kill(int(child_pid_file.read_text(encoding="utf-8")), 9)
            except (ProcessLookupError, ValueError):
                pass


@pytest.mark.django_db
def test_exit_json_contract_and_stopped_page(monkeypatch):
    Path(settings.SUPERVISOR_PID_FILE).write_text(str(os.getpid() + 100000), encoding="utf-8")
    monkeypatch.setattr(views, "_read_supervisor_pid", lambda: (4321, ""))
    monkeypatch.setattr(views, "_signal_process", lambda pid: True)
    with override_settings(EXIT_SIGNAL_DELAY_SECONDS=0):
        response = Client().post(
            reverse("ui:exit"),
            HTTP_ACCEPT="application/json",
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
    assert response.status_code == 202
    payload = response.json()
    assert payload["ok"] is True
    assert payload["stopping"] is True

    page = Client().get(reverse("ui:stopped"))
    assert page.status_code == 200
    assert "The server is stopping" in page.content.decode()


def test_ui_static_scope_and_streaming_contract_are_local():
    root = Path(settings.BASE_DIR) / "static" / "js"
    documents = (root / "documents.js").read_text(encoding="utf-8")
    chat = (root / "chat.js").read_text(encoding="utf-8")
    common = (root / "common.js").read_text(encoding="utf-8")
    assert "offline-rag-scope" in common
    assert "xhr.upload" in documents
    assert "progress" in documents
    assert "1000" in documents
    assert "ReadableStream" in chat or "getReader" in chat
    assert "data-stop-url" in chat
    assert "confirmation.messages" in chat
    assert "direct_confirm_title" in chat
    assert "result.model_only" in chat
    assert "http://" not in documents + chat + common
    assert "https://" not in documents + chat + common


def test_source_dialog_copy_buttons_cover_quote_and_full_passage():
    root = Path(settings.BASE_DIR)
    common = (root / "static" / "js" / "common.js").read_text(encoding="utf-8")
    assert "function copyIconButton(" in common
    assert "function sourceSection(" in common
    assert '"icon-button icon-button-small copy-button"' in common
    assert 'data-copy-source-quote' in common
    assert 'data-copy-source-full' in common
    assert 'event.target.closest("[data-copy-source-quote]")' in common
    assert 'event.target.closest("[data-copy-source-full]")' in common
    assert 'querySelector(".source-quote")' in common
    assert 'querySelector(".source-full-text")' in common
    assert 'source.copy_quote' in common
    assert 'source.copy_full_text' in common
    assert 't("source.quote")' in common
    assert 't("source.full_text")' in common


def test_ui_templates_are_offline_and_bilingual():
    templates = Path(settings.BASE_DIR) / "apps" / "ui" / "templates" / "ui"
    combined = "\n".join(path.read_text(encoding="utf-8") for path in templates.glob("*.html"))
    base = (Path(settings.BASE_DIR) / "templates" / "base.html").read_text(encoding="utf-8")
    assert "http://" not in base + combined
    assert "https://" not in base + combined
    assert "ui_tags" in base
    assert "json_script" in base
    assert "theme-toggle" in base
    assert "offline-rag-theme" in base
    assert "csrf_token" in base


@pytest.mark.django_db
def test_health_endpoint_remains_offline_and_backend_only():
    payload = Client().get(reverse("ui:health")).json()
    assert payload["offline"] is True
    assert "answer" not in payload


# ---------------------------------------------------------------------------
# Trilingual UI (en / fa / ar)
# ---------------------------------------------------------------------------
@pytest.mark.django_db
def test_arabic_language_switch_is_rtl_and_localizes_chat_and_navigation():
    client = Client()
    response = client.post(
        reverse("ui:set_language"),
        {"language": "ar", "next": reverse("ui:chat")},
    )
    assert response.status_code == 302
    assert response.cookies[settings.LANGUAGE_COOKIE_NAME].value == "ar"

    body = client.get(reverse("ui:chat")).content.decode()
    assert '<html lang="ar" dir="rtl">' in body
    assert "img/flags/sa.svg" in body
    assert "img/flags/ir.svg" in body
    assert "img/flags/gb.svg" in body
    # Chat editor/composer labels and messages follow the selected language.
    assert "اسأل سؤالًا عن مستنداتك…" in body
    assert ">إرسال<" in body
    assert ">إيقاف<" in body
    assert "النماذج المحلية" in body
    assert "نطاق الدردشة" in body
    assert "placeholder=\"Ask a question about your documents…\"" not in body
    assert "placeholder=\"پرسشی دربارهٔ اسناد خود بپرسید…\"" not in body

    settings_body = client.get(reverse("ui:settings")).content.decode()
    assert '<html lang="ar" dir="rtl">' in settings_body
    assert "إعدادات" in settings_body

    documents_body = client.get(reverse("ui:documents")).content.decode()
    assert "المستندات" in documents_body
    assert "ابدأ الدردشة" in documents_body


@pytest.mark.django_db
def test_arabic_api_errors_are_localized(monkeypatch):
    client = Client()
    client.cookies[settings.LANGUAGE_COOKIE_NAME] = "ar"

    response = client.post(
        reverse("ui:api_chat_model"),
        data=json.dumps({"kind": "", "model": ""}),
        content_type="application/json",
    )
    assert response.status_code == 400
    assert response.json()["message"] == "نوع النموذج ومعرّفه مطلوبان."

    response = client.post(
        reverse("ui:api_chat_stop"),
        data=json.dumps({}),
        content_type="application/json",
    )
    assert response.status_code == 400
    message = response.json()["message"]
    assert "التوليد" in message

    response = client.post(
        reverse("ui:api_document_upload"),
        data={},
    )
    assert response.status_code == 400
    assert response.json()["message"] == "اختر ملفًا واحدًا على الأقل."

    response = client.post(
        reverse("ui:api_chat_stream"),
        data=json.dumps({"question": "x" * 20001}),
        content_type="application/json",
    )
    assert response.status_code == 400
    assert response.json()["message"] == "السؤال طويل جدًا."


@pytest.mark.django_db
@override_settings(LOGIN_REQUIRED=True)
def test_arabic_api_authentication_error_is_localized():
    client = Client()
    client.cookies[settings.LANGUAGE_COOKIE_NAME] = "ar"
    response = client.get(reverse("ui:api_documents"), HTTP_ACCEPT="application/json")
    assert response.status_code == 401
    payload = response.json()
    assert payload["error"] == "authentication_required"
    assert payload["message"] == "المصادقة مطلوبة."


def test_frontend_contains_arabic_chat_confirmation_and_datetime_support():
    root = Path(settings.BASE_DIR) / "static" / "js"
    chat = (root / "chat.js").read_text(encoding="utf-8")
    datetime_js = (root / "datetime.js").read_text(encoding="utf-8")
    pickers = (root / "pickers.js").read_text(encoding="utf-8")
    assert 'messagesByLanguage[api.lang]' in chat
    assert 'messageLanguage === "ar"' in chat
    assert "AR_DIGITS" in datetime_js
    assert "AR_WEEKDAYS" in datetime_js
    assert "AR_MONTHS" in datetime_js
    assert 'indexOf("ar") === 0' in datetime_js
    assert 'dt.locale() === "ar"' in pickers


def test_presentation_and_progress_labels_include_arabic():
    from apps.ingestion.progress import stage_label
    from apps.ui.presentation import LANGUAGE_LABELS, _label

    assert stage_label("ocr")["ar"]
    assert _label(LANGUAGE_LABELS, "ar", "ar")["current"] == "العربية"
