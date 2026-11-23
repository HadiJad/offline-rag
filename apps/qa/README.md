# `apps.qa` — grounded question answering

Orchestrates one QA turn: optional exam-bank lookup, conversation-aware query
rewriting, hybrid retrieval, bounded evidence packing, local LLM generation,
strict citation/quote verification, and persistence.

| File | Role |
|---|---|
| `pipeline.py` | `QAPipeline.answer()` / `stream_answer()`, `QAResult`, localized refusals, direct-mode confirmation |
| `context.py` | `[S#]` evidence block within the model context budget; truncation/drop reports |
| `verification.py` | Tolerant `ANSWER`/`SOURCES`/`QUOTES` parser and strict quote-in-source checks |
| `exams.py` | Question-bank lookup (exact/fuzzy, options included) and answer-key extraction |
| `conversation.py` | Bounded history and standalone follow-up rewriting |
| `prompts.py` + `prompts/*.txt` | Versioned, path-safe prompt templates |
| `models.py` | `Conversation`, `QATurn` with JSON citations/verification/exam data |

The package never imports a model runtime directly: it uses
`apps.llm.base.LLMBackend`, and it never retrieves outside
`apps.retrieval.search`. Tests inject a scripted backend, so no weights are
needed.

Safety defaults: temperature 0, answer only from selected documents, no answer
when evidence or verification is insufficient, and direct-model answers only
after explicit confirmation and labelled ungrounded.

Full documentation: [`docs/en/qa.md`](../../docs/en/qa.md) and
[`docs/fa/qa.md`](../../docs/fa/qa.md).
