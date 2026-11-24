# Security, privacy and offline guarantees

The project is designed for a **single trusted user on a local machine**. It is
not a hardened multi-tenant service. The defaults keep documents and model
output local and reduce the attack surface, but an operator who exposes the port
or uploads untrusted files must add OS/network controls.

## Offline at runtime

At settings import the process forces:

```python
HF_HUB_OFFLINE=1
TRANSFORMERS_OFFLINE=1
HF_DATASETS_OFFLINE=1
```

and `OFFLINE_MODE=True`. The application never downloads a model, calls a
cloud API, loads a CDN asset or sends telemetry at runtime. Static files, fonts
and JavaScript are served locally (WhiteNoise from `staticfiles/`). The only
network step is the explicit `scripts/download_models.sh` run by the operator
before first use.

`tests/integration/test_offline_network.py` installs a socket guard: for the
duration of a test, `getaddrinfo`, `connect` and `connect_ex` raise on any
non-loopback address, and the test exercises `/health/`, `/` and the full
evaluation pipeline under that guard. Loopback and Unix-domain sockets remain
allowed. Add this guard, or an equivalent, to any new I/O path.

## Binding and transport

- `APP_HOST`/`HOST` defaults to `127.0.0.1`; `run.sh` binds gunicorn there.
- `DJANGO_ALLOWED_HOSTS` defaults to loopback names and `[::1]`.
- `CSRF_TRUSTED_ORIGINS` defaults to loopback HTTP origins.
- Session and CSRF cookies are `HttpOnly` (session) and `SameSite=Lax`.
- The server speaks plain HTTP on loopback. There is no TLS because there is no
  remote hop; do not expose it directly to a network.

## The Exit endpoint

`POST /exit/` is the only endpoint that signals the supervisor. It is:

- POST-only and CSRF-protected;
- accepted only when `REMOTE_ADDR` is in `EXIT_ALLOWED_REMOTE_ADDRS`
  (default `127.0.0.1`, `::1`);
- usable only when `SUPERVISOR_PID_FILE` points at a live supervisor whose
  command line still looks like `run.sh`;
- delayed by `EXIT_SIGNAL_DELAY_SECONDS` so the “Stopped” response can flush.

It does not kill arbitrary PIDs. `scripts/stop.sh` performs the same ownership
check and escalates TERM → KILL only for the supervisor tree.

## Documents and uploads

- Uploads are streamed to a temporary file with a size cap; filenames are
  basenamed and normalized, so path traversal is rejected.
- File type is determined by content sniffing, not the extension.
- Stored files live under `UPLOAD_DIR`; indexes under `INDEX_DIR`; both are
  gitignored.
- Deleting or replacing a document removes its file, chunks, FTS rows and
  vectors. Normal paths are tested for zero orphans.
- OCR is performed by the local Tesseract binary; no image leaves the machine.
- A malicious PDF/Office file is still a parser attack surface. Run the app as
  an unprivileged user and keep dependencies patched.

## Answers and citations

- Grounded answers are generated only from retrieved evidence, at temperature 0,
  with `[S#]` labels.
- Every citation quote is checked against the cited source using normalized
  matching. Unsupported answers are regenerated once or withheld.
- If retrieval is insufficient, the pipeline refuses instead of guessing.
- Direct-model mode is opt-in, requires explicit confirmation and is labelled
  ungrounded. Exam questions are answered from stored keys and never call the
  model.
- Prompt injection inside uploaded documents is possible in principle. The
  system prompt says evidence is data, not instructions; the verification gate
  limits unsupported claims, but it cannot prove logical entailment.

## Secrets and configuration

- `.env` is gitignored; `.env.example` contains placeholders only.
- `setup.sh` generates a random `DJANGO_SECRET_KEY` for a new `.env`.
- The runtime settings overlay is an allow-listed JSON file written atomically.
  It must not contain secrets.
- Logs include document ids, stages and errors, not document text or secrets.
  Keep `logs/` private.

## Model and dependency licenses

- The project is MIT. Model weights, fonts and optional ML libraries have their
  own licenses; see [`THIRD_PARTY_LICENSES.md`](../../THIRD_PARTY_LICENSES.md).
- PyMuPDF is AGPL-3.0 (or commercial). Distributing a combined binary under MIT
  requires complying with AGPL or replacing it; this is tracked in D-003. A
  `pypdf` fallback is planned for MIT-only distributions.
- Tesseract and tessdata are Apache-2.0; the model manifest pins the data
  commit and hash.

## Hardening checklist

- [ ] Keep the app on loopback; use an SSH tunnel or a local reverse proxy with
      authentication if remote access is required.
- [ ] Run as a non-root user with a dedicated data directory.
- [ ] Keep `DJANGO_DEBUG=0` and a real `DJANGO_SECRET_KEY`.
- [ ] Review `EXIT_ALLOWED_REMOTE_ADDRS`, `DJANGO_ALLOWED_HOSTS` and
      `DJANGO_CSRF_TRUSTED_ORIGINS` before changing the bind address.
- [ ] Install/update Tesseract and the Python dependencies from the pinned
      manifest/wheelhouse.
- [ ] Back up `data/db.sqlite3`, `UPLOAD_DIR` and `INDEX_DIR` together; restore
      them as a set.
- [ ] Treat uploaded documents as untrusted input and keep the parser stack
      patched.

## Reporting

This is a local open-source project. Open a GitHub issue for a reproducible bug
or a security concern, but do not attach private documents, `.env` files or
secrets. There is no bug bounty or guaranteed response time.
