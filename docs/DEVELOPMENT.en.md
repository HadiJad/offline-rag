# Offline RAG — Developer Guide (English)

This is the standalone English developer guide. It explains how to extend the
project after installation without breaking the offline guarantees.

## 1. Architecture at a glance

| Layer | Location | Responsibility |
|---|---|---|
| Configuration | `config/settings/` | Django settings, offline flags, auth, session, language |
| Documents | `apps/documents/` | Upload dedup, chunks, extraction report |
| Ingestion | `apps/ingestion/` | Extractors, OCR, chunking, durable jobs, worker |
| Retrieval | `apps/retrieval/` | FTS5 + FAISS hybrid search, RRF, reranking |
| QA | `apps/qa/` | Grounded prompts, verification, exams, conversations |
| LLM | `apps/llm/` | Local llama.cpp backend, GGUF profiles, status |
| UI | `apps/ui/`, `templates/`, `static/` | Pages, JSON/SSE APIs, auth, i18n, pickers |
| Lifecycle | `scripts/` | install/start/stop/restart/update/uninstall, offline bundle |

The server is pure Django + gunicorn; there is no Node build step, no CDN and
no external font or icon request. Frontend assets are vendored under `static/`.

## 2. Lifecycle scripts

| Script | Purpose |
|---|---|
| `scripts/install.sh` | Fresh `.venv`, dependencies, `.env`, migrations, admin, systemd |
| `scripts/start.sh` | Start systemd unit or background supervisor (`--foreground` supported) |
| `scripts/stop.sh` | Stop systemd unit or local supervisor safely |
| `scripts/restart.sh` | Restart the service or local supervisor |
| `scripts/update.sh` | `git pull`, reinstall dependencies, migrate, restart |
| `scripts/uninstall.sh` | Stop and delete project, data, models, venv and unit files |

### Installation

```bash
# VPS or LAN, port 8000, auto-start systemd service
sudo scripts/install.sh --lan

# Different port and loopback only
sudo scripts/install.sh --host 127.0.0.1 --port 8080

# Air-gapped server: copy wheels/ and the project, then
scripts/install.sh --offline --lan --port 8000

# No systemd (container, WSL): run as a background supervisor
scripts/install.sh --no-service --lan
scripts/start.sh --background
```

`install.sh` detects the OS and CPU architecture (`uname -m`), removes the old
`.venv` and creates a fresh one, upgrades pip, installs requirements, and falls
back to package-by-package installation if a binary wheel is unavailable on the
current architecture. It prints English-only status lines.

The installer creates the administrator `admin` with password
`admin+123456` (override with `--admin-user`/`--admin-password`). Change the
password after the first login.

### Port changes

The port lives in `.env` as `APP_PORT` and the bind address as `APP_HOST`.
Changing it:

```bash
# Persist in .env and rewrite the systemd unit
sudo scripts/install.sh --port 8080 --lan

# One-off foreground/background run without touching .env
scripts/start.sh --foreground --port 8081
```

For LAN access bind `0.0.0.0`; for VPS open the chosen port in the firewall.
`DJANGO_ALLOWED_HOSTS` is updated to `*` for `0.0.0.0` and to an explicit host
list for a single address.

### systemd

The unit is `/etc/systemd/system/offline-rag.service` (root) or
`~/.config/systemd/user/offline-rag.service` (non-root). It runs
`scripts/run.sh --host ... --port ... --settings ...` as a single supervisor
that owns gunicorn and the ingestion worker. `uninstall.sh` stops, disables and
deletes both system and user units.

## 3. Login, sessions and idle timeout

- Settings: `LOGIN_REQUIRED=1`, `IDLE_SESSION_TIMEOUT_SECONDS=900` (15 min),
  `SESSION_COOKIE_AGE`, `LOGIN_EXEMPT_PREFIXES`.
- Views: `apps/ui/auth.py` (`login_view`, `logout_view`) and routes
  `/login/`, `/logout/`.
- Middleware: `apps/ui/middleware.py::SessionAccessMiddleware`.
  - Every non-exempt route requires an authenticated Django user.
  - API callers get JSON `401` instead of an HTML redirect.
  - After 15 minutes without activity the session is logged out; the next
    request redirects to `/login/?next=...&expired=1`.
  - The header shows the signed-in user and a sign-out icon (POST + CSRF).
- Client-side: `static/js/session.js` mirrors the timeout and shows a toast
  one minute before expiry.
- To add a public route, append its URL prefix to `LOGIN_EXEMPT_PREFIXES` in
  `.env` or `config/settings/base.py`.

## 4. Language, locale and calendar

- Dictionary: `apps/ui/i18n.py` (`_EN` and `_FA`). Keep both dictionaries in
  sync; `tests/unit/test_ui_auth.py` verifies this.
- Explicit language choice: header flag menu (Iran flag for فارسی, UK flag for
  English) POSTs to `/language/` and sets Django's language cookie.
