# How to modify the system

The project is deliberately modular. Each extension point has an interface, a
registry or settings, and tests. Change one layer at a time and run the
evaluation harness before trusting a retrieval/answer change.

## Add a file format

1. Add an extractor under `apps/ingestion/extractors/` implementing
   `Extractor.extract(context) -> ExtractionResult`. Use the existing
   `TextBlock` types and preserve page/section/offset metadata.
2. Register it in `apps/ingestion/extractors/__init__.py` in `_EXTRACTOR_LIST`.
3. Teach `apps/documents/services.py:sniff_file` the byte signature/container
   family. Never select a parser from the extension alone.
4. Add fixtures and a test in `tests/unit/test_ingestion_extractors.py`,
   including a malformed/encrypted file.
5. Document the family in [ingestion](ingestion.md) and
   [`THIRD_PARTY_LICENSES.md`](../../THIRD_PARTY_LICENSES.md) if a dependency was
   added.

The pipeline, chunker and indexer need no changes.

## Swap the LLM

The contract is `apps/llm/base.py:LLMBackend`: `model_name`, `context_size`,
`generate()` yielding text deltas, `count_tokens()`, `generate_text()` and
cancellation. The llama.cpp implementation is
`apps/llm/llama_cpp_backend.py`; profile discovery/validation is
`apps/llm/profiles.py` and `apps/llm/registry.py`.

For another GGUF:

1. Put the file under `models/llm/` (or set `LLM_MODEL_PATH`/the per-profile
   path) and update `scripts/models.lock` with its size, SHA-256 and
   commit-pinned URL.
2. Adjust `LLM_PROFILE`, `LLM_CONTEXT_SIZE`, `LLM_GPU_LAYERS`, threads and the
   chat format if the template is not embedded.
3. Run `python manage.py llm_status` and `scripts/eval.py --llm auto`.

For a non-llama.cpp backend, implement `LLMBackend` in a new module and make
`apps/llm/registry.py` construct it. Keep the same streaming, cancellation,
context-size and error-wrapping behaviour. Grounded QA, verification, exam
fallback and direct mode depend only on the interface.

## Swap the embedding model or reranker

`apps/retrieval/embeddings.py` and `apps/retrieval/rerank.py` expose resolver
functions and import-guarded local implementations.

1. Set `EMBEDDING_MODEL_PATH` or `RERANKER_MODEL_PATH` to a local
   sentence-transformers directory.
2. Keep `RETRIEVAL_DEVICE` (`cpu`/`cuda`/`mps`) and batch sizes appropriate for
   the host.
3. Delete `data/indexes/faiss/` and re-index every document. The metadata
   sidecar detects a model/dimension change and refuses to mix vector spaces.
4. Measure with `scripts/eval.py --embedding auto --reranker auto`; the
   deterministic hash/heuristic default is a pipeline test, not a quality
   benchmark.

Never let `auto` silently fall back to the hash backend in production. The hash
backend exists for tests and explicit development only.

## Add or change an OCR engine

Implement `apps/ingestion/ocr.py:OCREngine` (`name`, `languages`, `is_available`,
`recognize`) and inject it into `extract_file(..., ocr_engine=...)` or the
pipeline. Keep per-block confidence, language selection and the content-addressed
cache. A missing traineddata file must be reported, not hidden.

To add a language, install the Tesseract data (or add it to
`scripts/models.lock`), set `OCR_LANGUAGES`, and add fixtures. OCR is optional:
when it is unavailable the page keeps its native text and the report warns.

## Change chunking

All knobs are settings: `CHUNK_TARGET_TOKENS`, `CHUNK_MAX_TOKENS`,
`CHUNK_MIN_TOKENS`, `CHUNK_OVERLAP_RATIO`, `CHUNK_PARENT_TARGET_TOKENS`,
`CHUNK_QUESTION_MAX_TOKENS`, `CHUNK_INCLUDE_HEADINGS` and
`CHUNK_TOKENIZER_PATH`.

Structural rules live in `apps/ingestion/chunking.py` (sentence splitting,
heading paths, table rows, question+options grouping). If you change them:

1. Keep the parent/child invariant and question+options integrity.
2. Preserve display text and source offsets exactly.
3. Run `tests/unit/test_ingestion_chunking.py` and then re-index a small corpus
   and run `scripts/eval.py --tune`.

Chunk size affects retrieval quality and context budget; do not tune it on one
question.

## Add a language

1. `apps/nlp/constants.py` and `language.py` — letters, stopwords, detection
   cues and the language code.
2. `apps/nlp/normalize.py` — any script-specific normalization (preserve the
   display text and keep the transform idempotent).
3. `apps/nlp/tokenize.py` — word/n-gram/stem rules if the script needs them.
4. `apps/nlp/variants.py` — spelling/variant generation.
5. Language choices in `Document`/`DocumentChunk`, UI labels in
   `apps/ui/i18n.py`, and prompt instructions in `apps/qa/prompts/`.
6. Add fixtures to the NLP tests and gold-set items (documents, retrieval,
   unanswerable, exam).

Cross-lingual retrieval still depends on the embedding model; mark such probes
`requires_dense` so the deterministic run reports them as skipped instead of
failed.

## Change prompts or answer policy

Prompts are versioned files in `apps/qa/prompts/` (`system_grounded_v1.txt`,
`user_grounded_v1.txt`, direct-mode, rewrite, language and verification-feedback
templates). To change them:

1. Add `*_v2.txt`, set `QA_PROMPT_VERSION=v2`, and keep the `[S#]` evidence
   labels and output sections (`ANSWER`, `SOURCES`, `QUOTES`, `NOT_FOUND`).
2. Update `apps/qa/prompts.py` only if the template variables change.
3. Update parser/verification tests and re-run `tests/unit/test_qa_prompts.py`
   and `test_qa_verification.py`.
4. Run the grounded evaluation (`scripts/eval.py --llm auto` with a real model).

The deterministic quote-in-source/citation check is the production gate. Do not
replace it with prompt instructions alone.

## Change exam matching

`apps/qa/exams.py` handles numbering, option labels (Latin/Persian/Arabic), answer
keys (`پاسخ:`, `Answer:`, labels, true/false words) and fuzzy scoring. Add new
patterns next to the existing regexes and a fixture covering the exact source
layout. Keep the threshold conservative and verify false-match rejection with
the gold-set `expect_match=false` probes.

## Change the UI language strings

`apps/ui/i18n.py` is a reviewed fa/en dictionary (D-009). Add the key to both
languages, use it from the template/JS context, and update
`tests/unit/test_ui_views.py`. Right-to-left direction and `dir="auto"` on user
content are not optional.

## Change settings safely

Runtime settings are an allow-listed JSON overlay (`config/runtime_preferences.py`,
`RUNTIME_SETTINGS_FILE`) validated before write. Add a key to the allow-list and
its validator; never edit `data/runtime_settings.json` by hand. Environment
settings belong in `config/settings/base.py` with a default and in `.env.example`
with a comment.

After any change:

```bash
.venv/bin/python -m pytest -q
.venv/bin/ruff check .
.venv/bin/python manage.py check
.venv/bin/python manage.py makemigrations --check --dry-run
.venv/bin/python scripts/eval.py --check
```
