# Retrieval and reranking

Milestone 7 makes an ingested document searchable. Retrieval is **hybrid**:
dense vectors from a local multilingual model are fused with SQLite FTS5/BM25
results, reranked by a local cross-encoder, and expanded with parent/neighbour
context before the QA layer sees them. Every step has an explicit, tested
degraded mode; none of them silently substitutes random or network-backed data.

## Components

| Module | Responsibility |
|---|---|
| `apps/retrieval/embeddings.py` | `EmbeddingBackend` interface, lazy local BAAI/bge-m3 backend, deterministic `hash` backend for tests/dev |
| `apps/retrieval/faiss_store.py` | Persistent FAISS `IndexIDMap(IndexFlatIP)` with id-based removal, integrity sidecar, atomic writes |
| `apps/retrieval/fts.py` | SQLite FTS5 table over normalized words, conservative stems and character 3–5-grams; BM25 |
| `apps/retrieval/indexing.py` | Writes/removes both indexes; marks a document `READY` only after indexing succeeds |
| `apps/retrieval/search.py` | Query variants, scope filters, RRF fusion, reranking, confidence/refusal, context expansion |
| `apps/retrieval/rerank.py` | `Reranker` interface, lazy local bge-reranker-v2-m3, explicit heuristic fallback for tests |
| `apps/retrieval/signals.py` | Removes index rows before a `Document` cascade-deletes |
| `apps/retrieval/migrations/0001_initial.py` | Creates the FTS5 virtual table |

## Index layout

```
data/indexes/faiss/chunks.faiss          # FAISS binary index
data/indexes/faiss/chunks.faiss.meta.json # dimension/model/count/size sidecar
data/indexes/faiss/chunks.faiss.lock      # fcntl write lock
data/db.sqlite3                          # chunks + retrieval_fts virtual table
```

### FAISS

* One normalized inner-product (`IndexFlatIP`) index inside `IndexIDMap`.
* The FAISS id **is** `DocumentChunk.id`. There is no positional mapping, so
  deleting a chunk is `remove_ids(IDSelectorBatch(...))` and never shifts other
  vectors.
* Vectors are L2-normalized by the backend; inner product therefore equals
  cosine similarity.
* Writes take an `fcntl` lock, write index + sidecar to temp files, `fsync`
  both, then `os.replace` and `fsync` the directory. A crash leaves the previous
  consistent pair.
* The sidecar records format version, model name, dimension, vector count and
  file size. Any mismatch raises `FaissIndexIntegrityError` instead of searching
  the wrong embedding space. A model/dimension change raises
  `FaissModelMismatchError` with a “rebuild the dense index” message.
* Searches can be constrained with `allowed_ids` (`IDSelectorBatch`), which is
  how document-scope filters are enforced inside FAISS itself.

### SQLite FTS5

```sql
CREATE VIRTUAL TABLE retrieval_fts USING fts5(
    document_id UNINDEXED,
    words,
    stems,
    ngrams,
    tokenize = 'unicode61 remove_diacritics 2'
)
```

* `rowid` is exactly `DocumentChunk.id`, so deletion is a rowid delete.
* `words`: normalized tokens, stopwords removed when a non-stopword remains.
* `stems`: conservative stems from `apps/nlp/tokenize.py`.
* `ngrams`: character 3–5-grams over the normalized text, used only as a bounded
  fallback when the word/stem query returns fewer than three hits. Their score is
  multiplied by `0.35` so an n-gram collision cannot outrank an exact word.
* BM25 weights are `(document_id=0, words=4, stems=2, ngrams=1)`.
* Only retrieval-eligible **child** chunks are inserted. Parent chunks are
  context containers and are never returned as evidence.
* `ensure_table()` recreates the virtual table if an installation skipped
  migrations; a non-SQLite database degrades to no lexical results.

## Embedding backends

`resolve_embedding_backend()` reads `RETRIEVAL_EMBEDDING_BACKEND`:

| Value | Behaviour |
|---|---|
| `auto` (default) | Local backend only if `EMBEDDING_MODEL_PATH` is a directory **and** `sentence-transformers` is importable; otherwise `None` and lexical-only retrieval |
| `local` | Require the local model; raise `EmbeddingUnavailableError` otherwise |
| `hash` | Deterministic feature-hashing backend for tests and UI development |
| `disabled` | No dense retrieval |

