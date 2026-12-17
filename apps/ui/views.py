"""Web UI and local JSON/SSE APIs.

The UI is intentionally thin: uploads, extraction, retrieval and grounded QA
live in their own packages.  This module only translates HTTP requests into
service/pipeline calls, streams progress and renders the trilingual shell.
"""

from __future__ import annotations

import json
import logging
import os
import re
import signal
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings as django_settings
from django.contrib import messages
from django.db.models import Q
from django.http import Http404, JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone, translation
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.documents.models import Document, DocumentChunk
from apps.documents.services import (
    EmptyFileError,
    FilenameConflictError,
    UnsupportedFileTypeError,
    UploadError,
    UploadTooLargeError,
    delete_document,
    register_upload,
)
from apps.ingestion.jobs import (
    active_job_for,
    enqueue_ingestion,
    retry_document,
)
from apps.ingestion.models import IngestionJob
from apps.ingestion.progress import job_payload
from apps.llm.base import CancellationToken, LLMError, LLMUnavailableError
from apps.llm.openai_compatible import (
    OnlineConfigError,
    list_online_models,
    online_config_from_settings,
    test_online_connection,
    validate_online_config,
)
from apps.llm.profiles import (
    ModelProfileError,
    discover_local_models,
    model_directory,
    resolve_local_model_choice,
    resolve_model_file,
)
from apps.llm.registry import public_llm_status, reset_llm_backend
from apps.nlp.normalize import normalize_search
from apps.qa.models import Conversation
from apps.qa.pipeline import QAPipeline
from apps.ui.context_processors import current_ui_language
from apps.ui.i18n import SUPPORTED_UI_LANGUAGES, translate
from apps.ui.presentation import conversation_payload, document_payload
from config.runtime_preferences import (
    PREFERENCES,
    apply_runtime_preferences,
    load_overrides,
    preference_state,
    reset_runtime_preferences,
    save_overrides,
    validate_preferences,
)

logger = logging.getLogger(__name__)

MAX_QUESTION_CHARS = 20_000
MAX_QUOTE_CHARS = 8_000
GENERATION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


