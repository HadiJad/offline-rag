# Grounded QA, verification and exam handling

Milestone 9 turns retrieved evidence into an answer that is **grounded, cited and
checked before it is shown**. The package is `apps.qa`; it depends on `apps.llm`
for generation and `apps.retrieval` for evidence, and never bypasses either.

The design rule is simple: *no answer is better than an unsupported answer*. A
missing model, missing evidence, failed quote check or model-reported
`NOT_FOUND` all become an explicit refusal — never a guess with decorative
citations.

## Pipeline

```mermaid
flowchart TD
    Q[Question] --> L[Language detection]
    L --> E{Exam question<br/>in the bank?}
    E -->|answer key| K[Answer from stored key]
    E -->|no key/unmatched| H[Load history + rewrite follow-up]
    H --> R[Hybrid retrieval with document scope]
    R --> S{Evidence sufficient?}
    S -->|no| N[Localized refusal]
    S -->|yes| C[Pack evidence within context budget]
    C --> G[Local LLM, temperature 0]
    G --> V{Parse + verify citations/quotes}
    V -->|ok| A[Grounded answer + citations]
    V -->|retry once| G
    V -->|still invalid| F[Withhold answer]
    K --> A
    Q -. no documents + confirmation .-> D[Direct model answer, labelled ungrounded]
```

| Module | Responsibility |
|---|---|
| `apps/qa/prompts.py` + `prompts/*.txt` | Versioned prompt templates and safe rendering |
| `apps/qa/context.py` | Evidence packing, `[S#]` labels, token budget, truncation/drop report |
| `apps/qa/verification.py` | Tolerant answer parser and strict citation/quote verifier |
| `apps/qa/exams.py` | Question-bank lookup and answer-key extraction |
| `apps/qa/conversation.py` | Bounded history window and standalone follow-up rewriting |
| `apps/qa/pipeline.py` | Orchestration, cancellation, streaming, persistence |
| `apps/qa/models.py` | `Conversation` and `QATurn` storage |

## Public API

```python
from apps.qa.pipeline import QAPipeline
from apps.retrieval.search import RetrievalFilters

pipeline = QAPipeline()                     # local backend + hybrid retriever

result = pipeline.answer(
    "پایتخت فرانسه کجاست؟",
    document_ids=(3, 7),                    # None = all READY docs, () = none
    conversation=conversation,              # optional persistence/history
    persist=True,
)
print(result.status, result.answer)
for citation in result.citations:
    print(citation["filename"], citation["page_start"], citation["quote"])
```

`answer()` returns one `QAResult`. `stream_answer()` yields events for the UI:

| Event | Payload | Meaning |
|---|---|---|
| `sources` | `sources` | Evidence labels and metadata, sent before generation |
| `status` | `status`, `mode`, `grounded` | Generation has started |
| `delta` | `text` | Streamed answer text |
| `reset` | `reason` | Discard the streamed draft (verification failed or cancelled) |
| `result` | `result` | Authoritative final `QAResult.as_dict()` |

A `reset` is always followed by a `result`; clients must treat the last event as
authoritative. The streamed draft is never persisted.

### Result statuses

| Status | Meaning |
|---|---|
| `answered` | Answer is shown; `verified=true` for grounded answers with a verified quote |
| `refused` | Explicit refusal: insufficient evidence, model-reported not-found, failed verification, invalid scope |
| `confirmation_required` | No documents selected; the UI must ask before direct-model mode |
| `error` | Retrieval/model/context failure; `refusal_reason` is one of `retrieval_failed`, `generation_failed`, `context_overflow`, `llm_unavailable` |
| `cancelled` | The user stopped generation; no partial answer is returned |

`refusal_reason` values include `invalid_question`, `insufficient_evidence`,
`not_found`, `verification_failed`, `invalid_direct_scope`, `direct_disabled`,
`answer_key_unrecognized`, `llm_unavailable`, `context_overflow`,
`retrieval_failed`, `generation_failed` and `cancelled`.

## Prompts

Templates are plain UTF-8 files under `apps/qa/prompts/`, named
`<name>_<version>.txt`. Structural labels are always English
(`ANSWER`, `SOURCES`, `QUOTES`) so parsing is deterministic; a language
instruction controls the answer language.