`auto` deliberately **never** falls back to the hash backend. A hash index would
look healthy while producing meaningless semantic similarity. Production uses a
locally installed `BAAI/bge-m3` directory loaded with
`SentenceTransformer(..., local_files_only=True, trust_remote_code=False)`.

`LocalEmbeddingBackend` is lazy: importing the app, ingesting documents and
serving lexical results do not require the ML runtime. Dense inference is
batched (`RETRIEVAL_EMBEDDING_BATCH_SIZE`) and returns L2-normalized
`float32` rows.

## Indexing lifecycle

`index_document()` is called by the M6 worker after chunking:

1. select non-parent child chunks, ordered by ordinal;
2. set document status to `embedding` (dense available) or `indexing`
   (lexical-only);
3. remove any previous FTS rows/FAISS vectors for this document (idempotent
   re-index);
4. write FTS rows for every child chunk;
5. load the embedding backend and embed in batches, writing FAISS vectors;
6. store `fts_rowid` / `embedding_id` on each chunk;
7. write `metadata.retrieval` (mode, engine, model, dimension, counts, warnings)
   and set the document `READY`, progress 100, `indexed_at`;
8. emit `embed`/`index` progress to the job so the bar reaches 100 only after
   both indexes are complete.

A model that exists but fails inference raises `IndexingError`: the job fails and
the document does **not** become `READY`. A missing model is a supported
degraded mode: the lexical index is written, the mode is `lexical_only`, and a
warning is recorded on the document and job payload.

## Query pipeline

`search_documents(query, filters=..., top_k=...)`:

1. **Normalize and expand.** `generate_query_variants()` produces the loose
   search form plus ZWNJ/space, yeh/kaf, hamza, digit and diacritic variants
   (capped by `RETRIEVAL_MAX_QUERY_VARIANTS`).
2. **Scope.** `RetrievalFilters(document_ids=...)`:
   * `None` → all READY documents;
   * a tuple → exactly those documents;
   * `()` → an explicit empty result (`empty_document_scope`), never “all”.
   `languages` and `chunk_types` filters are also supported. Allowed chunk ids
   are resolved from the ORM before searching.
3. **Lexical candidates.** Each variant runs against FTS5; per-variant weighted
   ranks are aggregated. A variant that matches nothing cannot create evidence.
4. **Dense candidates.** The primary normalized variant is embedded and searched
   in FAISS with `allowed_ids`; scores below `RETRIEVAL_MIN_SCORE` are dropped.
5. **Fusion.** Weighted Reciprocal Rank Fusion:
   `score = Σ weight_i / (RRF_K + rank_i)`, with dense/lexical weights from
   settings (`RETRIEVAL_RRF_K`, `RETRIEVAL_DENSE_WEIGHT`,
   `RETRIEVAL_LEXICAL_WEIGHT`).
6. **Rerank.** Up to `RETRIEVAL_RERANK_CANDIDATES` chunks are scored by the local
   cross-encoder. If the model is absent or fails, RRF order is kept and a
   warning is recorded; no heuristic is silently substituted.
7. **Confidence and refusal.** See below.
8. **Context expansion.** Each hit is expanded to its parent chunk when it fits
   the per-hit share of `RETRIEVAL_CONTEXT_MAX_TOKENS`; otherwise previous/next
   sibling chunks are added until the share is full. The citation quote always
   stays exactly the retrieved child chunk text; expanded text is context only.
9. **Return** `SearchResponse` with ranked `SearchHit`s, verbatim `Citation`
   data (document, page range, section path, offsets, quote), per-hit scores,
   mode, warnings and stats.

## Evidence sufficiency

The system must refuse rather than guess. `confidence` combines:

* query-term coverage of the top chunk (50%);
* normalized top reranker score, or RRF score when no reranker exists (30%);
* dense/lexical top-3 agreement (10%);
* exact phrase presence in the top normalized chunk (10%).

If top coverage is zero, confidence is forced to zero: a dense similarity with
no matching query term is not evidence. Retrieval is sufficient only when all
hold:

```
len(hits) >= RETRIEVAL_MIN_HITS
confidence >= RETRIEVAL_CONFIDENCE_THRESHOLD   # default 0.35
top_coverage >= RETRIEVAL_MIN_COVERAGE         # default 0.30
```

Otherwise `evidence_sufficient=False` and `refusal_reason` is one of
`query_terms_not_found`, `low_confidence`, `no_results`, `no_indexed_chunks`,
`empty_document_scope` or `empty_query`. QA (M9) converts these reasons into the
user-visible “not found in the selected documents” answer.

