"""Grounded QA orchestration: rewrite, retrieve, pack, generate, verify, store.

The pipeline is deliberately backend-injectable so the full behaviour can be
tested without model weights.  The public surface is:

``QAPipeline.answer(...)``
    return one :class:`QAResult` after verification and optional regeneration.

``QAPipeline.stream_answer(...)``
    yield status/source/delta/reset/result events for the UI.  The final result
    is authoritative; a ``reset`` event means the streamed draft failed
    verification and must be cleared.

Safety rules:

* no answer without sufficient retrieval evidence;
* ``NOT_FOUND`` and failed verification become localized refusals, never raw
  unsupported text;
* direct-model mode requires an explicitly empty document scope *and* explicit
  confirmation, and its result is labelled ungrounded;
* exam answers come from the stored question bank, not from generation;
* cancellation stops generation between tokens and stores no partial answer.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field

from django.conf import settings
from django.db import transaction
from django.db.models import Max

from apps.llm.base import (
    CancellationToken,
    ChatMessage,
    LLMBackend,
    LLMContextOverflowError,
    LLMError,
)
from apps.llm.registry import default_generation_options, get_llm_backend
from apps.nlp.language import detect_language
from apps.qa.context import ContextBudgetError, ContextBundle, build_context
from apps.qa.conversation import (
    HistoryTurn,
    conversation_title,
    load_history,
    render_history,
    rewrite_question,
)
from apps.qa.exams import (
    STATUS_ANSWERED as EXAM_ANSWERED,
)
from apps.qa.exams import (
    STATUS_NEEDS_REVIEW as EXAM_NEEDS_REVIEW,
)
from apps.qa.exams import (
    ExamAnswer,
    answer_exam_question,
)
from apps.qa.models import Conversation, QATurn
from apps.qa.prompts import (
    SUPPORTED_LANGUAGES,
    direct_system_prompt,
    direct_user_prompt,
    grounded_system_prompt,
    grounded_user_prompt,
    prompt_version,
    verification_feedback_prompt,
)
from apps.qa.verification import VerificationReport, verify_answer
from apps.retrieval.search import (
    RetrievalFilters,
    SearchResponse,
    search_documents,
)

logger = logging.getLogger(__name__)

STATUS_ANSWERED = "answered"
STATUS_REFUSED = "refused"
STATUS_CONFIRMATION_REQUIRED = "confirmation_required"
STATUS_ERROR = "error"
STATUS_CANCELLED = "cancelled"

MODE_GROUNDED = "grounded"
MODE_DIRECT = "direct_model"
MODE_EXAM = "exam"

DEFAULT_TOP_K = 8
DEFAULT_STRICT_VERIFICATION = True
DEFAULT_MAX_VERIFICATION_RETRIES = 1
DEFAULT_MAX_HISTORY_TURNS = 6

_REFUSALS = {
    "en": {
        "invalid_question": "Please enter a question.",
        "no_documents_selected": "No documents are selected.",
        "direct_disabled": "Direct model mode is disabled.",
        "insufficient_evidence": (
            "The selected documents do not contain enough evidence to answer this question."
        ),
        "not_found": "The answer to this question was not found in the selected documents.",
        "verification_failed": (
            "The generated answer could not be verified against the evidence, so it was "
            "withheld to avoid presenting unsupported information."
        ),
        "llm_unavailable": (
            "The local language model is unavailable. Check its installation and model path."
        ),
        "context_overflow": (
            "The retrieved evidence does not fit the model context window. Increase "
            "LLM_CONTEXT_SIZE or reduce the number of sources."
        ),
        "retrieval_failed": "Searching the documents failed.",
        "generation_failed": "Answer generation failed.",
        "cancelled": "Answer generation was stopped.",
        "answer_key_unrecognized": (
            "The stored answer key for this exam question could not be interpreted reliably."
        ),
        "invalid_direct_scope": (
            "Direct model mode is only allowed when no documents are selected."
        ),
        "confirmation_required": (
            "No documents are selected. Continuing would answer from the model's general "
            "knowledge without support from your files. Confirm direct-model mode to continue."
        ),
    },
    "fa": {
        "invalid_question": "لطفاً یک پرسش وارد کنید.",
        "no_documents_selected": "هیچ سندی انتخاب نشده است.",
        "direct_disabled": "حالت پاسخ مستقیم مدل غیرفعال است.",
        "insufficient_evidence": (
            "شواهد کافی در اسناد انتخاب‌شده برای پاسخ به این پرسش وجود ندارد."
        ),
        "not_found": "پاسخ این پرسش در اسناد انتخاب‌شده یافت نشد.",
        "verification_failed": (
            "پاسخ تولیدشده با شواهد اسناد تأیید نشد و برای جلوگیری از ارائهٔ اطلاعات "
            "بی‌پشتوانه ارائه نشد."
        ),
        "llm_unavailable": (
            "مدل زبانی محلی در دسترس نیست. نصب و مسیر مدل را بررسی کنید."
        ),
        "context_overflow": (
            "شواهد بازیابی‌شده در پنجرهٔ زمینهٔ مدل جا نمی‌شود. مقدار LLM_CONTEXT_SIZE را "
            "افزایش دهید یا تعداد منابع را کاهش دهید."
        ),
        "retrieval_failed": "جست‌وجو در اسناد با خطا روبه‌رو شد.",
        "generation_failed": "تولید پاسخ با خطا روبه‌رو شد.",
        "cancelled": "تولید پاسخ متوقف شد.",
        "answer_key_unrecognized": (
            "کلید پاسخ ذخیره‌شده برای این پرسش آزمونی به‌طور مطمئن قابل تفسیر نیست."
        ),
        "invalid_direct_scope": (
            "حالت مستقیم فقط زمانی مجاز است که هیچ سندی انتخاب نشده باشد."
        ),
        "confirmation_required": (
            "هیچ سندی انتخاب نشده است. ادامه دادن یعنی پاسخ بر پایهٔ دانش عمومی مدل و "
            "بدون اتکا به اسناد شماست. برای ادامه، حالت مستقیم را تأیید کنید."
        ),
    },
    "ar": {
        "invalid_question": "يرجى إدخال سؤال.",
        "no_documents_selected": "لم يتم اختيار أي مستند.",
        "direct_disabled": "وضع الإجابة المباشرة من النموذج معطّل.",
        "insufficient_evidence": (
            "لا تحتوي المستندات المحددة على أدلة كافية للإجابة عن هذا السؤال."
        ),
        "not_found": "لم يتم العثور على إجابة هذا السؤال في المستندات المحددة.",
        "verification_failed": (
            "تعذّر التحقق من الإجابة المولّدة مقابل الأدلة، لذلك لم تُعرض لتجنب تقديم "
            "معلومات غير مدعومة."
        ),
        "llm_unavailable": (
            "النموذج اللغوي المحلي غير متاح. تحقق من التثبيت ومسار النموذج."
        ),
        "context_overflow": (
            "الأدلة المسترجعة لا تتسع لنافذة سياق النموذج. زد LLM_CONTEXT_SIZE أو قلّل "
            "عدد المصادر."
        ),
        "retrieval_failed": "فشل البحث في المستندات.",
        "generation_failed": "فشل توليد الإجابة.",
        "cancelled": "تم إيقاف توليد الإجابة.",
        "answer_key_unrecognized": (
            "تعذّر تفسير مفتاح الإجابة المخزّن لهذا السؤال بشكل موثوق."
        ),
        "invalid_direct_scope": (
            "لا يُسمح بالوضع المباشر إلا عند عدم اختيار أي مستند."
        ),
        "confirmation_required": (
            "لم يتم اختيار أي مستند. المتابعة تعني الإجابة من المعرفة العامة للنموذج "
            "دون الاستناد إلى ملفاتك. أكّد الوضع المباشر للمتابعة."
        ),
    },
}
_ERROR_REASONS = {
    "llm_unavailable",
    "retrieval_failed",
    "generation_failed",
}
_CONFIRMATION_LABELS = {
    "en": {
        "confirm": "Yes, ask the model directly",
        "cancel": "No, let me select documents",
    },
    "fa": {
        "confirm": "بله، مستقیم از مدل بپرس",
        "cancel": "نه، اجازه بده سند انتخاب کنم",
    },
    "ar": {
        "confirm": "نعم، اسأل النموذج مباشرة",
        "cancel": "لا، دعني أختار المستندات",
    },
}


def confirmation_payload() -> dict:
    """Trilingual confirmation dialog content for direct-model mode.

    The answer field is localized to the question language, while the payload
    keeps English, Persian and Arabic labels so the client can render the
    selected interface language.
    """

    return {
        "messages": {
            language: _REFUSALS[language]["confirmation_required"]
            for language in ("en", "fa", "ar")
        },
        "confirm_label": {
            language: labels["confirm"]
            for language, labels in _CONFIRMATION_LABELS.items()
        },
        "cancel_label": {
            language: labels["cancel"]
            for language, labels in _CONFIRMATION_LABELS.items()
        },
    }


def refusal_message(language: str, reason: str) -> str:
    table = _REFUSALS.get(language) or _REFUSALS["en"]
    return table.get(reason, table["insufficient_evidence"])


def _setting(name: str, default):
    return getattr(settings, name, default)


def _setting_bool(name: str, default: bool) -> bool:
    value = getattr(settings, name, default)
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _setting_int(name: str, default: int) -> int:
    try:
        return int(getattr(settings, name, default))
    except (TypeError, ValueError):
        return default


def confidence_label(value: float) -> str:
    if value >= 0.70:
        return "high"
    if value >= 0.45:
        return "medium"
    return "low"


@dataclass
class QAResult:
    status: str
    mode: str
    grounded: bool
    answer: str
    question: str
    standalone_question: str = ""
    rewritten: bool = False
    verified: bool = False
    citations: list[dict] = field(default_factory=list)
    sources: list[dict] = field(default_factory=list)
    confidence: float = 0.0
    confidence_label: str = "low"
    refusal_reason: str = ""
    warnings: list[str] = field(default_factory=list)
    verification: dict = field(default_factory=dict)
    retrieval: dict = field(default_factory=dict)
    exam: dict = field(default_factory=dict)
    model_name: str = ""
    language: str = ""
    latency_ms: int = 0
    turn_id: int | None = None
    requires_confirmation: bool = False
    confirmation: dict = field(default_factory=dict)
    model_only: bool = False

    @property
    def ok(self) -> bool:
        return self.status == STATUS_ANSWERED

    def as_dict(self) -> dict:
        return {
            "status": self.status,
            "mode": self.mode,
            "grounded": self.grounded,
            "answer": self.answer,
            "question": self.question,
            "standalone_question": self.standalone_question,
            "rewritten": self.rewritten,
            "verified": self.verified,
            "citations": list(self.citations),
            "sources": list(self.sources),
            "confidence": round(float(self.confidence), 4),
            "confidence_label": self.confidence_label,
            "refusal_reason": self.refusal_reason,
            "warnings": list(self.warnings),
            "verification": dict(self.verification),
            "retrieval": dict(self.retrieval),
            "exam": dict(self.exam),
            "model_name": self.model_name,
            "language": self.language,
            "latency_ms": self.latency_ms,
            "turn_id": self.turn_id,
            "requires_confirmation": self.requires_confirmation,
            "confirmation": dict(self.confirmation),
            "model_only": self.model_only,
        }


@dataclass
class _Prepared:
    question: str
    standalone: str
    rewritten: bool
    language: str
    prompt_language: str
    mode: str
    conversation: Conversation | None
    persist: bool
    started: float
    filters: RetrievalFilters
    backend: LLMBackend | None = None
    messages: list[ChatMessage] = field(default_factory=list)
    bundle: ContextBundle | None = None
    retrieval: SearchResponse | None = None
    exam: ExamAnswer | None = None
    warnings: list[str] = field(default_factory=list)
    direct_confirmed: bool = False
    model_only: bool = False
    ui_language: str = ""


def _dedupe(values: Sequence[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        text = str(value)
        if text and text not in seen:
            seen.add(text)
            result.append(text)
    return result


def _retrieval_summary(response: SearchResponse | None) -> dict:
    if response is None:
        return {}
    return {
        "query": response.query,
        "normalized_query": response.normalized_query,
        "mode": response.mode,
        "confidence": round(response.confidence, 4),
        "confidence_label": response.confidence_label,
        "evidence_sufficient": response.evidence_sufficient,
        "refusal_reason": response.refusal_reason,
        "warnings": list(response.warnings),
        "stats": dict(response.stats),
        "hit_count": len(response.hits),
        "top_chunk_ids": [hit.chunk_id for hit in response.hits[:8]],
    }


def _citations_from_report(
    report: VerificationReport, bundle: ContextBundle
) -> list[dict]:
    quotes = {
        int(item["source_index"]): str(item["quote"])
        for item in report.verified_quotes
    }
    citations: list[dict] = []
    for identifier in sorted(set(report.citation_ids)):
        source = bundle.source(identifier)
        if source is None:
            continue
        data = source.citation()
        if identifier in quotes:
            data["quote"] = quotes[identifier]
        data["verified"] = identifier in quotes
        citations.append(data)
    return citations


_ANSWER_MARKER_RE = re.compile(r"(?:ANSWER|پاسخ|جواب)\s*[:：]", re.IGNORECASE)
_SECTION_MARKER_RE = re.compile(
    r"\b(?:SOURCES|QUOTES)\s*:"
    r"|(?:^|\n)\s*[*_#>\-\s]*(?:منابع|نقل\s*قول)\s*[:：]"
)
_STREAM_HOLD_CHARS = 24
_STREAM_PREAMBLE_LIMIT = 200


class _AnswerStreamFilter:
    """Project streamed model tokens onto the ANSWER body shown in the UI.

    The model is asked for structured ``ANSWER:`` / ``SOURCES:`` / ``QUOTES:``
    output.  The UI should only display the answer body while generating, so
    this filter drops any preamble before the ``ANSWER:`` marker and stops at
    the ``SOURCES:``/``QUOTES:`` sections.  Unstructured answers (no marker)
    pass through once enough text has arrived.
    """

    def __init__(self) -> None:
        self._buffer = ""
        self._state = "preamble"
        self._started = False

    def _emit(self, text: str) -> str:
        if not self._started:
            text = text.lstrip("\n \t")
            self._started = bool(text)
        return text

    def feed(self, text: str) -> str:
        if not text or self._state == "done":
            return ""
        self._buffer += text
        if self._state == "preamble":
            match = _ANSWER_MARKER_RE.search(self._buffer)
            if match is not None:
                self._buffer = self._buffer[match.end() :]
                self._state = "answer"
            elif len(self._buffer) >= _STREAM_PREAMBLE_LIMIT:
                self._state = "answer"
            else:
                return ""
        boundary = _SECTION_MARKER_RE.search(self._buffer)
        if boundary is not None:
            output = self._buffer[: boundary.start()].rstrip()
            self._buffer = ""
            self._state = "done"
            return self._emit(output)
        if len(self._buffer) > _STREAM_HOLD_CHARS:
            output = self._buffer[:-_STREAM_HOLD_CHARS]
            self._buffer = self._buffer[-_STREAM_HOLD_CHARS :]
            return self._emit(output)
        return ""

    def flush(self) -> str:
        if self._state == "done":
            return ""
        output = self._buffer
        self._buffer = ""
        self._state = "done"
        return self._emit(output)


_LOOP_MAX_UNIT_CHARS = 48
_LOOP_MIN_REPEATS = 3
_LOOP_MIN_BLOCK_CHARS = 36
_LOOP_WINDOW_CHARS = 640
_LOOP_CHECK_EVERY_CHARS = 8
_LOOP_RE = re.compile(
    rf"(.{{1,{_LOOP_MAX_UNIT_CHARS}}}?)\1{{{_LOOP_MIN_REPEATS - 1},}}",
    re.DOTALL,
)
_REPETITION_WARNING = "repetition_truncated"


def _find_repeated_tail(text: str) -> int | None:
    """Return the start index of a degenerate repeated block in ``text``.

    Small quantized instruction models occasionally fall into a decoding loop
    (for example emitting the same token or phrase dozens of times).  The
    pattern below looks for any unit of up to ``_LOOP_MAX_UNIT_CHARS`` repeated
    at least three times consecutively within the trailing window and returns
    the position where that run began.  Whitespace-only runs and very short
    blocks are ignored so normal punctuation or lists do not trip it.
    """

    if len(text) < _LOOP_MIN_BLOCK_CHARS:
        return None
    window = text[-_LOOP_WINDOW_CHARS:]
    offset = len(text) - len(window)
    for match in _LOOP_RE.finditer(window):
        if match.end() - match.start() < _LOOP_MIN_BLOCK_CHARS:
            continue
        unit = match.group(1)
        if not unit.strip():
            continue
        return offset + match.start()
    return None


class _RepetitionGuard:
    """Detect and cut degenerate model decoding loops while streaming."""

    def __init__(self) -> None:
        self._text = ""
        self._last_check = 0
        self._cut: int | None = None

    @property
    def tripped(self) -> bool:
        return self._cut is not None

    @property
    def output(self) -> str:
        """The safe accumulated text: everything before any detected loop."""

        if self._cut is None:
            return self._text
        return self._text[: self._cut]

    def feed(self, text: str) -> str:
        if self.tripped or not text:
            return ""
        start = len(self._text)
        self._text += text
        if len(self._text) - self._last_check < _LOOP_CHECK_EVERY_CHARS:
            return text
        self._last_check = len(self._text)
        cut = _find_repeated_tail(self._text)
        if cut is None:
            return text
        self._cut = cut
        if cut <= start:
            return ""
        return self._text[start:cut]

    def flush(self) -> str:
        return ""


class _CombinedCancellation:
    """Cancellation token that also honours an internal loop-guard stop."""

    def __init__(self, external: CancellationToken | None = None) -> None:
        self._external = external
        self._local = CancellationToken()

    def cancel(self) -> None:
        self._local.cancel()

    def reset(self) -> None:
        self._local.reset()

    @property
    def is_cancelled(self) -> bool:
        if self._local.is_cancelled:
            return True
        return bool(self._external is not None and self._external.is_cancelled)

    def __bool__(self) -> bool:
        return self.is_cancelled


class QAPipeline:
    """Orchestrates one grounded QA turn (and optional streaming)."""

    def __init__(
        self,
        *,
        backend: LLMBackend | None = None,
        retriever=search_documents,
        exam_retriever=None,
        conversation: Conversation | None = None,
        top_k: int | None = None,
    ) -> None:
        self._backend = backend
        self.retriever = retriever
        self.exam_retriever = exam_retriever or retriever
        self.conversation = conversation
        self.top_k = top_k

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def answer(
        self,
        question: str,
        *,
        conversation: Conversation | None = None,
        filters: RetrievalFilters | None = None,
        document_ids: Sequence[int] | None = None,
        direct_mode: bool = False,
        direct_confirmed: bool = False,
        use_history: bool = True,
        persist: bool = True,
        language: str | None = None,
        ui_language: str | None = None,
        cancellation: CancellationToken | None = None,
        on_delta=None,
    ) -> QAResult:
        prepared, early = self._prepare(
            question,
            conversation=conversation,
            filters=filters,
            document_ids=document_ids,
            direct_mode=direct_mode,
            direct_confirmed=direct_confirmed,
            use_history=use_history,
            persist=persist,
            language=language,
            ui_language=ui_language,
            cancellation=cancellation,
        )
        if early is not None:
            return self._persist(prepared, early)

        retries = 0
        if prepared.mode != MODE_DIRECT:
            retries = max(
                0,
                _setting_int(
                    "QA_MAX_VERIFICATION_RETRIES", DEFAULT_MAX_VERIFICATION_RETRIES
                ),
            )
            if not _setting_bool("QA_STRICT_VERIFICATION", DEFAULT_STRICT_VERIFICATION):
                retries = 0
        messages = prepared.messages
        result: QAResult | None = None
        for attempt in range(retries + 1):
            try:
                raw, cancelled = self._generate_raw(
                    prepared, messages, cancellation, on_delta=on_delta
                )
            except LLMContextOverflowError as exc:
                result = self._build_result(
                    prepared,
                    status=STATUS_ERROR,
                    reason="context_overflow",
                    warnings=_dedupe(prepared.warnings + [str(exc)]),
                )
                break
            except LLMError as exc:
                result = self._build_result(
                    prepared,
                    status=STATUS_ERROR,
                    reason="generation_failed",
                    warnings=_dedupe(prepared.warnings + [str(exc)]),
                )
                break
            except Exception as exc:  # noqa: BLE001 - local runtime boundary
                logger.exception("QA generation failed")
                result = self._build_result(
                    prepared,
                    status=STATUS_ERROR,
                    reason="generation_failed",
                    warnings=_dedupe(prepared.warnings + [str(exc)]),
                )
                break
            if cancelled:
                result = self._build_result(
                    prepared,
                    status=STATUS_CANCELLED,
                    reason="cancelled",
                    warnings=_dedupe(prepared.warnings + ["generation_cancelled"]),
                )
                break
            result, retry_messages = self._evaluate(prepared, raw, attempt, retries)
            if result is not None or retry_messages is None:
                break
            messages = retry_messages
        if result is None:
            result = self._build_result(
                prepared,
                status=STATUS_ERROR,
                reason="generation_failed",
                warnings=_dedupe(prepared.warnings + ["empty_generation_result"]),
            )
        return self._persist(prepared, result)

    def stream_answer(
        self,
        question: str,
        *,
        conversation: Conversation | None = None,
        filters: RetrievalFilters | None = None,
        document_ids: Sequence[int] | None = None,
        direct_mode: bool = False,
        direct_confirmed: bool = False,
        use_history: bool = True,
        persist: bool = True,
        language: str | None = None,
        ui_language: str | None = None,
        cancellation: CancellationToken | None = None,
    ) -> Iterator[dict]:
        prepared, early = self._prepare(
            question,
            conversation=conversation,
            filters=filters,
            document_ids=document_ids,
            direct_mode=direct_mode,
            direct_confirmed=direct_confirmed,
            use_history=use_history,
            persist=persist,
            language=language,
            ui_language=ui_language,
            cancellation=cancellation,
        )
        if early is not None:
            yield {"type": "result", "result": self._persist(prepared, early).as_dict()}
            return

        if prepared.bundle is not None:
            yield {
                "type": "sources",
                "sources": prepared.bundle.citations(),
            }
        yield {
            "type": "status",
            "status": "generating",
            "mode": prepared.mode,
            "grounded": prepared.mode != MODE_DIRECT,
        }

        retries = 0
        if prepared.mode != MODE_DIRECT:
            retries = max(
                0,
                _setting_int(
                    "QA_MAX_VERIFICATION_RETRIES", DEFAULT_MAX_VERIFICATION_RETRIES
                ),
            )
            if not _setting_bool("QA_STRICT_VERIFICATION", DEFAULT_STRICT_VERIFICATION):
                retries = 0
        messages = prepared.messages
        result: QAResult | None = None
        for attempt in range(retries + 1):
            parts: list[str] = []
            cancelled = False
            stream_filter = (
                _AnswerStreamFilter() if prepared.mode != MODE_DIRECT else None
            )
            guard = _RepetitionGuard()
            stop_token = _CombinedCancellation(cancellation)
            try:
                if cancellation is not None and cancellation.is_cancelled:
                    cancelled = True
                else:
                    for delta in prepared.backend.generate(
                        messages,
                        options=default_generation_options(),
                        cancellation=stop_token,
                    ):
                        if cancellation is not None and cancellation.is_cancelled:
                            cancelled = True
                            break
                        text = str(delta)
                        safe = guard.feed(text)
                        if safe:
                            parts.append(safe)
                            visible = stream_filter.feed(safe) if stream_filter else safe
                            if visible:
                                yield {"type": "delta", "text": visible}
                        if guard.tripped:
                            if _REPETITION_WARNING not in prepared.warnings:
                                prepared.warnings.append(_REPETITION_WARNING)
                            break
                    if cancellation is not None and cancellation.is_cancelled:
                        cancelled = True
            except LLMContextOverflowError as exc:
                result = self._build_result(
                    prepared,
                    status=STATUS_ERROR,
                    reason="context_overflow",
                    warnings=_dedupe(prepared.warnings + [str(exc)]),
                )
            except LLMError as exc:
                result = self._build_result(
                    prepared,
                    status=STATUS_ERROR,
                    reason="generation_failed",
                    warnings=_dedupe(prepared.warnings + [str(exc)]),
                )
            except Exception as exc:  # noqa: BLE001 - local runtime boundary
                logger.exception("QA streaming generation failed")
                result = self._build_result(
                    prepared,
                    status=STATUS_ERROR,
                    reason="generation_failed",
                    warnings=_dedupe(prepared.warnings + [str(exc)]),
                )
            if result is not None:
                break
            if cancelled:
                result = self._build_result(
                    prepared,
                    status=STATUS_CANCELLED,
                    reason="cancelled",
                    warnings=_dedupe(prepared.warnings + ["generation_cancelled"]),
                )
                break
            tail = stream_filter.flush() if stream_filter else ""
            if tail:
                yield {"type": "delta", "text": tail}
            raw = guard.output
            result, retry_messages = self._evaluate(prepared, raw, attempt, retries)
            if result is not None or retry_messages is None:
                break
            messages = retry_messages
            yield {"type": "reset", "reason": "verification_failed"}
        if result is None:
            result = self._build_result(
                prepared,
                status=STATUS_ERROR,
                reason="generation_failed",
                warnings=_dedupe(prepared.warnings + ["empty_generation_result"]),
            )
        result = self._persist(prepared, result)
        if result.status != STATUS_ANSWERED and result.refusal_reason:
            yield {"type": "reset", "reason": result.refusal_reason}
        yield {"type": "result", "result": result.as_dict()}

    # ------------------------------------------------------------------
    # Preparation
    # ------------------------------------------------------------------
    def _prepare(
        self,
        question: str,
        *,
        conversation: Conversation | None,
        filters: RetrievalFilters | None,
        document_ids: Sequence[int] | None,
        direct_mode: bool,
        direct_confirmed: bool,
        use_history: bool,
        persist: bool,
        language: str | None,
        ui_language: str | None = None,
        cancellation: CancellationToken | None = None,
    ) -> tuple[_Prepared, QAResult | None]:
        started = time.perf_counter()
        raw_question = str(question or "").strip()
        detected = detect_language(raw_question).code
        selected_language = str(language or detected or "en").lower()
        if selected_language not in SUPPORTED_LANGUAGES:
            selected_language = "en"
        prompt_language = selected_language if selected_language in SUPPORTED_LANGUAGES else "en"
        refusal_language = prompt_language
        if ui_language:
            candidate = str(ui_language).strip().lower()
            if candidate in SUPPORTED_LANGUAGES:
                refusal_language = candidate
        active_conversation = conversation or self.conversation
        normalized_filters = self._normalize_filters(filters, document_ids)
        prepared = _Prepared(
            question=raw_question,
            standalone=raw_question,
            rewritten=False,
            language=selected_language,
            prompt_language=prompt_language,
            mode=MODE_GROUNDED,
            conversation=active_conversation,
            persist=persist,
            started=started,
            filters=normalized_filters,
            direct_confirmed=direct_confirmed,
            ui_language=refusal_language,
        )

        if not raw_question:
            return prepared, self._build_result(
                prepared,
                status=STATUS_REFUSED,
                reason="invalid_question",
            )

        if cancellation is not None and cancellation.is_cancelled:
            return prepared, self._build_result(
                prepared,
                status=STATUS_CANCELLED,
                reason="cancelled",
            )

        # Settings-controlled model-only mode answers directly with the
        # selected local or online model.  It deliberately skips exam lookup,
        # retrieval and the direct-mode confirmation step.
        if _setting_bool("QA_MODEL_ONLY_MODE", False):
            prepared.mode = MODE_DIRECT
            prepared.model_only = True
            history = load_history(active_conversation) if use_history else []
            backend, error = self._resolve_backend()
            if backend is None:
                return prepared, self._build_result(
                    prepared,
                    status=STATUS_ERROR,
                    reason="llm_unavailable",
                    warnings=[error] if error else [],
                )
            prepared.backend = backend
            prepared.messages = self._direct_messages(
                raw_question, history, prompt_language
            )
            return prepared, None

        direct_requested = direct_mode or (
            normalized_filters.document_ids is not None
            and len(normalized_filters.document_ids) == 0
        )
        if direct_requested:
            prepared.mode = MODE_DIRECT
            if (
                normalized_filters.document_ids is not None
                and len(normalized_filters.document_ids) > 0
            ):
                return prepared, self._build_result(
                    prepared,
                    status=STATUS_REFUSED,
                    reason="invalid_direct_scope",
                )
            if not _setting_bool("QA_DIRECT_MODE_ENABLED", True):
                return prepared, self._build_result(
                    prepared,
                    status=STATUS_REFUSED,
                    reason="direct_disabled",
                )
            if not direct_confirmed:
                return prepared, self._build_result(
                    prepared,
                    status=STATUS_CONFIRMATION_REQUIRED,
                    reason="confirmation_required",
                    requires_confirmation=True,
                )
            history = load_history(active_conversation) if use_history else []
            backend, error = self._resolve_backend()
            if backend is None:
                return prepared, self._build_result(
                    prepared,
                    status=STATUS_ERROR,
                    reason="llm_unavailable",
                    warnings=[error] if error else [],
                )
            prepared.backend = backend
            prepared.messages = self._direct_messages(
                raw_question, history, prompt_language
            )
            return prepared, None

        history = load_history(active_conversation) if use_history else []

        exam: ExamAnswer | None = None
        if _setting_bool("QA_EXAM_ENABLED", True):
            exam = answer_exam_question(
                raw_question,
                filters=normalized_filters,
                retriever=self.exam_retriever,
            )
            early = self._exam_early(prepared, exam)
            if early is not None:
                return prepared, early
            if exam.matched:
                prepared.warnings.append("exam_question_without_answer_key")

        backend, error = self._resolve_backend()
        if backend is None:
            return prepared, self._build_result(
                prepared,
                status=STATUS_ERROR,
                reason="llm_unavailable",
                warnings=_dedupe(prepared.warnings + ([error] if error else [])),
                exam=exam.as_dict() if exam and exam.matched else None,
            )
        prepared.backend = backend

        rewrite = rewrite_question(
            raw_question, history, backend, cancellation=cancellation
        )
        prepared.standalone = rewrite.question
        prepared.rewritten = rewrite.rewritten
        prepared.warnings.extend(rewrite.warnings)
        if cancellation is not None and cancellation.is_cancelled:
            return prepared, self._build_result(
                prepared,
                status=STATUS_CANCELLED,
                reason="cancelled",
            )

        if rewrite.rewritten and (exam is None or not exam.matched):
            second = answer_exam_question(
                rewrite.question,
                filters=normalized_filters,
                retriever=self.exam_retriever,
            )
            if second.matched:
                exam = second
                prepared.warnings.append("exam_question_matched_after_rewrite")
            early = self._exam_early(prepared, second)
            if early is not None:
                return prepared, early
        prepared.exam = exam if exam and exam.matched else None

        retrieval_filters = normalized_filters
        if (
            exam is not None
            and exam.matched
            and exam.document_id is not None
            and (
                normalized_filters.document_ids is None
                or exam.document_id in normalized_filters.document_ids
            )
        ):
            retrieval_filters = RetrievalFilters(
                document_ids=(exam.document_id,),
                languages=normalized_filters.languages,
                chunk_types=normalized_filters.chunk_types,
            )
        prepared.filters = retrieval_filters

        try:
            response = self.retriever(
                rewrite.question,
                filters=retrieval_filters,
                top_k=self.top_k,
            )
        except Exception as exc:  # noqa: BLE001 - retrieval boundary
            logger.exception("QA retrieval failed")
            return prepared, self._build_result(
                prepared,
                status=STATUS_ERROR,
                reason="retrieval_failed",
                warnings=_dedupe(prepared.warnings + [str(exc)]),
                exam=prepared.exam.as_dict() if prepared.exam else None,
            )
        prepared.retrieval = response
        prepared.warnings.extend(response.warnings)

        if not isinstance(response, SearchResponse) or not response.evidence_sufficient:
            # Retrieval reasons are diagnostic only; the user-facing distinction
            # is "insufficient evidence" versus a model-reported NOT_FOUND.
            # The original reason stays visible in ``result.retrieval``.
            return prepared, self._build_result(
                prepared,
                status=STATUS_REFUSED,
                reason="insufficient_evidence",
                exam=prepared.exam.as_dict() if prepared.exam else None,
            )

        options = default_generation_options()
        try:
            bundle = build_context(response, backend, output_tokens=options.max_tokens)
        except ContextBudgetError as exc:
            return prepared, self._build_result(
                prepared,
                status=STATUS_ERROR,
                reason="context_overflow",
                warnings=_dedupe(prepared.warnings + [str(exc)]),
            )
        prepared.bundle = bundle
        prepared.warnings.extend(bundle.warnings)
        history_text = render_history(history) if history else ""
        prepared.messages = [
            ChatMessage("system", grounded_system_prompt(prompt_language)),
            ChatMessage(
                "user",
                grounded_user_prompt(
                    rewrite.question,
                    bundle.evidence,
                    history_text,
                ),
            ),
        ]
        return prepared, None

    def _exam_early(self, prepared: _Prepared, exam: ExamAnswer) -> QAResult | None:
        if exam.status == EXAM_ANSWERED:
            prepared.mode = MODE_EXAM
            prepared.standalone = prepared.standalone or prepared.question
            return self._build_result(
                prepared,
                status=STATUS_ANSWERED,
                answer=exam.answer,
                citations=list(exam.citations),
                sources=list(exam.citations),
                confidence=exam.match_score,
                verification={
                    "ok": True,
                    "kind": "answer_key",
                    "match_kind": exam.match_kind,
                    "match_score": round(exam.match_score, 4),
                },
                grounded=True,
                verified=True,
                exam=exam.as_dict(),
            )
        if exam.status == EXAM_NEEDS_REVIEW:
            prepared.mode = MODE_EXAM
            return self._build_result(
                prepared,
                status=STATUS_REFUSED,
                reason="answer_key_unrecognized",
                citations=list(exam.citations),
                confidence=exam.match_score,
                exam=exam.as_dict(),
                warnings=_dedupe(prepared.warnings + exam.warnings),
            )
        return None

    # ------------------------------------------------------------------
    # Evaluation / result construction
    # ------------------------------------------------------------------
    def _evaluate(
        self,
        prepared: _Prepared,
        raw: str,
        attempt: int,
        max_retries: int,
    ) -> tuple[QAResult | None, list[ChatMessage] | None]:
        if prepared.mode == MODE_DIRECT:
            answer = str(raw or "").strip()
            if not answer:
                return (
                    self._build_result(
                        prepared,
                        status=STATUS_ERROR,
                        reason="generation_failed",
                        warnings=_dedupe(prepared.warnings + ["empty_direct_answer"]),
                    ),
                    None,
                )
            return (
                self._build_result(
                    prepared,
                    status=STATUS_ANSWERED,
                    answer=answer,
                    grounded=False,
                    verified=False,
                    confidence=0.0,
                    verification={"ok": True, "kind": "ungrounded"},
                ),
                None,
            )

        if prepared.bundle is None:
            return (
                self._build_result(
                    prepared,
                    status=STATUS_ERROR,
                    reason="generation_failed",
                    warnings=_dedupe(prepared.warnings + ["missing_context"]),
                ),
                None,
            )
        report = verify_answer(raw, prepared.bundle)
        if report.ok:
            return (
                self._build_result(
                    prepared,
                    status=STATUS_ANSWERED,
                    answer=report.parsed.answer,
                    citations=_citations_from_report(report, prepared.bundle),
                    sources=[source.as_dict() for source in prepared.bundle.sources],
                    confidence=(
                        prepared.retrieval.confidence
                        if prepared.retrieval is not None
                        else 0.0
                    ),
                    verification=report.as_dict(),
                    grounded=True,
                    verified=True,
                ),
                None,
            )
        if report.parsed.not_found:
            return (
                self._build_result(
                    prepared,
                    status=STATUS_REFUSED,
                    reason="not_found",
                    verification=report.as_dict(),
                    warnings=_dedupe(prepared.warnings + ["model_reported_not_found"]),
                ),
                None,
            )
        strict = _setting_bool("QA_STRICT_VERIFICATION", DEFAULT_STRICT_VERIFICATION)
        issue_lines = report.feedback_lines() or ["The answer failed citation verification."]
        if strict and attempt < max_retries:
            feedback = verification_feedback_prompt(
                issue_lines, prepared.prompt_language
            )
            retry_messages = list(prepared.messages) + [
                ChatMessage("user", feedback)
            ]
            return None, retry_messages
        if not strict:
            answer = report.parsed.answer or str(raw or "").strip()
            if not answer:
                return (
                    self._build_result(
                        prepared,
                        status=STATUS_ERROR,
                        reason="generation_failed",
                        verification=report.as_dict(),
                        warnings=_dedupe(prepared.warnings + ["empty_unverified_answer"]),
                    ),
                    None,
                )
            return (
                self._build_result(
                    prepared,
                    status=STATUS_ANSWERED,
                    answer=answer,
                    citations=_citations_from_report(report, prepared.bundle),
                    sources=[source.as_dict() for source in prepared.bundle.sources],
                    confidence=(
                        prepared.retrieval.confidence
                        if prepared.retrieval is not None
                        else 0.0
                    ),
                    verification=report.as_dict(),
                    grounded=True,
                    verified=False,
                    warnings=_dedupe(
                        prepared.warnings
                        + [f"verification_{issue.code}" for issue in report.issues]
                    ),
                ),
                None,
            )
        return (
            self._build_result(
                prepared,
                status=STATUS_REFUSED,
                reason="verification_failed",
                verification=report.as_dict(),
                warnings=_dedupe(
                    prepared.warnings
                    + [f"verification_{issue.code}" for issue in report.issues]
                ),
            ),
            None,
        )

    def _build_result(
        self,
        prepared: _Prepared,
        *,
        status: str,
        reason: str = "",
        answer: str | None = None,
        citations: list[dict] | None = None,
        sources: list[dict] | None = None,
        confidence: float | None = None,
        verification: dict | None = None,
        grounded: bool | None = None,
        verified: bool = False,
        warnings: list[str] | None = None,
        exam: dict | None = None,
        requires_confirmation: bool = False,
    ) -> QAResult:
        if answer is None:
            refusal_language = prepared.ui_language or prepared.prompt_language
            answer = refusal_message(refusal_language, reason) if reason else ""
        if confidence is None:
            confidence = (
                prepared.retrieval.confidence
                if prepared.retrieval is not None
                else 0.0
            )
        if grounded is None:
            grounded = bool(
                prepared.retrieval is not None
                and prepared.retrieval.evidence_sufficient
                and status == STATUS_ANSWERED
            )
        all_warnings = _dedupe(list(prepared.warnings) + list(warnings or []))
        retrieval = (
            _retrieval_summary(prepared.retrieval)
            if prepared.retrieval is not None
            else {}
        )
        if prepared.bundle is not None:
            retrieval["context"] = {
                "tokens": prepared.bundle.tokens,
                "budget_tokens": prepared.bundle.budget_tokens,
                "output_tokens": prepared.bundle.output_tokens,
                "truncated": prepared.bundle.truncated,
                "dropped": prepared.bundle.dropped,
                "source_count": prepared.bundle.source_count,
            }
        return QAResult(
            status=status,
            mode=prepared.mode,
            grounded=bool(grounded),
            answer=str(answer or ""),
            question=prepared.question,
            standalone_question=prepared.standalone,
            rewritten=prepared.rewritten,
            verified=bool(verified),
            citations=list(citations or []),
            sources=list(sources or []),
            confidence=round(float(confidence), 4),
            confidence_label=confidence_label(float(confidence)),
            refusal_reason=reason,
            warnings=all_warnings,
            verification=dict(verification or {}),
            retrieval=retrieval,
            exam=dict(exam or {}),
            model_name=getattr(prepared.backend, "model_name", "") or "",
            language=prepared.language,
            latency_ms=max(0, round((time.perf_counter() - prepared.started) * 1000)),
            requires_confirmation=requires_confirmation or reason == "confirmation_required",
            confirmation=(
                confirmation_payload()
                if requires_confirmation or reason == "confirmation_required"
                else {}
            ),
            model_only=prepared.model_only,
        )

    # ------------------------------------------------------------------
    # Generation / storage
    # ------------------------------------------------------------------
    def _generate_raw(
        self,
        prepared: _Prepared,
        messages: Sequence[ChatMessage],
        cancellation: CancellationToken | None,
        *,
        on_delta=None,
    ) -> tuple[str, bool]:
        if prepared.backend is None:
            raise LLMError("No language-model backend is configured")
        if cancellation is not None and cancellation.is_cancelled:
            return "", True
        parts: list[str] = []
        guard = _RepetitionGuard()
        stop_token = _CombinedCancellation(cancellation)
        for delta in prepared.backend.generate(
            messages,
            options=default_generation_options(),
            cancellation=stop_token,
        ):
            if cancellation is not None and cancellation.is_cancelled:
                return guard.output, True
            text = str(delta)
            safe = guard.feed(text)
            if safe:
                parts.append(safe)
                if on_delta is not None and safe:
                    on_delta(safe)
            if guard.tripped:
                if _REPETITION_WARNING not in prepared.warnings:
                    prepared.warnings.append(_REPETITION_WARNING)
                break
        return guard.output, bool(cancellation is not None and cancellation.is_cancelled)

    def _resolve_backend(self) -> tuple[LLMBackend | None, str]:
        if self._backend is not None:
            return self._backend, ""
        try:
            return get_llm_backend(), ""
        except (LLMError, ValueError, ImportError, OSError) as exc:
            logger.warning("Local LLM unavailable: %s", exc)
            return None, str(exc)
        except Exception as exc:  # noqa: BLE001 - report an explicit unavailable state
            logger.exception("Unexpected LLM resolution failure")
            return None, str(exc)

    def _direct_messages(
        self,
        question: str,
        history: list[HistoryTurn],
        prompt_language: str,
    ) -> list[ChatMessage]:
        user = direct_user_prompt(question)
        history_text = render_history(history) if history else ""
        if history_text:
            user = (
                "RECENT CONVERSATION (not evidence; use only for references):\n"
                f"{history_text}\n\n{user}"
            )
        return [
            ChatMessage("system", direct_system_prompt(prompt_language)),
            ChatMessage("user", user),
        ]

    @staticmethod
    def _normalize_filters(
        filters: RetrievalFilters | None,
        document_ids: Sequence[int] | None,
    ) -> RetrievalFilters:
        base = filters or RetrievalFilters()
        ids = base.document_ids
        if document_ids is not None:
            if isinstance(document_ids, (int, str)):
                document_ids = (document_ids,)  # type: ignore[assignment]
            ids = tuple(int(value) for value in document_ids)
        return RetrievalFilters(
            document_ids=ids,
            languages=base.languages,
            chunk_types=base.chunk_types,
        )

    def _persist(self, prepared: _Prepared, result: QAResult) -> QAResult:
        if not prepared.persist or prepared.conversation is None:
            return result
        conversation = prepared.conversation
        if conversation.pk is None:
            conversation.save()
        changed = False
        if not conversation.title:
            conversation.title = conversation_title(prepared.question)
            changed = True
        if not conversation.language:
            conversation.language = prepared.language
            changed = True
        if changed:
            conversation.save()
        metadata = {
            "rewrite": {
                "rewritten": prepared.rewritten,
                "standalone_question": prepared.standalone,
            },
            "prompt_version": prompt_version(),
            "direct_confirmed": prepared.direct_confirmed,
            "model_only": prepared.model_only,
            "filters": {
                "document_ids": (
                    list(prepared.filters.document_ids)
                    if prepared.filters.document_ids is not None
                    else None
                ),
                "languages": (
                    list(prepared.filters.languages)
                    if prepared.filters.languages is not None
                    else None
                ),
                "chunk_types": (
                    list(prepared.filters.chunk_types)
                    if prepared.filters.chunk_types is not None
                    else None
                ),
            },
        }
        with transaction.atomic():
            last = (
                conversation.turns.aggregate(max_sequence=Max("sequence"))[
                    "max_sequence"
                ]
                or 0
            )
            turn = QATurn.objects.create(
                conversation=conversation,
                sequence=last + 1,
                question=prepared.question,
                standalone_question=prepared.standalone,
                answer=result.answer,
                mode=result.mode,
                status=result.status,
                grounded=result.grounded,
                verified=result.verified,
                refusal_reason=result.refusal_reason,
                citations=result.citations,
                sources=result.sources,
                verification=result.verification,
                exam=result.exam,
                warnings=result.warnings,
                metadata={
                    **metadata,
                    "retrieval": result.retrieval,
                    "confidence": result.confidence,
                    "confidence_label": result.confidence_label,
                    "confirmation": result.confirmation,
                },
                model_name=result.model_name,
                latency_ms=result.latency_ms,
            )
        result.turn_id = turn.pk
        return result


__all__ = [
    "QAPipeline",
    "QAResult",
    "STATUS_ANSWERED",
    "STATUS_CANCELLED",
    "STATUS_CONFIRMATION_REQUIRED",
    "STATUS_ERROR",
    "STATUS_REFUSED",
    "confidence_label",
    "confirmation_payload",
    "refusal_message",
]