| Template | Purpose |
|---|---|
| `system_grounded_v1.txt` | Mandatory grounding, citation and quote rules |
| `user_grounded_v1.txt` | Conversation context, evidence, question |
| `language_fa/ar/en/mixed_v1.txt` | Output-language instruction |
| `rewrite_v1.txt` | Standalone follow-up query rewriting |
| `direct_system_v1.txt` / `direct_user_v1.txt` | Explicitly ungrounded direct mode |
| `verification_feedback_v1.txt` | Precise regeneration feedback |

* `QA_PROMPT_VERSION=v1` selects the version; invalid versions and template
  names are rejected (no path traversal).
* Only `$placeholder` substitution is used — no template expressions.
* A missing placeholder raises `PromptError` instead of sending broken text.
* Changing a prompt means adding a **new version** and changing
  `QA_PROMPT_VERSION`; old versions stay reviewable. Update tests and docs in
  the same commit.

The grounded prompt requires an inline `[S#]` after every factual sentence, a
short exact quotation for every cited source, and exactly `NOT_FOUND` when the
evidence is insufficient. It forbids outside knowledge, invented page numbers,
filenames or quotes.

## Evidence packing

`build_context()` reserves room for the answer and safety margin:

```text
evidence budget = LLM_CONTEXT_SIZE
                − LLM_MAX_TOKENS
                − QA_CONTEXT_SAFETY_TOKENS
                (optionally capped by QA_CONTEXT_MAX_TOKENS)
```

* At most `QA_MAX_CONTEXT_SOURCES` sources are packed.
* Sources are labelled `[S1]`, `[S2]`, … with filename, page and section.
* Duplicate/near-duplicate context is dropped and recorded.
* A too-large source is truncated at a word boundary and recorded
  (`source_truncated: S#`), never silently cut mid-word.
* Every dropped source is returned in `bundle.dropped` with a reason
  (`max_sources`, `token_budget`, `empty`, `duplicate_context`).
* If no evidence fits, `ContextBudgetError` is raised and the user gets an
  explicit `context_overflow` error — the model is not called with an empty or
  half-written prompt.
* `ContextSource.quote` is the exact retrieved child text, even when the
  evidence block includes parent/neighbour context. Quotes therefore remain
  verbatim.

## Verification

Generation is not trusted. `verify_answer()` parses the model output tolerantly
(markdown, Persian/Arabic labels, guillemets, missing labels) and then applies
strict checks:

1. Every `[S#]` must refer to supplied evidence.
2. Every quotation must occur verbatim in the cited source after **loose**
   normalization: harakat, tatweel, Persian/Arabic yeh and kaf, digits, ZWNJ and
   presentation forms cannot be used to fake a quote.
3. A quoted passage that occurs in another supplied source is reported as
   `quote_source_mismatch`, not accepted.
4. Every cited source must back at least one verified quote
   (`citation_without_quote`).
5. The answer must contain at least one inline citation
   (`answer_missing_inline_citations`). If the *only* problem is a missing
   inline marker and every cited source already has a verified quote, the
   citation is attached to the answer (`inline_citation_completed`) instead of
   discarding an otherwise grounded answer.
6. With `QA_REQUIRE_SENTENCE_CITATIONS=1`, long factual sentences without an
   inline citation are flagged (`uncited_claim`).
7. `NOT_FOUND` is a refusal, never an answer.
8. Quotes shorter than `QA_QUOTE_MIN_CHARS` (normalized) cannot prove anything.

On failure, `QA_STRICT_VERIFICATION=1` allows
`QA_MAX_VERIFICATION_RETRIES` (default 1) regeneration with the precise issue
list. If verification still fails, the answer is withheld and the user sees a
localized "could not be verified" refusal. Setting strict verification to `0`
returns the answer marked `verified=false` with warning codes — useful for
debugging, not recommended for production. No heuristic answer generator is
substituted at any point.

## Exam-style questions

`answer_exam_question()` uses the existing hybrid retriever restricted to
`DocumentChunk.ChunkType.QUESTION`. The chunker keeps each question, its
options and its answer key in one chunk, so an MCQ can never be retrieved
without its options.

Matching:

