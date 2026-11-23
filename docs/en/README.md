# Offline Document QA — English documentation

This directory is the English half of the bilingual documentation. It is kept
in sync with `docs/fa/` and with the code.

## Contents

- [Architecture](architecture.md) — components, data flow, Mermaid diagram
- [Documents and uploads](documents.md) — identity, dedup, sniffing, atomic replace
- [Extraction and OCR](extraction.md) — formats, quality scoring, reversal repair, OCR
- [Chunking](chunking.md) — parent/child chunks, overlap, exam-question integrity
- [Background jobs](jobs.md) — durable queue, worker, progress, retries, recovery
- [Retrieval and reranking](retrieval.md) — FTS5, FAISS, RRF, confidence, context
- [Local LLM](llm.md) — GGUF profiles, streaming, cancellation, readiness
- [Grounded QA and exams](qa.md) — prompts, evidence packing, verification, exam handling, direct mode
- [Web UI](ui.md) — bilingual pages, theme, streaming chat, sources, settings, Exit
- [Run and stop](run.md) — supervisor, gunicorn/worker, PID files, Exit contract, logs
- [Installation](installation.md) — online setup and air-gapped bundle
- [Configuration](configuration.md) — every environment variable
- [Persian/Arabic NLP](nlp.md) — normalization rules and rationale
- [Testing and evaluation](testing.md) — test suites and eval harness
- [Troubleshooting](troubleshooting.md) — common local issues

Additional chapters (data model, ingestion pipeline, “how to modify X”,
limitations) are added in the milestone that implements them.

## Status

Milestones 1–12 (skeleton, NLP, documents/upload/dedup, extraction/OCR,
chunking, background jobs, hybrid retrieval, local LLM, grounded QA, the
bilingual web UI, lifecycle/offline-delivery scripts, and the evaluation/tuning
harness) are complete. See [`../PROGRESS.md`](../PROGRESS.md) for the
authoritative ledger.
