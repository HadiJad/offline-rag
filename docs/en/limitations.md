# Known limitations

This page records what the project does **not** guarantee. The milestone ledger
has the same items with implementation context; this chapter is the user-facing
summary.

## Answer quality

- Grounded answers are only as good as retrieval and the local model. The
  deterministic harness measures pipeline behaviour, not bge-m3 or GGUF quality;
  run `scripts/eval.py --embedding auto --reranker auto --llm auto` on a host
  with the weights for model-quality numbers.
- Quote verification proves that a quoted span exists in the cited evidence. It
  does not prove full logical entailment of a paraphrase, so subtle
  misinterpretation remains possible. Strict refusal and the prompt reduce it.
- The optional LLM-as-judge faithfulness pass is not enabled. It would add
  latency, nondeterminism and a second model dependency without a measured gain
  on the current gold set (D-019).
- Direct-model mode is labelled ungrounded and requires confirmation. It can
  hallucinate; it is not a fallback for missing evidence.
- Cross-lingual retrieval depends on the dense model. Without it the app runs
  lexical-only and cross-language questions usually fail.

## Exam questions

- Exam answers trust the stored answer key. An incorrect key in the uploaded
  document produces an incorrect (but accurately cited) answer; only
  unrecognizable keys become `needs_review`.
- Fuzzy matching is conservative (`QA_EXAM_MATCH_THRESHOLD=0.90`). A strongly
  paraphrased question may not match the bank and falls back to grounded QA.
- The bank format support is broad but not universal: numbering, option labels
  and answer-key lines must resemble the patterns in `apps/qa/exams.py`.

## Extraction and OCR

- Persian/Arabic PDFs with broken text layers are repaired or OCRed, but a
  severely damaged scan can still lose content. Check the per-document extraction
  report and `low_confidence_blocks`.
- OCR quality depends on Tesseract and traineddata. `ara.traineddata` is not
  installed by default on every host; the report says so instead of guessing.
  Multi-column layouts may need `OCR_PAGE_PSM` tuning.
- Tables are preserved as text/markdown, not as a spreadsheet model; complex
  merged cells can lose their exact geometry.
- Headers/footers are preserved rather than guessed away; boilerplate removal is
  not implemented as a separate stage.

## Retrieval and storage

- One gunicorn worker is recommended because llama.cpp contexts and the
  generation lock are process-local and the DB queue is sized for one worker.
  Threads provide request concurrency; more worker processes need a redesign.
- Split GGUF shard sets are not supported. The pinned 7B/14B files are
  single-file Q4_K_M conversions.
- A crash between the FTS and FAISS writes can leave a document non-`ready`; the
  job fails and a re-index cleans by id. There is no background repair daemon.
- Document replacement removes the old file after the DB commit; a crash in the
  tiny window can leave an unreferenced file. A future orphan-sweep command is
  planned.
- FAISS and FTS5 live on local disk. There is no replication, backup service or
  multi-user access control.

## UI and operations

- The UI is a local single-user app. There is no login by default, no per-user
  isolation and no audit trail beyond persisted turns.
- UI behaviour is tested with Django request/response and static contract tests.
  There is no browser automation or screenshot suite.
- The Exit button needs the `run.sh` supervisor PID. Running Django manually
  without `run.sh` leaves the Exit endpoint unavailable by design.
- `make run`/`run.sh` binds loopback and uses plain HTTP. Do not expose it
  directly to a network; use an authenticated local reverse proxy or tunnel.
- WhiteNoise serves collected static files. A manual `runserver` under `prod`
  without `collectstatic` will not serve them.

## Licensing and platform

- PyMuPDF is AGPL-3.0 (or commercial). A combined MIT binary distribution needs
  AGPL compliance or a replacement; a `pypdf` fallback is planned (D-003).
- Models, fonts and optional ML libraries have their own licenses; see
  `THIRD_PARTY_LICENSES.md`.
- Windows is supported via WSL only. The scripts target Linux and macOS; bash
  3.2 compatibility is a design goal for the shell layer.
- The gold set is small (4 documents, 22 retrieval/refusal probes plus 9 exam
  items). It is a regression gate, not a public benchmark; extend it before
  trusting changes close to a threshold.