* normalization removes question numbering, harakat, yeh/kaf and digit variants;
* exact normalized match wins;
* fuzzy match uses token containment/Jaccard plus sequence similarity and must
  reach `QA_EXAM_MATCH_THRESHOLD` (default `0.90`; the M12 gold set measured a
  false match at `0.8727` and every real match at `1.0`);
* a fuzzy match needs at least two meaningful query tokens;
* when the user pastes the options, the question is compared with the
  stem-plus-options form as well;
* the lookup is scoped to the same document selection as normal QA.

Answer-key handling:

| Format | Behaviour |
|---|---|
| Multiple choice | Returns every selected option label (multi-correct supported) and a verbatim evidence line per selected option |
| True/false | Returns a canonical `true`/`false` verdict plus the stored key and citation |
| Fill in the blank | Returns the exact stored term |
| Descriptive | Returns the stored model answer |
| Key missing | `no_answer_key`; the pipeline falls back to grounded generation with a warning |
| Key unparseable | `needs_review` / `answer_key_unrecognized`; the pipeline refuses instead of guessing |

The exam path does **not** call the language model. If no question matches, QA
continues normally; a retrieval or exam-lookup failure never breaks the chat.

## Direct-model mode

If the user explicitly selects no documents (`document_ids=()`), the pipeline
does not silently answer from model memory. It returns
`status=confirmation_required` with a bilingual `confirmation` payload:

```json
{
  "messages": {"en": "...", "fa": "...", "ar": "..."},
  "confirm_label": {"en": "Yes, ask the model directly", "fa": "بله، مستقیم از مدل بپرس", "ar": "..."},
  "cancel_label": {"en": "No, let me select documents", "fa": "نه، اجازه بده سند انتخاب کنم", "ar": "..."}
}
```

Only a second call with `direct_confirmed=True` reaches the model. The result is
`mode=direct_model`, `grounded=false`, `verified=false`, has no citations, and
the UI must label it **“Answered by the model without documents”**. Retrieval is
not called in this mode. `QA_DIRECT_MODE_ENABLED=0` disables it entirely; a
non-empty scope combined with `direct_mode=True` is rejected.

The settings-page toggle `QA_MODEL_ONLY_MODE` (default off) enables an
explicitly model-only mode. Unlike confirmed direct mode, it requires no
confirmation and ignores the selected document scope: exam lookup, retrieval
and citation verification are skipped and the selected local or online model
answers directly. The result still uses `mode=direct_model` and
`grounded=false` internally, carries `model_only=true`, and stores
`metadata.model_only=true` on the turn. The chat UI shows the model-generated
disclosure below those answers; when the toggle is off, normal grounded
answering is unchanged.

## Conversation memory and follow-ups

* `Conversation` and `QATurn` store every terminal turn (answered or refused),
  with citations, verification details, exam data, warnings and retrieval
  metadata as JSON.
* `load_history()` reads only **answered** turns, newest
  `QA_MAX_HISTORY_TURNS`, in chronological order.
* `render_history()` caps the rendered history at `QA_HISTORY_CHARS` and
  truncates very long answers.
* A short question or a follow-up cue (`why`, `it`, `آن`, `چرا`, `لماذا`, …)
  triggers one small rewriting call. The rewrite must be a single line, is
  sanitized, and is rejected if it echoes prompt labels, says `NOT_FOUND`, is
  too long or equals the original. On any failure the original question is
  used.
* The standalone query is used for exam lookup and retrieval; it is stored on
  the turn for auditability.

## Streaming and cancellation

`stream_answer()` reuses the same preparation, retrieval, prompting and
verification as `answer()`. It yields source labels first, then model deltas,
then the final result. A `CancellationToken` is checked before retrieval, before
generation and between deltas.

* A pre-cancelled request returns `cancelled` without loading or calling the
  model.
* Cancellation during streaming stops the generator and discards the partial
  answer; a `reset` event tells the client to clear the draft.
* Only one generation runs at a time per process (llama.cpp contexts are not
  thread-safe). The UI (M10) must serialize generations.

## Persistence