Thresholds are defaults chosen conservatively for the first end-to-end run;
Milestone 12 tunes them on the gold set and records the results here.

## Query-variant parity

Because indexing and querying share the same normalization and variants, all of
these retrieve the same evidence:

* `كتاب` / `کتاب` (Arabic vs Persian kaf);
* `ي` / `ی` / `ى` (yeh forms);
* `کِتَاب` / `کتاب` (with/without harakat);
* `1234` / `۱۲۳۴` / `١٢٣٤` (Western/Persian/Arabic-Indic digits);
* `می‌خواهم` / `می خواهم` / `میخواهم` (ZWNJ/space/joined);
* Arabic presentation forms (folded to base letters in the search form).

Exact quoted matches are scored higher through coverage/phrase signals while the
display form keeps the original orthography for citations.

## Deletion and replacement

* `pre_delete` on `Document` removes FTS rows and FAISS vectors before chunks
  cascade-delete (`apps/retrieval/signals.py`).
* `register_upload()` replacement removes the old document's index rows and
  clears `metadata.retrieval` before deleting old chunks.
* `persist_chunks()` (re-chunking) removes indexes for the chunks it replaces.
* All removal paths are id-based and idempotent, so a missing row/vector is not
  an error.
* Tests assert zero rows/vectors remain after delete, replace and re-chunk.

## Degraded modes

| Situation | Behaviour |
|---|---|
| `sentence-transformers` or model missing | lexical-only retrieval, explicit warning, document still `READY` with `mode=lexical_only` |
| FAISS file missing but model available | `dense_index_missing` warning, lexical results returned |
| FAISS/model mismatch or corrupt sidecar | indexing error; search reports `dense_search_unavailable` and continues lexically |
| Reranker missing/failing | RRF order retained, `rerank_unavailable`/`rerank_failed` warning |
| FTS5 unavailable (non-SQLite) | no lexical results; dense still works if configured |
| Query is only stopwords/empty | empty response with `empty_query` |

## Tests

`tests/unit/test_retrieval_embeddings.py`,
`test_retrieval_faiss_fts.py`, `test_retrieval_rerank.py` and
`test_retrieval_search.py` cover:

* deterministic embedding contract and “auto never hashes”;
* FAISS upsert/search/scope/remove/reload, mismatch and corruption detection,
  atomic temp-file cleanup;
* FTS5 rowid identity, n-gram typo recovery, scope and deletion;
* hybrid indexing to progress 100/`READY`, parity across all query variants;
* scope semantics (`None`/tuple/empty), not-found confidence zero;
* parent context expansion with exact citation quotes;
* idempotent re-index, delete/replace/re-chunk index cleanup;
* unready and parent chunks never returned;
* failing embedding backend marks the job failed, not `READY`.

Run them with:

```bash
.venv/bin/python -m pytest tests/unit/test_retrieval_*.py tests/unit/test_ingestion_jobs.py -q
```

## How to change

* **Embedding model** — set `EMBEDDING_MODEL_PATH` to a local sentence-transformers
  directory, keep `RETRIEVAL_DEVICE` `cpu`/`cuda`/`mps`, then delete
  `data/indexes/faiss/` and re-index every document. A model change is detected
  and refused rather than mixed.
* **Reranker** — set `RERANKER_MODEL_PATH`; set
  `RETRIEVAL_RERANKER_BACKEND=disabled` to compare raw fusion.
* **Fusion weights / RRF k** — change `RETRIEVAL_DENSE_WEIGHT`,
  `RETRIEVAL_LEXICAL_WEIGHT`, `RETRIEVAL_RRF_K`; the M12 evaluation harness
  reports MRR and recall so changes are measurable.
* **Refusal strictness** — lower `RETRIEVAL_CONFIDENCE_THRESHOLD` /
  `RETRIEVAL_MIN_COVERAGE` to return more marginal evidence, raise them to refuse
  more. Do not disable the zero-coverage guard.
* **Different vector store** — implement the small `FaissChunkStore` surface
  (`upsert`, `remove`, `search`, `exists`, `count`) and inject it into indexing
  and search; chunk ids remain the contract.
* **New lexical column** — extend the FTS5 schema in a new migration, update
  `_chunk_tokens()` and `_query_terms()`, and rebuild FTS rows for existing
  documents.
