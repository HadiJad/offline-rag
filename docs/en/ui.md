# Web UI, bilingual layout and local lifecycle

The UI is a server-rendered Django application with small, dependency-free
vanilla JavaScript modules. It is intentionally thin: extraction, indexing,
retrieval, verification and answer generation remain in their own packages.

## Pages and routes

| Page | Route | Purpose |
|---|---|---|
| Home | `/` | Offline status snapshot and entry points |
| Documents | `/documents/` | Upload, live progress, library actions, report, chat scope |
| Chat | `/chat/` | Streaming grounded answers, sources, history, stop/regenerate |
| Conversation | `/chat/<id>/` | Reopen a session-scoped conversation |
| Settings | `/settings/` | Safe runtime preferences and reset |
| Stopped | `/stopped/` | Post-Exit confirmation page |
| Health | `/health/` | Offline/readiness JSON; never loads the LLM |

JSON/SSE endpoints live under `/api/`. They are same-origin, local-only and
CSRF-protected for state changes.

## Bilingual behaviour

- `apps/ui/i18n.py` contains a reviewed English/Persian dictionary. The project
  deliberately avoids compiled gettext `.mo` files because the repository has no
  message-compilation build step (D-009).
- The interface language comes from Django's `LocaleMiddleware` cookie. The
  header posts to `/language/`, sets the cookie and redirects to a validated
  same-origin path.
- `apps/ui/context_processors.py` exposes `UI_LANG`, `UI_DIR` and the full string
  table. `templates/base.html` sets `<html lang dir>` and embeds the table for
  JavaScript with `json_script`.
- User questions, model answers, document names and quoted passages use
  `dir="auto"`. Stored text is never reordered or translated.
- Vazirmatn and Noto Naskh Arabic are vendored under `static/fonts/` with their
  OFL licenses. `app.css` declares local `@font-face` rules; there are no CDN
  URLs.

## Theme without a flash

The first inline script in `<head>` reads `localStorage["offline-rag-theme"]`
(`light`, `dark` or absent for system), resolves the system preference and sets
`data-theme` plus `color-scheme` before the stylesheet loads. The header button
cycles system → light → dark and persists the choice. CSS contains explicit
light/dark token sets and a system fallback for JavaScript-disabled pages.

## Documents and scope

- Uploads use `XMLHttpRequest` for a live 0–100% browser-to-server progress bar,
  then poll `/api/jobs/<id>/` once per second for weighted ingestion progress,
  stage labels and ETA.
- The list polls `/api/documents/` while any document is processing and stops
  when everything is terminal. Rows show status, detected language, pages,
  chunks, OCR pages, retrieval mode and report availability.
- Delete, retry and re-index call dedicated POST endpoints. A running job is
  protected by a 409 response instead of racing the worker.
- The extraction report dialog renders the report kept on the document, not a
  second parse.
- Chat scope is shared with the chat page through
  `localStorage["offline-rag-scope"]`: `all`, `selected` with ids, or `none`.
  Selected ids are filtered to currently ready documents. A selected set that
  becomes empty is treated as `none` (explicit ungrounded mode).
- The scope panel always lists every ready document with a checkbox. Checking
  or unchecking one switches the scope to **Only selected documents** with
  exactly those enabled; **All** enables every ready document and **None**
  clears the selection. The same per-document toggle is available on ready
  library cards and table rows, and the panel's **Start chat** action opens
  chat with that selection. Each ready document card also shows an LED toggle
  next to its title and a coloured right-hand edge: green when the document is
  enabled for search/chat and red when it is disabled.

## Chat streaming contract

`POST /api/chat/stream/` accepts JSON:

```json
{
  "question": "…",
  "scope": "all | selected | none",
  "document_ids": [1, 2],
  "conversation_id": 12,
  "generation_id": "client-generated-id",
  "direct_confirmed": false,
  "persist": true
}
```

It returns `text/event-stream` with `open`, `status`, `sources`, `delta`,
`reset`, `result` and `error` events. The final `result` event is authoritative;
`reset` means streamed text failed verification and must be discarded. The
browser parses the stream with `fetch`/`ReadableStream` because `EventSource`
cannot send a POST body or CSRF token.

Only one generation runs per web process (llama.cpp contexts are not
thread-safe). A second request receives HTTP 409 with
`generation_in_progress`. `POST /api/chat/stop/` cancels the matching token; the
pipeline stores no partial answer. `X-Generation-Id` is also returned as a
header.

Direct-model mode is reachable only with an explicitly empty scope. The first
response is `confirmation_required` with a bilingual `confirmation` payload;
the UI shows both Persian and English messages and only resends with
`direct_confirmed=true` after the user agrees. Such answers are labelled
“Answered by the model without documents”. Exam answers are labelled from the
stored answer key.

Sources are rendered after the final result. Clicking one fetches
`/api/documents/<id>/chunks/<chunk>/?quote=…`; the server returns the original
passage and a normalized quote span, and the dialog highlights the exact quote.
Copy reads the rendered answer text. Regenerate asks the same question again in
the same conversation.

## Settings overlay

The settings page exposes only an allow-list of numeric, boolean and choice
values from `config/runtime_preferences.py`: LLM profile/context/threads,
retrieval thresholds and top-k, QA strictness/direct-mode/source count, OCR
switches/languages/DPI/PDF quality, and chunking sizes/overlap/headings.

Saved values are validated (ranges, choices, OCR language pattern, chunk
ordering, answer budget below context) and written atomically to
`RUNTIME_SETTINGS_FILE` with mode `0600`. Middleware applies the overlay before
each request; the ingestion worker applies it before each job. Paths, secrets
and offline guarantees are not editable. Reset deletes the file and restores
the values captured before the first override.

## Exit / supervisor contract

`POST /exit/` is POST-only, CSRF-protected and accepts only configured loopback
addresses. It reads `SUPERVISOR_PID_FILE`, refuses its own PID and stale PIDs,
then sends `SIGTERM` to the supervisor after `EXIT_SIGNAL_DELAY_SECONDS` so the
response can flush. Success redirects to `/stopped/` (or returns `202` JSON).

`scripts/run.sh` writes its own PID to `SUPERVISOR_PID_FILE` and traps
`SIGTERM` to stop the web server, ingestion worker, LLM context and children.
The UI does not signal individual children. `EXIT_ALLOWED_REMOTE_ADDRS`
defaults to `127.0.0.1,::1`. See [run.md](run.md).

## Accessibility and security

Semantic landmarks, a skip link, visible focus rings, labelled form fields,
`aria-live` status regions, native `<dialog>` elements and reduced-motion
support are included. JavaScript builds user-visible strings with
`textContent`; Django autoescaping and `json_script` protect embedded data.
Session-scoped conversation deletion prevents cross-session access.

## Tests

```bash
.venv/bin/python -m pytest tests/unit/test_ui_views.py -q
.venv/bin/python -m pytest -q
.venv/bin/ruff check .
.venv/bin/python manage.py check
```

The UI suite covers RTL/LTR switching, the no-flash script, static offline
assets, document upload/job payloads, reports, source highlighting, SSE result
and refusal events, the bilingual direct-mode payload, generation stop, session
scoping, settings validation/persistence/reset, CSRF/loopback Exit rejection,
and a real subprocess test proving the supervisor stops its child process.
