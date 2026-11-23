# Architecture

```mermaid
flowchart LR
    U[Browser<br/>fa / ar / en] -->|HTTP 127.0.0.1| W[Django UI + API]
    W --> Q[DB-backed job queue]
    Q --> I[Ingestion worker]
    I --> E[Extraction + OCR]
    E --> N[NLP normalization]
    N --> C[Structure-aware chunking]
    C --> F[(FAISS dense index)]
    C --> T[(SQLite FTS5 lexical index)]
    W --> R[Hybrid retrieval + reranker]
    F --> R
    T --> R
    R --> A[Grounded QA + verification]
    A --> L[Local LLM<br/>llama-cpp-python GGUF]
    A --> W
    M[(SQLite metadata)] --- W
    M --- I
```

## Components

| Package | Responsibility |
|---|---|
| `apps.documents` | Upload, deduplication, versioning, status, extraction reports |
| `apps.ingestion` | Format parsers, OCR, quality scoring, cleaning, chunking, jobs |
| `apps.nlp` | Display/search normalization, offsets, language detection, tokenization, query variants |
| `apps.retrieval` | Embeddings, FAISS, FTS5/BM25, RRF fusion, reranker, scope filters |
| `apps.qa` | Prompt templates, grounded answer pipeline, verification, exam questions, direct-model mode |
| `apps.llm` | `LLMBackend` interface and llama.cpp backend |
| `apps.ui` | Django templates, vendored static assets, chat/documents/settings views |

## Runtime topology

- One Django process bound to `127.0.0.1` (default port 8000).
- One supervised worker process for ingestion (SQLite-backed queue).
- LLM runs in-process through `llama-cpp-python` with a local GGUF; streaming,
  cancellation, profile resolution and context accounting live in `apps.llm`.
- All state is local: `data/` (SQLite, uploads, indexes, OCR cache), `models/`
  (GGUF and Hugging Face model directories), `logs/`.

No outbound network connection is permitted at runtime; a socket-blocking test
will enforce this in Milestone 13.