- Default language from country: `CountryLanguageMiddleware` reads
  `CF-IPCountry`, `X-Country-Code`, `X-GeoIP-Country` headers or a local
  `GeoLite2-Country.mmdb` at `GEOIP_PATH`. `IR` maps to `fa`; known non-Iran
  countries map to `en`. LAN/loopback uses `LANGUAGE_DEFAULT_FOR_LOCAL_IP`
  (default `fa`); unknown public addresses use
  `LANGUAGE_DEFAULT_FOR_UNKNOWN_IP` (default `en`). No external network call is
  ever made. An explicit cookie always wins.
- Numbers and calendar: `static/js/datetime.js` converts Gregorian dates to
  Jalali in the browser with no dependency. In Persian mode all UI numbers,
  clock digits, picker days and table numbers are rendered with Persian digits
  and the Jalali calendar; in English mode they are Latin digits and Gregorian.
- Clock: `static/js/clock.js` renders weekday, date and `HH:MM:SS` in the
  header of every page using the browser's local time zone.
- To translate new UI text add keys to both `_EN` and `_FA` in
  `apps/ui/i18n.py`, then use `{% t 'your.key' %}` in templates or
  `api.t("your.key")` in JavaScript.

## 5. Theme, icons and styling

- `static/js/theme.js` toggles `light`/`dark`, stores
  `localStorage["offline-rag-theme"]`, updates `data-theme` and
  `color-scheme`. The inline script in `templates/base.html` applies the stored
  theme before CSS loads to avoid a flash.
- All colours are CSS variables in `static/css/app.css` (`--bg`, `--surface`,
  `--text`, `--accent`, ...) with complete light and dark token sets. New
  components must use these variables only.
- Icons are inline SVG or local files under `static/img/` (including
  `flags/ir.svg` and `flags/gb.svg`). Do not reference external icon fonts or
  CDNs; the app must look correct with networking disabled.

## 6. Date picker, time picker and date-time picker

`static/js/pickers.js` exposes `window.OfflineRAG.pickers`:

```html
<!-- date only -->
<input type="text" data-picker data-picker-mode="date">
<!-- time only -->
<input type="text" data-picker data-picker-mode="time">
<!-- date and time in one picker -->
<input type="text" data-picker data-picker-mode="datetime">
```

- The popup calendar/time widget is styled after HandyControl's
  DateTimePicker (header navigation, month grid, time spin columns, Today/Now,
  Clear, Done) and is fully offline and theme-aware.
- The canonical value is stored in `data-value` (`YYYY-MM-DD`,
  `HH:MM:SS` or `YYYY-MM-DDTHH:MM:SS`), while the visible text is localized
  (Jalali + Persian digits in `fa`, Gregorian + Latin digits in `en`).
- Call `OfflineRAG.pickers.attachAll(container)` after inserting new markup
  dynamically. `setValue(input, canonical, silent)` and `clear(input)` are
  public helpers. Picker changes dispatch standard `input` and `change`
  events.

## 7. Documents table and Excel-like filters

`apps/ui/templates/ui/documents.html` + `static/js/documents.js`:

- Card view and table view toggle (persisted in `localStorage`).
- Filter bar and per-column filter row under the table headers:
  filename text, status and language selects, created-date picker, and a
  **Clear filters** button. Filters apply to both views and are shared state.
- Clicking a column header sorts ascending/descending.
- The created-date filter opens the date picker on click and filters by the
  Gregorian ISO date of the document.

## 8. Adding an API endpoint

1. Add the view in `apps/ui/views.py` (return `JsonResponse` for APIs).
2. Register it in `apps/ui/urls.py` under `app_name = "ui"`.
3. Use `api.api(url, {method, json})` in JavaScript; it handles CSRF and JSON.
4. Protected automatically by `SessionAccessMiddleware`.
5. Add tests in `tests/unit/` and run `python -m pytest -q`.

## 9. Offline/air-gapped delivery

- `scripts/build_offline_bundle.sh` builds the bundle; `scripts/download_models.sh`
  verifies model checksums against `scripts/models.lock`.
- Put Python wheels in `wheels/` and run `scripts/install.sh --offline`.
- No HTTP client is used at runtime except the local browser requests.

## 10. Development workflow

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m ruff check .
.venv/bin/python manage.py check
.venv/bin/python manage.py makemigrations --check --dry-run
.venv/bin/python -m pytest -q
```

The test profile (`config/settings/test.py`) disables login and IP-language
detection; dedicated tests in `tests/unit/test_ui_auth.py` enable them.

## 11. Troubleshooting startup messages

- `llama-cpp-python is not installed` — optional LLM runtime; ingestion and
  retrieval still work. Install `requirements-llm.txt` and place a GGUF model
  under `models/llm/` for generated answers.
- `Optional model missing: bge-m3 / bge-reranker-v2-m3` — dense retrieval and
  reranking fall back to lexical/hash retrieval. Add the model directories or
  run `scripts/download_models.sh`.
- `Could not load library with AVX2 support` from FAISS — a harmless
  informational message: FAISS loads the generic binary next. To silence it,
  install a faiss-cpu wheel built for the CPU, or ignore it.
