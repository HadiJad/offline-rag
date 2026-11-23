# Background jobs and progress

Ingestion runs outside the request cycle. Jobs are stored in SQLite through the
Django ORM, so no Redis/broker is required, jobs survive a crash, and the UI can
inspect them.

## Why a custom ORM queue

The project must be fully offline and easy to install. `django-q2` and Huey both
add dependencies and configuration for a workload that is inherently serial on a
single-user machine. A small job table with transactional claiming, heartbeats
and retries is easier to audit, test and ship in the offline bundle. See
`DECISIONS.md` D-013.

## Data model

`IngestionJob` (`apps/ingestion/models.py`):

| Field | Meaning |
|---|---|
| `document` | FK to `Document` (cascade) |
| `kind` | `ingest` or `reindex` |
| `status` | `queued`, `running`, `succeeded`, `failed`, `canceled` |
| `priority` | Higher runs first; ties by creation time |
| `progress`, `stage`, `eta_seconds` | Live progress for polling/SSE |
| `attempts`, `max_attempts` | Automatic retry budget |
| `worker_id`, `heartbeat_at` | Crash detection |
| `last_error` | User-visible failure message |
| `next_retry_at` | Backoff gate |
| `payload`, `metadata` | Request options / pending stages / stats |
| timestamps | `created_at`, `started_at`, `finished_at`, `updated_at` |

One active job per document is enforced by `enqueue_ingestion`: asking again
returns the existing queued/running job instead of creating duplicates.

## Lifecycle

```mermaid
stateDiagram-v2
    [*] --> queued: enqueue
    queued --> running: claim (transaction)
    running --> succeeded: extraction + chunking + indexing
    running --> queued: failure, attempts < max
    running --> failed: failure, attempts >= max
    queued --> canceled: user cancels queued job
    failed --> queued: user retry (attempts reset)
    running --> queued: stale heartbeat recovery
    running --> failed: stale + attempts exhausted
```

### Enqueue

`enqueue_ingestion(document)` sets the document to `queued`, progress 5% (upload
weight) and creates a job whose pending stages are `["embed", "index"]` until
indexing succeeds. Multiple uploads are processed by priority, then oldest first.

### Claim

`claim_next_job()` opens a transaction, selects the highest-priority runnable job
(`next_retry_at` null or due), marks it `running`, increments `attempts`, records
the worker and heartbeat. SQLite serializes writes; a single worker is
recommended, but claiming is safe against a second worker.

### Execute

`execute_job()`:

1. reports upload complete (5%);
2. runs extraction (native → OCR fallback → report);
3. marks the OCR stage complete even when no page needed OCR (its weight is not
   lost);
4. marks normalization complete;
5. chunks and persists `DocumentChunk` rows in one transaction (65%);
6. builds the FTS5 lexical index and, when the local embedding model is
   available, the FAISS dense index; progress moves through embedding (90%) to
   indexing (100%);
7. marks the job `succeeded` with stage `index`, records chunking statistics,
   indexing counts/mode/warnings, clears `pending_stages`, and sets the document
   `ready`.

Progress reaches **100%** only after both indexes are complete. If the local
embedding model is absent the run is explicitly `lexical_only`, still completes
at 100% with a warning; if the model exists but inference fails, the job fails
and the document does **not** become `ready`.

### Failure and retry

Any exception is recorded on the job and document:

- `attempts < max_attempts`: status returns to `queued`, stage `retry`, with
  exponential backoff (`JOB_RETRY_BACKOFF_SECONDS`, capped by
  `JOB_RETRY_BACKOFF_MAX_SECONDS`);
- otherwise: `failed`, document `failed`, `last_error` retained for the UI.

`retry_job(job)` resets attempts/progress for a user-triggered retry and increments
`metadata.user_retries`. `retry_document(document)` retries the latest failed job
or enqueues a fresh one.

### Crash recovery

The worker calls `recover_stale_jobs()` at startup. A `running` job whose
heartbeat is older than `JOB_STALE_SECONDS` (default 30 min) is either re-queued
(attempts remain) or failed. Heartbeats are written on every stage update. A
single-worker deployment is safe; with multiple workers, use a stale threshold
larger than the slowest OCR job or add a background heartbeat in a future
milestone.

## Worker

```bash
python manage.py run_worker            # run until SIGINT/SIGTERM
python manage.py run_worker --once     # one job (tests/scripting)
python manage.py run_worker --max-jobs 5 --poll-interval 2
```

SIGINT/SIGTERM request a graceful stop after the current job. The worker logs
claims, stage progress, retries and recoveries. `scripts/run.sh` supervises it;
`scripts/stop.sh` signals the supervisor, which stops the worker.

## Progress weights

| Stage | Weight | Cumulative |
|---|---|---|
| Upload/validation | 5 | 5 |
| Extraction | 20 | 25 |
| OCR | 30 | 55 |
| Cleaning/normalization | 5 | 60 |
| Chunking | 5 | 65 |
| Embedding | 25 | 90 |
| Indexing | 10 | 100 |

`progress_for(stage, fraction)` exposes the same calculation outside the worker.
Progress is monotonic: a late lower-stage update can never move the bar backwards.
ETA is computed from elapsed time and remaining progress, written only after 10%
and capped at 24 hours; it is `0` at completion.

`job_payload(job)` returns a stable JSON object for polling/SSE in M10, including
bilingual stage labels (`stage_label.en` / `stage_label.fa`), retry capability,
timestamps and a document summary.

## UI contract (backend half)

M6 provides the data the UI needs; M10 adds the views:

- poll `job_payload` every ~1 s or stream progress events;
- show stage label in the active UI language;
- show `error` + a retry button when `can_retry`;
- never show readiness before `document.status == ready`;
- show OCR page count/low-confidence blocks from the extraction report.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `JOB_MAX_ATTEMPTS` | `3` | Attempts before permanent failure |
| `JOB_RETRY_BACKOFF_SECONDS` | `30` | Base backoff |
| `JOB_RETRY_BACKOFF_MAX_SECONDS` | `600` | Backoff cap |
| `JOB_STALE_SECONDS` | `1800` | Heartbeat age for recovery |
| `JOB_POLL_INTERVAL` | `1.0` | Worker idle poll interval |

## Tests

`tests/unit/test_ingestion_jobs.py` covers weight sums/monotonicity, enqueue
idempotence, transactional claim, successful extraction+chunking+indexing to
100% and `ready`, indexing failure leaving the document not-ready, automatic
retry then permanent failure, user retry reset, stale recovery and exhaustion,
worker loop, the management command, ETA calculation and payload labels.
`tests/unit/test_ingestion_chunking.py` and `test_retrieval_*.py` cover persisted
chunks and index cleanup.
