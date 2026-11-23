# Run and stop

Everything runs on one machine and binds to loopback. The supervisor
(`scripts/run.sh`) is the only process you start by hand; it owns the web server,
the ingestion worker and the PID files the UI Exit button uses.

## Prerequisites

1. `scripts/setup.sh` has created `.venv` and `.env` (a random
   `DJANGO_SECRET_KEY` is generated).
2. `scripts/download_models.sh` has fetched and verified the model files you
   want, or you accept the explicit "LLM unavailable" warning and work with
   lexical retrieval only.
3. Tesseract 5 is installed. Bundled `models/tessdata` is preferred when present.

## Start

```bash
./scripts/run.sh
# or
make run
```

`run.sh` resolves settings and paths from `.env`, then:

1. checks the virtualenv, Django, gunicorn, the bind port and model readiness
   (missing LLM/optional models are warnings unless `--require-models`);
2. applies migrations and runs `collectstatic` (both skippable);
3. writes `SUPERVISOR_PID_FILE` (default `data/run/supervisor.pid`);
4. starts gunicorn with the `gthread` worker class, one worker and eight
   threads, then starts `manage.py run_worker`;
5. prints the local URL, PID file and log paths, and supervises both children.

Open <http://127.0.0.1:8000/>. Logs are appended to `LOG_DIR/web.log` and
`LOG_DIR/worker.log` (default `logs/`). Static files are served by WhiteNoise
from the collected `staticfiles/` directory, so no second web server and no
network access are involved.

> **One gunicorn worker is intentional.** llama.cpp contexts and the generation
> lock are process-local, and the ingestion queue is designed for one worker.
> Use gunicorn threads (`--threads`) for concurrent requests; `--workers 2`
> is accepted with a warning but is not recommended.

## Options

| Option | Meaning |
|---|---|
| `--host ADDRESS` | Bind address (default `APP_HOST` / `127.0.0.1`) |
| `--port PORT` | Bind port (default `APP_PORT` / `8000`) |
| `--settings MODULE` | Django settings profile (`prod` by default in `.env.example`; `dev` for autoreload work) |
| `--workers N` | gunicorn worker processes (default `1`) |
| `--threads N` | gunicorn threads per worker (default `8`) |
| `--no-worker` | Do not start the ingestion worker |
| `--no-migrate` | Skip migrations |
| `--no-collectstatic` | Skip static collection |
| `--require-models` | Fail instead of warning when the configured LLM is unusable |
| `--dry-run` | Print the resolved commands and paths without starting anything |
| `-h`, `--help` | Show all options |

Environment overrides: `SUPERVISOR_PID_FILE`, `RUN_DIR`, `RUN_LOG_DIR`,
`STOP_TIMEOUT_SECONDS`, `RUN_START_DELAY_SECONDS`, `RUN_WEB_WORKERS`,
`RUN_WEB_THREADS`, `RUN_WEB_TIMEOUT`, `RUN_WEB_GRACEFUL_TIMEOUT`. The advanced
`WEB_COMMAND` / `WORKER_COMMAND` variables replace the child commands and are
used by the script tests.

Binding to a non-loopback address is allowed but warns: documents, the UI and
all answers become reachable from other machines. The Exit endpoint itself only
accepts loopback clients.

## Stop

Any of these stop the whole tree:

```bash
# in the run.sh terminal
Ctrl+C

# from another terminal
./scripts/stop.sh        # or: make stop
```

`stop.sh` reads `SUPERVISOR_PID_FILE`, verifies the PID still looks like
`run.sh`, sends `SIGTERM`, waits up to `--timeout` seconds (default 30), then
escalates to `SIGKILL`. It also checks `web.pid` and `worker.pid` and removes
stale PID files. Running it when nothing is running prints “Not running” and
exits 0.

`run.sh` traps `INT`, `TERM` and `HUP`; it terminates the web server (including
gunicorn workers and grandchildren), the ingestion worker and their children,
then removes `supervisor.pid`, `web.pid` and `worker.pid`. If a child exits
unexpectedly, the supervisor prints the last log lines and stops the other one.

## Exit button contract

The UI Exit button is a POST + CSRF request accepted only from loopback. It
reads `SUPERVISOR_PID_FILE`, waits `EXIT_SIGNAL_DELAY_SECONDS` so the “Stopped”
page can flush, then sends `SIGTERM` to the supervisor. `run.sh` performs the
same cleanup as `stop.sh`. If the PID file is missing, the page explains that
the app must be started with `scripts/run.sh`; the UI never kills arbitrary
PIDs.

## Troubleshooting

- **Port in use** — another process (or another `run.sh`) is listening. Stop it
  or pass `--port 8001`.
- **“another supervisor holds …” / “supervisor already running”** — a live
  supervisor owns the lock/PID file. Use `scripts/stop.sh`; stale files are
  removed automatically on the next start.
- **Answers unavailable** — `/health/` and `manage.py llm_status` explain the
  missing runtime or model. Ingestion and lexical retrieval still work.
- **Uploads never finish** — check `logs/worker.log`; the worker is required for
  extraction, embedding and indexing.
- **Static files 404** — run without `--no-collectstatic` at least once, or
  check that `staticfiles/` is writable.
- **Exit does nothing** — the app was probably started with `runserver`; the
  Exit endpoint needs the supervisor PID written by `run.sh`.