`QATurn` sequence numbers are allocated inside a transaction per conversation.
The first turn sets the conversation title (truncated question) and detected
language. Refusals and confirmation-required turns are stored too, so history
is complete; only answered turns enter the memory window. Setting
`persist=False` performs no database writes.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `QA_PROMPT_VERSION` | `v1` | Prompt template version |
| `QA_MAX_HISTORY_TURNS` | `6` | Answered turns used as memory |
| `QA_HISTORY_CHARS` | `3600` | Rendered history character cap |
| `QA_STRICT_VERIFICATION` | `1` | Withhold answers that fail citation/quote checks |
| `QA_MAX_VERIFICATION_RETRIES` | `1` | Regeneration attempts with feedback |
| `QA_REQUIRE_SENTENCE_CITATIONS` | `0` | Flag long factual sentences without inline citations |
| `QA_QUOTE_MIN_CHARS` | `8` | Minimum normalized quote length |
| `QA_EXAM_ENABLED` | `1` | Question-bank lookup |
| `QA_EXAM_TOP_K` | `10` | Question-chunk candidates |
| `QA_EXAM_MATCH_THRESHOLD` | `0.90` | Minimum fuzzy question similarity |
| `QA_MAX_CONTEXT_SOURCES` | `6` | Maximum evidence blocks |
| `QA_CONTEXT_SAFETY_TOKENS` | `128` | Reserved context margin |
| `QA_CONTEXT_MAX_TOKENS` | `0` | Extra evidence cap; 0 = derive from LLM settings |
| `QA_DIRECT_MODE_ENABLED` | `1` | Allow confirmed direct-model mode |
| `QA_MODEL_ONLY_MODE` | `0` | Answer only with the selected model; skip documents |
| `QA_REWRITE_MAX_TOKENS` | `96` | Rewrite output budget |
| `QA_REWRITE_MAX_CHARS` | `320` | Accepted rewrite length |

## Tests

```bash
.venv/bin/python -m pytest tests/unit/test_qa_*.py -q
```

96 tests cover prompt rendering/path safety, context budgets/truncation/dedup,
parser tolerance, every verification failure, harakat/yeh/kaf/digit/ZWNJ quote
parity, all exam formats and multi-correct keys, question-with-options matching,
history loading and rewrite failures, localized refusals, direct-mode
confirmation, exam answers without generation, follow-up rewriting, persistence,
stream events, cancellation, context overflow, model/retrieval failure and
missing-runtime reporting. Tests inject a scripted `LLMBackend`; no weights are
needed.

## Known limitations

* The LLM faithfulness pass is **not enabled**: verification is deterministic
  quote/citation checking. An optional second-pass semantic check is planned
  after the evaluation harness can measure its benefit.
* Quote verification proves that quoted text exists in the cited source, not
  that the surrounding paraphrase is a complete logical entailment. The prompt
  and strict refusal reduce, but cannot eliminate, subtle misinterpretation.
* Answer keys are trusted once parsed. A wrong key in the source produces a
  wrong exam answer with an accurate citation; `needs_review` catches only
  unrecognizable keys.
* True/false answers use canonical `true`/`false` in the `answer` field; the
  original stored key is retained in `exam.answer` and the UI/localization layer
  should translate the verdict.
* Conversation memory is a bounded window of question/answer text, not a
  structured entity memory. Very long chats intentionally forget old turns.
* One generation at a time; there is no request queue inside the process yet.

## How to change

* **Prompts/policy** — add `*_v2.txt` files, set `QA_PROMPT_VERSION=v2`, update
  parser tests and this document.
* **Verification strictness** — `QA_STRICT_VERIFICATION`,
  `QA_MAX_VERIFICATION_RETRIES`, `QA_REQUIRE_SENTENCE_CITATIONS`,
  `QA_QUOTE_MIN_CHARS`; M12 measured deterministic refusal/quote validity, while
  an LLM-as-judge faithfulness pass remains deferred (D-019).
* **Retrieval scope/context** — tune `QA_MAX_CONTEXT_SOURCES`,
  `QA_CONTEXT_SAFETY_TOKENS`, `LLM_MAX_TOKENS`, `LLM_CONTEXT_SIZE`.
* **Exam matching** — `QA_EXAM_MATCH_THRESHOLD`, `QA_EXAM_TOP_K`; inspect
  `ExamMatch.kind`/`score` in stored turn metadata. Add new option-label or
  answer-key patterns in `apps/qa/exams.py` with fixtures.
* **Another generation backend** — inject any `LLMBackend` into `QAPipeline`;
  do not add provider-specific logic to `apps/qa`.
