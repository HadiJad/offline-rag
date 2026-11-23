"""Conversation memory window and standalone follow-up rewriting.

A follow-up such as “و دربارهٔ چه سالی بود؟” or “why?” is meaningless to the
retriever on its own.  The pipeline asks the local model to rewrite it as one
standalone query using a bounded window of recent answered turns.  The rewrite
is sanitized and falls back to the original question on any failure, so a chat
never breaks because a small model ignored the instruction.

Only user questions and final answers are used as context; retrieved evidence
and hidden prompts are never persisted in the memory window.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from django.conf import settings

from apps.llm.base import CancellationToken, GenerationOptions, LLMBackend
from apps.qa.models import Conversation, QATurn
from apps.qa.prompts import rewrite_prompt

DEFAULT_HISTORY_TURNS = 6
DEFAULT_HISTORY_CHARS = 3600
DEFAULT_REWRITE_MAX_CHARS = 320
DEFAULT_REWRITE_TOKENS = 96

_FOLLOWUP_CUE_RE = re.compile(
    r"(?:^|[\s،,.;:!?])(?:"
    r"and|also|what about|how about|why|how|when|where|who|which|"
    r"it|its|that|this|they|them|those|these|he|she|his|her|"
    r"explain more|more details|continue|elaborate|"
    r"و|همچنین|درباره|راجع به|چرا|چگونه|چه زمانی|کجا|چه کسی|کدام|"
    r"آن|این|او|ایشان|آنه?ا|بیشتر|توضیح|ادامه|"
    r"و?أیضا|لماذا|كيف|متى|أين|من|أي|هذا|هذه|ذلك|تلك|هم|هن|المزيد"
    r")(?:$|[\s،,.;:!?])",
    re.IGNORECASE,
)
_LABEL_PREFIX_RE = re.compile(
    r"^\s*(?:standalone\s+(?:query|question)|query|question|پرسش|سؤال|سوال|جستجو)\s*[:：\-–]\s*",
    re.IGNORECASE,
)
_PROMPT_ECHO_RE = re.compile(
    r"(?:conversation:|latest question:|standalone query:|evidence:|system:)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class HistoryTurn:
    question: str
    answer: str
    standalone_question: str = ""

    def as_dict(self) -> dict:
        return {
            "question": self.question,
            "answer": self.answer,
            "standalone_question": self.standalone_question,
        }


@dataclass
class RewriteResult:
    question: str
    original: str
    rewritten: bool = False
    warnings: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "question": self.question,
            "original": self.original,
            "rewritten": self.rewritten,
            "warnings": list(self.warnings),
        }


def _setting_int(name: str, default: int) -> int:
    try:
        return int(getattr(settings, name, default))
    except (TypeError, ValueError):
        return default


def load_history(
    conversation: Conversation | None,
    *,
    max_turns: int | None = None,
) -> list[HistoryTurn]:
    """Load the most recent answered turns in chronological order."""

    if conversation is None or not getattr(conversation, "pk", None):
        return []
    limit = max(
        0,
        int(
            max_turns
            if max_turns is not None
            else _setting_int("QA_MAX_HISTORY_TURNS", DEFAULT_HISTORY_TURNS)
        ),
    )
    if limit == 0:
        return []
    rows = list(
        conversation.turns.filter(status=QATurn.Status.ANSWERED)
        .order_by("-sequence")
        .values("question", "standalone_question", "answer")[:limit]
    )
    rows.reverse()
    return [
        HistoryTurn(
            question=str(row["question"]),
            answer=str(row["answer"]),
            standalone_question=str(row["standalone_question"] or ""),
        )
        for row in rows
    ]


def render_history(
    turns: list[HistoryTurn] | tuple[HistoryTurn, ...],
    *,
    max_chars: int | None = None,
) -> str:
    """Render a bounded, human-readable conversation window for a prompt."""

    limit = max(
        200,
        int(
            max_chars
            if max_chars is not None
            else _setting_int("QA_HISTORY_CHARS", DEFAULT_HISTORY_CHARS)
        ),
    )
    blocks: list[str] = []
    used = 0
    for turn in reversed(list(turns)):
        question = " ".join(str(turn.question or "").split())
        answer = " ".join(str(turn.answer or "").split())
        if len(answer) > 600:
            answer = answer[:600].rstrip() + " …"
        block = f"User: {question}\nAssistant: {answer}"
        if used + len(block) > limit and blocks:
            break
        blocks.append(block)
        used += len(block) + 2
    blocks.reverse()
    return "\n\n".join(blocks)


def needs_rewrite(question: str, history: list[HistoryTurn] | tuple[HistoryTurn, ...]) -> bool:
    """Cheap conservative check; false positives only cost one small call."""

    if not history:
        return False
    text = str(question or "").strip()
    if not text:
        return False
    if _FOLLOWUP_CUE_RE.search(text):
        return True
    words = re.findall(r"[^\s]+", text)
    # Short questions such as “۳ سال بعد؟” usually depend on the previous turn.
    return len(words) <= 5 and len(text) <= 80


def sanitize_rewrite(raw: str, original: str) -> str | None:
    """Return a safe standalone query, or ``None`` to keep the original."""

    text = str(raw or "").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"^\s*```.*\n", "", text)
    text = re.sub(r"\n\s*```\s*$", "", text)
    line = next((item.strip() for item in text.split("\n") if item.strip()), "")
    if not line:
        return None
    line = _LABEL_PREFIX_RE.sub("", line).strip()
    line = line.strip("\"'`«»“”")
    line = re.sub(r"\s+", " ", line).strip()
    if not line or len(line) > _setting_int("QA_REWRITE_MAX_CHARS", DEFAULT_REWRITE_MAX_CHARS):
        return None
    if _PROMPT_ECHO_RE.search(line):
        return None
    if line.upper().startswith(("NOT_FOUND", "ANSWER:", "SOURCES:")):
        return None
    if line.casefold() == str(original or "").strip().casefold():
        return None
    return line


def rewrite_question(
    question: str,
    history: list[HistoryTurn] | tuple[HistoryTurn, ...],
    backend: LLMBackend | None,
    *,
    cancellation: CancellationToken | None = None,
) -> RewriteResult:
    """Rewrite a follow-up into a standalone query; never raise for model errors."""

    original = str(question or "").strip()
    result = RewriteResult(question=original, original=original)
    if backend is None or not needs_rewrite(original, history):
        return result
    if cancellation is not None and cancellation.is_cancelled:
        result.warnings.append("rewrite_cancelled")
        return result
    prompt = rewrite_prompt(original, render_history(history))
    try:
        raw = backend.generate_text(
            [{"role": "user", "content": prompt}],
            options=GenerationOptions(
                max_tokens=_setting_int("QA_REWRITE_MAX_TOKENS", DEFAULT_REWRITE_TOKENS),
                temperature=0.0,
            ),
            cancellation=cancellation,
        )
    except Exception as exc:  # noqa: BLE001 - rewriting is an optional aid
        result.warnings.append(f"rewrite_failed: {exc}")
        return result
    if cancellation is not None and cancellation.is_cancelled:
        result.warnings.append("rewrite_cancelled")
        return result
    rewritten = sanitize_rewrite(raw, original)
    if rewritten is None:
        result.warnings.append("rewrite_rejected")
        return result
    result.question = rewritten
    result.rewritten = True
    return result


def conversation_title(question: str, *, limit: int = 120) -> str:
    value = " ".join(str(question or "").split())
    if len(value) > limit:
        value = value[:limit].rstrip() + " …"
    return value or "New conversation"


__all__ = [
    "DEFAULT_HISTORY_TURNS",
    "HistoryTurn",
    "RewriteResult",
    "conversation_title",
    "load_history",
    "needs_rewrite",
    "render_history",
    "rewrite_question",
    "sanitize_rewrite",
]