class ChatRequestError(ValueError):
    """A malformed chat request with a safe public error code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass
class ChatRequest:
    question: str
    scope_ids: tuple[int, ...] | None
    scope_mode: str
    conversation: Conversation | None
    direct_confirmed: bool
    persist: bool
    generation_id: str


# ---------------------------------------------------------------------------
# Generation coordination (one llama.cpp context per process, D-015)
# ---------------------------------------------------------------------------
_active_lock = threading.Lock()
_active_generation: dict | None = None


def _begin_generation(requested_id: str = "") -> tuple[str, CancellationToken] | None:
    global _active_generation
    with _active_lock:
        if _active_generation is not None:
            return None
        generation_id = requested_id if GENERATION_ID_RE.fullmatch(requested_id) else uuid.uuid4().hex
        token = CancellationToken()
        _active_generation = {
            "id": generation_id,
            "token": token,
            "started_at": timezone.now(),
        }
        return generation_id, token


def _end_generation(generation_id: str) -> None:
    global _active_generation
    with _active_lock:
        if _active_generation and _active_generation.get("id") == generation_id:
            _active_generation = None


def _cancel_generation(generation_id: str) -> bool:
    with _active_lock:
        active = _active_generation
        if not active or active.get("id") != generation_id:
            return False
        active["token"].cancel()
        return True


def _active_generation_id() -> str:
    with _active_lock:
        return str(_active_generation.get("id") or "") if _active_generation else ""


class _GenerationStreamingResponse(StreamingHttpResponse):
    """Release the per-process generation slot even if the client disconnects."""

    def __init__(self, *args, generation_id: str, **kwargs) -> None:
        self.generation_id = generation_id
        super().__init__(*args, **kwargs)

    def close(self) -> None:
        try:
            _end_generation(self.generation_id)
        finally:
            super().close()


# ---------------------------------------------------------------------------
# Small request helpers
# ---------------------------------------------------------------------------
def _payload(request) -> dict:
    if request.content_type and "application/json" in request.content_type:
        try:
            data = json.loads((request.body or b"{}").decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}
    return request.POST


def _as_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _as_ids(value) -> list[int] | None:
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        if text.startswith("["):
            try:
                value = json.loads(text)
            except ValueError as exc:
                raise ChatRequestError("invalid_document_ids") from exc
        else:
            value = [item for item in text.split(",") if item.strip()]
    if not isinstance(value, (list, tuple)):
        raise ChatRequestError("invalid_document_ids")
    ids: list[int] = []
    seen: set[int] = set()
    for item in value:
        try:
            identifier = int(item)
        except (TypeError, ValueError) as exc:
            raise ChatRequestError("invalid_document_ids") from exc
        if identifier <= 0:
            raise ChatRequestError("invalid_document_ids")
        if identifier not in seen:
            seen.add(identifier)
            ids.append(identifier)
    return ids


def _scope_from_request(data) -> tuple[tuple[int, ...] | None, str]:
    mode = str(data.get("scope") or "").strip().lower()
    if hasattr(data, "getlist"):
        values = data.getlist("document_ids[]") or data.getlist("document_ids")
        raw_ids = values if values else data.get("document_ids")
    else:
        raw_ids = data.get("document_ids")
    if mode == "all":
        return None, "all"
    if mode == "none":
        return (), "none"
    if mode and mode not in {"selected", "select"}:
        raise ChatRequestError("invalid_scope")
    ids = _as_ids(raw_ids)
    if ids is None:
        return None, "all"
    return tuple(ids), "selected"


def _ensure_session(request) -> str:
    if not request.session.session_key:
        request.session.create()
    return request.session.session_key or ""


def _session_key(request) -> str:
    return request.session.session_key or ""


def _conversation_for(request, raw_id) -> Conversation | None:
    if raw_id in (None, "", "0", 0):
        return None
    try:
        identifier = int(raw_id)
    except (TypeError, ValueError) as exc:
        raise ChatRequestError("invalid_conversation") from exc
    conversation = Conversation.objects.filter(pk=identifier).first()
    if conversation is None:
        raise ChatRequestError("conversation_not_found")
    session_key = _session_key(request)
    if conversation.session_key and conversation.session_key != session_key:
        raise ChatRequestError("conversation_not_found")
    return conversation


def _new_conversation(request) -> Conversation:
    return Conversation.objects.create(session_key=_ensure_session(request))


def _parse_chat_request(request) -> ChatRequest:
    data = _payload(request)
    if not isinstance(data, dict):
        raise ChatRequestError("invalid_request")
    question = str(data.get("question") or data.get("q") or "").strip()
    if len(question) > MAX_QUESTION_CHARS:
        raise ChatRequestError("question_too_long")
    scope_ids, scope_mode = _scope_from_request(data)
    conversation = _conversation_for(request, data.get("conversation_id"))
    persist = _as_bool(data.get("persist", True))
    if conversation is None and persist:
        conversation = _new_conversation(request)
    generation_id = str(data.get("generation_id") or "").strip()
    return ChatRequest(
        question=question,
        scope_ids=scope_ids,
        scope_mode=scope_mode,
        conversation=conversation,
        direct_confirmed=_as_bool(data.get("direct_confirmed", False)),
        persist=persist,
        generation_id=generation_id,
    )


def _latest_jobs(documents: list[Document]) -> dict[int, IngestionJob]:
    if not documents:
        return {}
    jobs = (
        IngestionJob.objects.filter(document__in=documents)
        .order_by("document_id", "-created_at", "-id")
        .only(
            "id",
            "document_id",
            "kind",
            "status",
            "progress",
            "stage",
            "eta_seconds",
            "attempts",
            "max_attempts",
            "last_error",
            "metadata",
            "created_at",
            "started_at",
            "finished_at",
        )
    )
    latest: dict[int, IngestionJob] = {}
    for job in jobs:
        latest.setdefault(job.document_id, job)
    return latest


def _documents_payload(language: str) -> list[dict]:
    documents = list(Document.objects.all())
    latest = _latest_jobs(documents)
    return [
        document_payload(document, job=latest.get(document.pk), language=language)
        for document in documents
    ]


def _conversations_for(request) -> list[Conversation]:
    session_key = _session_key(request)
    query = Conversation.objects.all()
    if session_key:
        query = query.filter(Q(session_key=session_key) | Q(session_key=""))
    else:
        query = query.filter(session_key="")
    return list(query.order_by("-updated_at", "-id")[:40])


def _conversation_or_404(request, conversation_id: int) -> Conversation:
    conversation = Conversation.objects.filter(pk=conversation_id).first()
    if conversation is None:
        raise Http404("Conversation not found")
    session_key = _session_key(request)
    if conversation.session_key and conversation.session_key != session_key:
        raise Http404("Conversation not found")
    return conversation


def _chat_result_payload(
    payload: dict, conversation: Conversation | None, scope_mode: str
) -> dict:
    data = dict(payload)
    data["conversation_id"] = conversation.pk if conversation is not None else None
    data["conversation_title"] = (
        conversation.title if conversation is not None else ""
    )
    data["scope_mode"] = scope_mode
    return data


def _build_pipeline(conversation: Conversation | None) -> QAPipeline:
    """Indirection point for tests that inject a scripted backend/retriever."""

    return QAPipeline(conversation=conversation)


def _sse(event: str, payload: dict) -> str:
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return f"event: {event}\ndata: {data}\n\n"


def _wants_json(request) -> bool:
    return (
        request.headers.get("x-requested-with") == "XMLHttpRequest"
        or "application/json" in request.headers.get("accept", "")
    )


def _is_loopback(request) -> bool:
    remote = str(request.META.get("REMOTE_ADDR") or "")
    allowed = set(getattr(django_settings, "EXIT_ALLOWED_REMOTE_ADDRS", ()))
    if remote == "::ffff:127.0.0.1":
        remote = "127.0.0.1"
    return remote in allowed


_ONLINE_ERROR_KEYS = {
    "Provider base URL is required": "errors.online_base_url_required",
    "Base URL must start with http:// or https://": "errors.online_base_url_scheme",
    "Base URL must not include credentials": "errors.online_base_url_credentials",
    "Base URL must not contain a query or fragment": "errors.online_base_url_query",
    "No online model is selected": "errors.online_model_required",
    "An online model must be selected": "errors.online_model_required",
    "Select a model before testing generation": "errors.online_model_required",
}


def _localized_online_message(message: str, language: str, *, error: str = "") -> str:
    text = str(message or "")
    key = _ONLINE_ERROR_KEYS.get(text)
    if key:
        return translate(key, language)
    if text == "Connected." or text.startswith("Connected"):
        if "generation check" in text:
            return translate("errors.online_connected_check", language)
        return translate("errors.online_connected", language)
    if text == "Online LLM is disabled" or text.startswith("Online LLM is disabled"):
        return translate("errors.online_disabled", language)
    if text == "Online LLM provider settings are incomplete":
        return translate("errors.online_not_configured", language)
    if error in {"unreachable", "connection_failed", "models_failed"} and text:
        return translate("errors.provider_request_failed", language, detail=text)
    return text


def _localized_online_result(result: dict, language: str) -> dict:
    payload = dict(result)
    payload["message"] = _localized_online_message(
        str(payload.get("message") or ""),
        language,
        error=str(payload.get("error") or ""),
    )
    return payload


def _upload_error_message(exc: UploadError, language: str) -> str:
    if isinstance(exc, EmptyFileError):
        return translate("errors.file_empty", language)
    if isinstance(exc, UploadTooLargeError):
        return translate("docs.file_too_large", language)
    if isinstance(exc, UnsupportedFileTypeError):
        return translate("errors.unsupported_file_type", language)
    if isinstance(exc, FilenameConflictError):
        return translate("errors.filename_conflict", language)
    return translate("errors.upload_failed", language)


def _upload_result_message(result, language: str) -> str:
    if result.created:
        return translate("docs.message.created", language)
    if result.replaced:
        return translate("docs.message.replaced", language)
    if result.identical:
        return translate("docs.message.identical", language)
    if result.renamed:
        return translate("docs.message.renamed", language)
    if result.duplicate_content:
        return translate("docs.message.duplicate", language)
    return str(getattr(result, "message", "") or "")


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------
@require_GET
def home(request):
    """Trilingual landing page with a local readiness snapshot."""

    total = Document.objects.count()
    ready = Document.objects.filter(status=Document.Status.READY).count()
    return render(
        request,
        "ui/home.html",
        {
            "llm": public_llm_status(),
            "document_total": total,
            "document_ready": ready,
        },
    )


@require_GET
def documents(request):
    language = current_ui_language(request)
    return render(
        request,
        "ui/documents.html",
        {
            "initial_documents": _documents_payload(language),
            "llm": public_llm_status(),
        },
    )


@require_GET
def chat(request, conversation_id: int | None = None):
    language = current_ui_language(request)
    conversation = (
        _conversation_or_404(request, conversation_id)
        if conversation_id is not None
        else None
    )
    turns = (
        list(conversation.turns.order_by("sequence")) if conversation is not None else []
    )
    return render(
        request,
        "ui/chat.html",
        {
            "conversation": conversation,
            "turns": turns,
            "conversations": _conversations_for(request),
            "initial_documents": _documents_payload(language),
            "chat_models": _chat_model_payload(),
            "llm": public_llm_status(),
        },
    )


def _chat_model_payload() -> dict:
    """Current model selection plus choices for the chat composer picker."""

    local_models = discover_local_models()
    explicit_local = str(getattr(django_settings, "LLM_LOCAL_MODEL", "") or "").strip()
    effective_local = explicit_local
    if not effective_local:
        try:
            info = resolve_model_file()
            if info.path is not None:
                effective_local = (
                    info.path.resolve()
                    .relative_to(model_directory().resolve())
                    .as_posix()
                )
        except (ModelProfileError, OSError, ValueError):
            effective_local = ""
    for item in local_models:
        item["selected"] = bool(
            effective_local and item["relative_path"] == effective_local
        )

    online = online_config_from_settings(django_settings)
    online_available = bool(online["base_url"])
    online_enabled = bool(online["enabled"])
    if online_enabled:
        selected = f"online:{online['model']}" if online["model"] else ""
    else:
        chosen = next((item for item in local_models if item["selected"]), None)
        selected = f"local:{chosen['relative_path']}" if chosen else ""
    return {
        "selected": selected,
        "local": local_models,
        "online": {
            "available": online_available,
            "enabled": online_enabled,
            "provider": online["provider"],
            "model": online["model"],
        },
    }


@require_http_methods(["GET", "POST"])
def api_chat_model(request):
    language = current_ui_language(request)
    if request.method == "GET":
        return JsonResponse({"ok": True, "models": _chat_model_payload()})

    data = _payload(request)
    kind = str(data.get("kind") or "").strip().lower()
    model = str(data.get("model") or "").strip()
    if kind not in {"local", "online"} or not model:
        return JsonResponse(
            {
                "ok": False,
                "error": "invalid_request",
                "message": translate("errors.model_kind_required", language),
            },
            status=400,
        )

    overrides = load_overrides()
    if kind == "local":
        choice = resolve_local_model_choice(model)
        if choice is None or not choice.available:
            return JsonResponse(
                {
                    "ok": False,
                    "error": "invalid_model",
                    "message": translate("errors.local_model_unavailable", language),
                },
                status=400,
            )
        overrides["LLM_LOCAL_MODEL"] = model
        overrides["ONLINE_LLM_ENABLED"] = False
    else:
        config = online_config_from_settings(django_settings)
        if not config["base_url"]:
            return JsonResponse(
                {
                    "ok": False,
                    "error": "online_unavailable",
                    "message": translate("errors.online_provider_first", language),
                },
                status=400,
            )
        ready, reason = validate_online_config({**config, "model": model})
        if not ready:
            return JsonResponse(
                {
                    "ok": False,
                    "error": "online_unavailable",
                    "message": _localized_online_message(reason, language),
                },
                status=400,
            )
        overrides["ONLINE_LLM_ENABLED"] = True
        overrides["ONLINE_LLM_MODEL"] = model

    save_overrides(overrides)
    apply_runtime_preferences()
    reset_llm_backend()
    return JsonResponse(
        {
            "ok": True,
            "models": _chat_model_payload(),
            "llm": public_llm_status(),
        }
    )


def _models_settings_context() -> dict:
    local_models = discover_local_models()
    selected_local = str(getattr(django_settings, "LLM_LOCAL_MODEL", "") or "").strip()
    for item in local_models:
        item["selected"] = bool(selected_local and item["relative_path"] == selected_local)
    online = online_config_from_settings(django_settings)
    return {
        "local_models": local_models,
        "selected_local_model": selected_local,
        "online": {
            "enabled": bool(online["enabled"]),
            "provider": online["provider"],
            "base_url": online["base_url"],
            "model": online["model"],
            "has_api_key": bool(online["api_key"]),
            "timeout": online["timeout"],
        },
    }


def _settings_template_context(errors: dict | None = None) -> dict:
    context = {
        "groups": preference_state(),
        "llm": public_llm_status(),
        "errors": errors or {},
    }
    context.update(_models_settings_context())
    return context


@require_GET
def settings_page(request):
    return render(
        request,
        "ui/settings.html",
        _settings_template_context(),
    )


@require_http_methods(["GET", "POST"])
def settings_update(request):
    language = current_ui_language(request)
    if request.method == "POST":
        cleaned, errors = validate_preferences(request.POST)
        localized = {
            key: translate(f"errors.{code}", language) for key, code in errors.items()
        }
        if localized:
            messages.error(request, translate("errors.generic", language))
            return render(
                request,
                "ui/settings.html",
                _settings_template_context(localized),
                status=400,
            )
        existing = load_overrides()
        for spec in PREFERENCES:
            if (
                spec.kind == "secret"
                and spec.key not in cleaned
                and spec.key in existing
            ):
                cleaned[spec.key] = existing[spec.key]
        save_overrides(cleaned)
        apply_runtime_preferences()
        reset_llm_backend()
        messages.success(request, translate("settings.saved", language))
        return redirect("ui:settings")
    return redirect("ui:settings")


@require_POST
def settings_reset(request):
    language = current_ui_language(request)
    reset_runtime_preferences()
    reset_llm_backend()
    messages.success(request, translate("settings.reset_done", language))
    return redirect("ui:settings")


def _online_request_config(request) -> dict:
    data = _payload(request)
    if not isinstance(data, dict):
        data = {}

    def submitted(name: str) -> str | None:
        if name not in data or data.get(name) is None:
            return None
        return str(data.get(name) or "").strip()

    saved_base_url = str(
        getattr(django_settings, "ONLINE_LLM_BASE_URL", "") or ""
    ).strip().rstrip("/")
    base_url = submitted("base_url")
    if base_url is None:
        base_url = saved_base_url
    api_key = submitted("api_key")
    if not api_key and base_url.rstrip("/") == saved_base_url:
        # Never forward the saved key to a newly typed provider URL.
        api_key = str(getattr(django_settings, "ONLINE_LLM_API_KEY", "") or "").strip()
    provider = submitted("provider")
    if provider is None:
        provider = str(getattr(django_settings, "ONLINE_LLM_PROVIDER", "") or "").strip()
    model = submitted("model")
    if model is None:
        model = str(getattr(django_settings, "ONLINE_LLM_MODEL", "") or "").strip()
    try:
        configured_timeout = float(
            getattr(django_settings, "ONLINE_LLM_TIMEOUT", 60) or 60
        )
    except (TypeError, ValueError):
        configured_timeout = 60.0
    return {
        "base_url": base_url,
        "api_key": api_key,
        "provider": provider,
        "model": model,
        "timeout": max(5.0, min(configured_timeout, 30.0)),
    }


@require_POST
def api_online_llm_test(request):
    config = _online_request_config(request)
    result = test_online_connection(
        base_url=config["base_url"],
        api_key=config["api_key"],
        provider=config["provider"],
        model=config["model"],
        timeout=min(config["timeout"], 12.0),
    )
    language = current_ui_language(request)
    return JsonResponse(_localized_online_result(result, language))


@require_POST
def api_online_llm_models(request):
    language = current_ui_language(request)
    config = _online_request_config(request)
    if not config["base_url"]:
        return JsonResponse(
            {
                "ok": False,
                "models": [],
                "error": "invalid_url",
                "message": translate("errors.online_base_url_required", language),
            },
            status=400,
        )
    try:
        models = list_online_models(
            config["base_url"],
            config["api_key"],
            timeout=min(config["timeout"], 15.0),
        )
    except (LLMError, LLMUnavailableError, OnlineConfigError, ValueError) as exc:
        return JsonResponse(
            {
                "ok": False,
                "models": [],
                "error": "models_failed",
                "message": _localized_online_message(
                    str(exc), language, error="models_failed"
                ),
            },
            status=400,
        )
    return JsonResponse({"ok": True, "models": models, "error": "", "message": ""})


@require_GET
def api_online_llm_status(request):
    language = current_ui_language(request)
    config = online_config_from_settings(django_settings)
    payload = {
        "ok": True,
        "enabled": bool(config["enabled"]),
        "configured": False,
        "connected": False,
        "provider": config["provider"],
        "model": config["model"],
        "error": "",
        "message": "",
    }
    if not config["enabled"]:
        payload["message"] = translate("errors.online_disabled", language)
        return JsonResponse(payload)
    if not config["base_url"] or not config["model"]:
        payload["error"] = "not_configured"
        payload["message"] = translate("errors.online_not_configured", language)
        return JsonResponse(payload)
    payload["configured"] = True
    result = test_online_connection(
        base_url=config["base_url"],
        api_key=config["api_key"],
        provider=config["provider"],
        model=config["model"],
        timeout=min(max(5.0, config["timeout"]), 8.0),
    )
    localized = _localized_online_result(result, language)
    payload["connected"] = bool(localized.get("ok"))
    payload["error"] = str(localized.get("error") or "")
    payload["message"] = str(localized.get("message") or "")
    return JsonResponse(payload)


@require_GET
def stopped(request):
    return render(request, "ui/stopped.html")


@require_POST
def set_language(request):
    requested = str(request.POST.get("language") or "").strip().lower()
    if requested not in SUPPORTED_UI_LANGUAGES:
        return JsonResponse(
            {
                "ok": False,
                "error": "invalid_language",
                "message": translate(
                    "errors.invalid_language", current_ui_language(request)
                ),
            },
            status=400,
        )
    target = request.POST.get("next") or request.META.get("HTTP_REFERER") or "/"
    allowed_hosts = {request.get_host()}
    if not url_has_allowed_host_and_scheme(
        target, allowed_hosts=allowed_hosts, require_https=request.is_secure()
    ):
        target = reverse("ui:home")
    translation.activate(requested)
    response = redirect(target)
    response.set_cookie(
        django_settings.LANGUAGE_COOKIE_NAME,
        requested,
        max_age=getattr(django_settings, "LANGUAGE_COOKIE_AGE", 365 * 24 * 60 * 60),
        path=getattr(django_settings, "LANGUAGE_COOKIE_PATH", "/") or "/",
        domain=getattr(django_settings, "LANGUAGE_COOKIE_DOMAIN", None),
        secure=request.is_secure(),
        httponly=False,
        samesite=getattr(django_settings, "LANGUAGE_COOKIE_SAMESITE", "Lax") or "Lax",
    )
    return response


@require_GET
def health(request):
    """Liveness + local model readiness; never loads the model."""

    return JsonResponse(
        {
            "status": "ok",
            "offline": True,
            "service": "offline-rag",
            "version": "0.1.0",
            "llm": public_llm_status(),
        }
    )


# ---------------------------------------------------------------------------
# Documents API
# ---------------------------------------------------------------------------
@require_GET
def api_documents(request):
    language = current_ui_language(request)
    documents_payload = _documents_payload(language)
    counts = {
        "total": len(documents_payload),
        "ready": sum(1 for item in documents_payload if item["ready"]),
        "processing": sum(1 for item in documents_payload if item["processing"]),
        "failed": sum(1 for item in documents_payload if item["status"] == "failed"),
    }
    return JsonResponse(
        {
            "ok": True,
            "documents": documents_payload,
            "counts": counts,
            "llm": public_llm_status(),
        }
    )


@require_GET
def api_document_detail(request, document_id: int):
    document = get_object_or_404(Document, pk=document_id)
    language = current_ui_language(request)
    job = document.ingestion_jobs.order_by("-created_at", "-id").first()
    payload = document_payload(document, job=job, language=language)
    payload["report"] = (
        document.extraction_report
        if isinstance(document.extraction_report, dict)
        else {}
    )
    return JsonResponse({"ok": True, "document": payload})


@require_GET
def api_document_report(request, document_id: int):
    document = get_object_or_404(Document, pk=document_id)
    report = (
        document.extraction_report
        if isinstance(document.extraction_report, dict)
        else {}
    )
    return JsonResponse(
        {
            "ok": True,
            "document_id": document.pk,
            "filename": document.filename,
            "report": report,
            "available": bool(report),
        }
    )


@require_POST
def api_document_upload(request):
    language = current_ui_language(request)
    files = request.FILES.getlist("files") or request.FILES.getlist("file")
    if not files:
        return JsonResponse(
            {
                "ok": False,
                "error": "upload_none",
                "message": translate("errors.upload_none", language),
            },
            status=400,
        )
    if len(files) > 50:
        return JsonResponse(
            {
                "ok": False,
                "error": "too_many_files",
                "message": translate("errors.too_many_files", language),
            },
            status=400,
        )
    rename_existing = _as_bool(request.POST.get("rename_existing"))
    results: list[dict] = []
    errors: list[dict] = []
    created = replaced = 0
    for uploaded in files:
        try:
            result = register_upload(
                uploaded,
                original_name=getattr(uploaded, "name", "upload"),
                rename_existing=rename_existing,
            )
            job = None
            if result.created or result.replaced:
                try:
                    job = enqueue_ingestion(result.document)
                except Exception:  # pragma: no cover - queue failure is reported
                    logger.exception("Could not enqueue uploaded document %s", result.document.pk)
                if result.created:
                    created += 1
                if result.replaced:
                    replaced += 1
            document = result.document
            results.append(
                {
                    "ok": True,
                    "created": result.created,
                    "replaced": result.replaced,
                    "identical": result.identical,
                    "duplicate_content": result.duplicate_content,
                    "renamed": result.renamed,
                    "message": _upload_result_message(result, language),
                    "document": document_payload(
                        document, job=job, language=language
                    ),
                    "job": job_payload(job) if job is not None else None,
                }
            )
        except UploadError as exc:
            errors.append(
                {
                    "ok": False,
                    "filename": getattr(uploaded, "name", "upload"),
                    "error": type(exc).__name__,
                    "message": _upload_error_message(exc, language),
                }
            )
        except Exception:  # noqa: BLE001 - one bad file must not abort the batch
            logger.exception("Upload failed for %s", getattr(uploaded, "name", "upload"))
            errors.append(
                {
                    "ok": False,
                    "filename": getattr(uploaded, "name", "upload"),
                    "error": "upload_failed",
                    "message": translate("errors.upload_failed", language),
                }
            )
    status = 201 if created or replaced else (200 if results else 400)
    return JsonResponse(
        {
            "ok": bool(results),
            "results": results,
            "errors": errors,
            "created": created,
            "replaced": replaced,
        },
        status=status,
    )


@require_POST
def api_document_delete(request, document_id: int):
    language = current_ui_language(request)
    document = get_object_or_404(Document, pk=document_id)
    active = active_job_for(document)
    if active is not None and active.status == IngestionJob.Status.RUNNING:
        return JsonResponse(
            {
                "ok": False,
                "error": "document_running",
                "message": translate("errors.document_running_delete", language),
            },
            status=409,
        )
    deleted_id = document.pk
    delete_document(document)
    return JsonResponse({"ok": True, "deleted_id": deleted_id})


@require_POST
def api_document_reindex(request, document_id: int):
    language = current_ui_language(request)
    document = get_object_or_404(Document, pk=document_id)
    active = active_job_for(document)
    if active is not None and active.status == IngestionJob.Status.RUNNING:
        return JsonResponse(
            {
                "ok": False,
                "error": "document_running",
                "message": translate("errors.document_running_reindex", language),
            },
            status=409,
        )
    job = enqueue_ingestion(
        document,
        kind=IngestionJob.Kind.REINDEX,
        priority=3,
        replace_active=True,
    )
    return JsonResponse({"ok": True, "job": job_payload(job)})


@require_POST
def api_document_retry(request, document_id: int):
    language = current_ui_language(request)
    document = get_object_or_404(Document, pk=document_id)
    active = active_job_for(document)
    if active is not None and active.status == IngestionJob.Status.RUNNING:
        return JsonResponse(
            {
                "ok": False,
                "error": "document_running",
                "message": translate("errors.document_running_retry", language),
            },
            status=409,
        )
    job = retry_document(document)
    return JsonResponse({"ok": True, "job": job_payload(job)})


@require_GET
def api_job(request, job_id: int):
    job = get_object_or_404(
        IngestionJob.objects.select_related("document"), pk=job_id
    )
    language = current_ui_language(request)
    return JsonResponse(
        {
            "ok": True,
            "job": job_payload(job),
            "document": document_payload(
                job.document, job=job, language=language
            ),
        }
    )


def _quote_span(text: str, quote: str) -> tuple[int, int] | None:
    value = str(quote or "")
    if not value:
        return None
    position = text.find(value)
    if position >= 0:
        return position, position + len(value)
    normalized_quote = normalize_search(value)
    if not normalized_quote.text:
        return None
    normalized_text = normalize_search(text)
    position = normalized_text.text.find(normalized_quote.text)
    if position < 0:
        return None
    start, end = normalized_text.source_span(
        position, position + len(normalized_quote.text)
    )
    if end <= start:
        return None
    return start, end


@require_GET
def api_document_chunk(request, document_id: int, chunk_id: int):
    language = current_ui_language(request)
    chunk = DocumentChunk.objects.filter(pk=chunk_id, document_id=document_id).first()
    if chunk is None:
        return JsonResponse(
            {
                "ok": False,
                "error": "chunk_not_found",
                "message": translate("errors.chunk_not_found", language),
            },
            status=404,
        )
    quote = str(request.GET.get("quote") or "")[:MAX_QUOTE_CHARS]
    span = _quote_span(chunk.text, quote)
    return JsonResponse(
        {
            "ok": True,
            "chunk": {
                "id": chunk.pk,
                "document_id": chunk.document_id,
                "ordinal": chunk.ordinal,
                "text": chunk.text,
                "language": chunk.language,
                "chunk_type": chunk.chunk_type,
                "page_start": chunk.page_start,
                "page_end": chunk.page_end,
                "section_path": chunk.section_path,
                "token_count": chunk.token_count,
                "ocr": chunk.ocr,
            },
            "quote": quote,
            "highlight": {"start": span[0], "end": span[1]} if span else None,
            "matched": span is not None,
        }
    )


# ---------------------------------------------------------------------------
# Chat API
# ---------------------------------------------------------------------------
def _chat_input_response(error: ChatRequestError, language: str):
    return JsonResponse(
        {
            "ok": False,
            "error": error.code,
            "message": translate(f"errors.{error.code}", language),
        },
        status=400,
    )


@require_POST
def api_chat_ask(request):
    language = current_ui_language(request)
    try:
        chat_request = _parse_chat_request(request)
    except ChatRequestError as exc:
        return _chat_input_response(exc, language)
    started = _begin_generation(chat_request.generation_id)
    if started is None:
        return JsonResponse(
            {
                "ok": False,
                "error": "generation_in_progress",
                "message": translate("errors.generation_busy", language),
            },
            status=409,
        )
    generation_id, token = started
    try:
        pipeline = _build_pipeline(chat_request.conversation)
        result = pipeline.answer(
            chat_request.question,
            conversation=chat_request.conversation,
            document_ids=chat_request.scope_ids,
            direct_confirmed=chat_request.direct_confirmed,
            persist=chat_request.persist,
            cancellation=token,
            ui_language=language,
        )
        conversation = chat_request.conversation
        if conversation is not None and conversation.pk:
            conversation.refresh_from_db()
        payload = _chat_result_payload(
            result.as_dict(), conversation, chat_request.scope_mode
        )
        return JsonResponse(
            {
                "ok": True,
                "result": payload,
                "generation_id": generation_id,
                "conversation": (
                    conversation_payload(conversation) if conversation is not None else None
                ),
            }
        )
    except Exception:  # noqa: BLE001 - local runtime boundary
        logger.exception("Chat request failed")
        return JsonResponse(
            {
                "ok": False,
                "error": "generation_failed",
                "message": translate("errors.generation_failed", language),
            },
            status=500,
        )
    finally:
        _end_generation(generation_id)


@require_POST
def api_chat_stream(request):
    language = current_ui_language(request)
    try:
        chat_request = _parse_chat_request(request)
    except ChatRequestError as exc:
        return _chat_input_response(exc, language)
    started = _begin_generation(chat_request.generation_id)
    if started is None:
        return JsonResponse(
            {
                "ok": False,
                "error": "generation_in_progress",
                "message": translate("errors.generation_busy", language),
            },
            status=409,
        )
    generation_id, token = started

    def event_stream():
        try:
            yield ": connected\n\n"
            yield _sse(
                "open",
                {
                    "generation_id": generation_id,
                    "conversation_id": (
                        chat_request.conversation.pk
                        if chat_request.conversation is not None
                        else None
                    ),
                    "scope_mode": chat_request.scope_mode,
                },
            )
            pipeline = _build_pipeline(chat_request.conversation)
            for event in pipeline.stream_answer(
                chat_request.question,
                conversation=chat_request.conversation,
                document_ids=chat_request.scope_ids,
                direct_confirmed=chat_request.direct_confirmed,
                persist=chat_request.persist,
                cancellation=token,
                ui_language=language,
            ):
                kind = str(event.get("type") or "message")
                if kind == "result":
                    conversation = chat_request.conversation
                    if conversation is not None and conversation.pk:
                        conversation.refresh_from_db()
                    payload = _chat_result_payload(
                        event.get("result") or {},
                        conversation,
                        chat_request.scope_mode,
                    )
                    yield _sse("result", payload)
                else:
                    yield _sse(kind, event)
        except Exception:  # noqa: BLE001 - streaming boundary
            logger.exception("Streaming chat request failed")
            yield _sse(
                "error",
                {
                    "error": "generation_failed",
                    "message": translate("errors.generation_failed", language),
                },
            )
        finally:
            _end_generation(generation_id)

    response = _GenerationStreamingResponse(
        event_stream(),
        content_type="text/event-stream",
        generation_id=generation_id,
    )
    response["Cache-Control"] = "no-cache, no-store, must-revalidate"
    response["X-Accel-Buffering"] = "no"
    response["X-Generation-Id"] = generation_id
    return response


@require_POST
def api_chat_stop(request):
    language = current_ui_language(request)
    data = _payload(request)
    generation_id = str(data.get("generation_id") or "").strip()
    if not generation_id:
        return JsonResponse(
            {
                "ok": False,
                "error": "generation_id_required",
                "message": translate("errors.generation_id_required", language),
            },
            status=400,
        )
    cancelled = _cancel_generation(generation_id)
    return JsonResponse(
        {
            "ok": True,
            "cancelled": cancelled,
            "generation_id": generation_id,
        }
    )


@require_GET
def api_conversations(request):
    """Session-scoped history used by the chat sidebar after a first answer."""

    return JsonResponse(
        {
            "ok": True,
            "conversations": [
                conversation_payload(conversation)
                for conversation in _conversations_for(request)
            ],
        }
    )


@require_POST
def api_conversation_delete(request, conversation_id: int):
    conversation = _conversation_or_404(request, conversation_id)
    deleted_id = conversation.pk
    conversation.delete()
    return JsonResponse({"ok": True, "deleted_id": deleted_id})


# ---------------------------------------------------------------------------
# Exit endpoint (supervisor contract for scripts/run.sh, delivered in M11)
# ---------------------------------------------------------------------------
def _read_supervisor_pid() -> tuple[int | None, str]:
    path = Path(getattr(django_settings, "SUPERVISOR_PID_FILE", "")).expanduser()
    if not path or not path.is_file():
        return None, "no_pid"
    try:
        raw = path.read_text(encoding="utf-8").strip()
        pid = int(raw)
    except (OSError, ValueError):
        return None, "invalid_pid"
    if pid <= 1:
        return None, "invalid_pid"
    if pid == os.getpid():
        return None, "pid_self"
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return None, "stale_pid"
    except PermissionError:
        pass
    except OSError:
        return None, "signal_failed"
    return pid, ""


def _signal_process(pid: int) -> bool:
    try:
        os.kill(pid, signal.SIGTERM)
        return True
    except OSError:
        logger.exception("Could not signal supervisor PID %s", pid)
        return False


def _exit_error_context(code: str, language: str) -> dict:
    return {
        "error_code": code,
        "error_message": translate(f"errors.{code}", language),
        "error_title": translate("exit.failed_title", language),
        "error_help": translate("exit.failed_text", language),
    }


@require_POST
def exit_app(request):
    language = current_ui_language(request)
    if not _is_loopback(request):
        code = "not_local"
        if _wants_json(request):
            return JsonResponse(
                {"ok": False, "error": code}, status=403
            )
        return render(
            request,
            "ui/exit_error.html",
            _exit_error_context(code, language),
            status=403,
        )

    pid, code = _read_supervisor_pid()
    if pid is None:
        status = 503 if code in {"no_pid", "stale_pid"} else 400
        if _wants_json(request):
            return JsonResponse({"ok": False, "error": code}, status=status)
        return render(
            request,
            "ui/exit_error.html",
            _exit_error_context(code, language),
            status=status,
        )

    delay = float(getattr(django_settings, "EXIT_SIGNAL_DELAY_SECONDS", 0.35) or 0)
    if delay > 0:
        timer = threading.Timer(delay, _signal_process, args=(pid,))
        timer.daemon = True
        timer.start()
        signalled = True
    else:
        signalled = _signal_process(pid)

    if not signalled:
        code = "signal_failed"
        if _wants_json(request):
            return JsonResponse({"ok": False, "error": code}, status=500)
        return render(
            request,
            "ui/exit_error.html",
            _exit_error_context(code, language),
            status=500,
        )

    if _wants_json(request):
        return JsonResponse(
            {"ok": True, "stopping": True, "pid": pid, "delay_seconds": delay},
            status=202,
        )
    return redirect("ui:stopped")


__all__ = [
    "api_chat_ask",
    "api_chat_stop",
    "api_chat_stream",
    "api_conversation_delete",
    "api_conversations",
    "api_document_chunk",
    "api_document_delete",
    "api_document_detail",
    "api_document_reindex",
    "api_document_report",
    "api_document_retry",
    "api_document_upload",
    "api_documents",
    "api_job",
    "chat",
    "documents",
    "exit_app",
    "health",
    "home",
    "set_language",
    "settings_page",
    "settings_reset",
    "settings_update",
    "stopped",
]
