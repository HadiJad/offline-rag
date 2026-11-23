# Chunking

Chunking turns extracted blocks into retrieval units. It is implemented in
`apps/ingestion/chunking.py` and deliberately lives after extraction: it never
re-parses a file and can be re-run cheaply from the extraction cache.

## Goals

1. **Precision** — child chunks are small enough for dense retrieval (default
   target 500 tokens, hard maximum 650).
2. **Context** — children are grouped into parent section chunks used later for
   context expansion, so an answer can be quoted with surrounding prose.
3. **Structure fidelity** — headings, tables, list items and exam questions are
   never broken in ways that change meaning.
4. **Provenance** — every chunk keeps page range, section path, source offsets,
   OCR flag/confidence and a content hash.

## Pipeline

```mermaid
flowchart LR
    B[Extraction blocks] --> U[Units + section tracking]
    U --> Q[Question grouping]
    Q --> S[Sentence/row splitting]
    S --> P[Token-aware packing + overlap]
    P --> C[Child chunks]
    C --> G[Parent groups per section]
    G --> D[(DocumentChunk rows)]
```

### 1. Units

Each extracted block becomes a unit. Heading units update a section stack
(`Chapter / Section / Subsection`), so every later unit records its section path.
List blocks with multiple lines are split into one unit per item; a list item is
never merged into the middle of another item.

### 2. Question grouping

Question-bank documents must keep a question, its options and its answer key in
one chunk. A block is treated as a question when:

- it starts with a question number (`1)`, `1.`, `۱-`, `سؤال ۲`, `Q3`, …) and
  contains a question cue (`?`, `؟`, «کدام», «چرا», `true/false`,
  fill-in-the-blank phrasing, `___`, …); or
- it is explicitly typed `question`; or
- it is followed by at least two option blocks with **letter** labels
  (`A) B)`, `الف) ب)`) and has a question cue/number; or
- it is a numbered true/false item.

Numbered lists are protected by a deliberate ambiguity rule: a numbered line
followed only by sequentially numbered lines with no question cue is a list, not
an MCQ. Options may still be numeric (`۱) ۲) ۳) ۴)`) when the question itself has
a cue.

The group continues through option blocks and answer/explanation lines. After a
question already has options and an answer, ordinary prose longer than a short
note stops the group, which prevents swallowing the following section. Groups
are capped at ~1400 tokens and 14 blocks, so a malformed document cannot create a
monster chunk. Question chunks are allowed to exceed the normal maximum (up to
`CHUNK_QUESTION_MAX_TOKENS`, default 1200) because separating a question from its
options is worse than a slightly larger chunk.

Parsed question metadata:

```json
{
  "has_options": true,
  "option_count": 4,
  "options": [
    {"label": "الف", "text": "شیراز"},
    {"label": "ب", "text": "تهران"}
  ],
  "answer": "پاسخ: ب",
  "has_answer": true,
  "question_number": "1",
  "question_format": "multiple_choice"
}
```

`question_format` is `multiple_choice`, `true_false`, `fill_blank` or
`descriptive`. The answer pipeline (M9) uses this metadata for option-by-option
evaluation and for "not found" decisions.

### 3. Sentence and row splitting

Long units are split into sentences, not arbitrary word windows. The splitter:

- recognizes `. ! ? ؟ ؛ ۔ …`;
- never splits inside `"…"` or `«…»`;
- protects decimals (`3.5`) and common abbreviations (`Dr.`, `e.g.`, `Fig.`,
  `ص.`, …);
- falls back to word-boundary splitting only when a single sentence exceeds the
  hard maximum.

Tables are split by rows only, and the header row plus Markdown separator are
repeated in every piece. A table row is never broken across chunks.

### 4. Packing and overlap

Sentences/items are packed until adding the next unit would exceed
`CHUNK_MAX_TOKENS`. The next chunk starts with a tail of the previous chunk worth
`CHUNK_OVERLAP_RATIO` of the target (default 12%). Headings, questions and tables
are never used as overlap, and overlap never crosses a section heading. Tiny
trailing chunks in the same section are merged back when they fit, avoiding
useless 5-token chunks.

A new heading always starts a new chunk, so a chunk never spans two sections and
its `section_path` is always accurate.

