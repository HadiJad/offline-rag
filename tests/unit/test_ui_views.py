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
    assert "data-upload-url" in body
    assert "documents.js" in body
    assert document.pk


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
    assert 'id="chat-form"' in body
    assert 'id="stop-button"' in body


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
    assert "settings/save/" in body
    assert "settings/reset/" in body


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
    assert "http://" not in documents + chat + common
    assert "https://" not in documents + chat + common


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