### 5. Parent chunks

Consecutive child chunks with the same section path are grouped while their
combined size stays under `CHUNK_PARENT_TARGET_TOKENS` (default 1400). Groups of
two or more children get a **parent** chunk:

- `is_parent = True`, `chunk_type = parent`;
- `metadata.retrieval_eligible = False` (parents are not embedded or searched);
- text is the deduplicated concatenation of child texts (exact suffix/prefix
  overlap from chunk overlap is removed);
- page/offset range covers all children.

Single-child sections have no parent; their child is directly usable and
neighbour expansion covers the rest. Retrieval expands a hit to its parent
within a token budget (`RETRIEVAL_CONTEXT_MAX_TOKENS`).

## Token counting

`TokenCounter` is a small protocol. The default `HeuristicTokenCounter` uses a
language-aware upper estimate (words × 1.35 or characters ÷ 3, whichever is
larger), which is deterministic and works with no model files. If
`CHUNK_TOKENIZER_PATH` points to a local Hugging Face tokenizer directory, a
`TransformersTokenCounter` loads it with `local_files_only=True` and counts exact
tokens. Loading failures fall back to the heuristic and are logged; the network
is never touched.

The chosen counter name is recorded in `document.metadata["chunking"]` and in the
chunking statistics for reproducibility.

## Persistence

`chunk_document(document, extraction_result)`:

1. builds drafts;
2. opens one database transaction;
3. deletes all existing `DocumentChunk` rows for the document;
4. inserts parent chunks and their children (unique `(document, ordinal)`),
   then orphan children;
5. sets `chunk_count` to the number of **child** chunks, stores parent count and
   chunking statistics in `Document.metadata`;
6. sets stage `chunked` and stage progress (extraction 25/50 + chunking 5).

Re-chunking is therefore idempotent: it replaces rows instead of appending.
Deleting a document cascades all chunks. `persist_chunks()` removes FTS rows and
FAISS vectors for the chunks it replaces before inserting new ones, so the
replace/delete boundary leaves no orphaned retrieval data (tested).

Every `DocumentChunk` stores display text, loose normalized search text and strict
search text (see the NLP chapter), so citations use the faithful original while
indexing uses the aggressive form.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `CHUNK_TARGET_TOKENS` | `500` | Soft target chunk size |
| `CHUNK_MAX_TOKENS` | `650` | Hard maximum before a new chunk |
| `CHUNK_MIN_TOKENS` | `60` | Tiny chunks below this are merged when possible |
| `CHUNK_OVERLAP_RATIO` | `0.12` | Fraction of the target repeated as overlap |
| `CHUNK_PARENT_TARGET_TOKENS` | `1400` | Maximum parent section size |
| `CHUNK_QUESTION_MAX_TOKENS` | `1200` | Question-with-options integrity bound |
| `CHUNK_INCLUDE_HEADINGS` | `1` | Keep standalone headings as chunks |
| `CHUNK_TOKENIZER_PATH` | empty | Optional local tokenizer directory |

Invalid values (`target < 20`, `max < target`, overlap outside 0–0.45) raise
`ValueError` at startup rather than producing bad chunks silently.

## Known limitations

- The question detector is heuristic. Unlabelled questions or unusual numbering
  may be treated as ordinary text; nothing is lost, but the answer pipeline will
  not see `question_format` metadata for them.
- Numeric-only question banks without `?`/cue words can be ambiguous with
  numbered lists; the current rule favours not misclassifying lists.
- Multi-column PDFs rely on PyMuPDF/Tesseract block order; chunking does not
  re-order blocks because that would risk breaking citations.
- Overlap is sentence/item based, so the actual overlap can be slightly above or
  below the configured ratio.

## Tests

`tests/unit/test_ingestion_chunking.py` covers sentence splitting (quotes,
decimals, abbreviations), fa/ar/en punctuation and ZWNJ/harakat preservation,
overlap and maximum sizes, heading section paths, table row integrity with
repeated headers, MCQ/true-false/fill-blank grouping (including Persian digits,
inline options and answer keys), numbered-list non-classification, parent/child
links, normalized/strict text, offsets/pages/languages, re-chunk idempotence and
cascade deletion.
