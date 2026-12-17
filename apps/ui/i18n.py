"""Small dependency-free bilingual UI dictionary (English / Persian).

Django's gettext is a fine fit for a larger application, but this project has
no compiled locale files and no build step (D-009).  A flat, reviewed dictionary
keeps the UI translation source visible, testable and impossible to break with a
missing ``msgfmt`` binary.  Model-generated text is never translated: answers and
sources keep their original language and are rendered with ``dir="auto"``.
"""

from __future__ import annotations

from collections.abc import Mapping

SUPPORTED_UI_LANGUAGES = ("en", "fa")
DEFAULT_UI_LANGUAGE = "en"

_EN: dict[str, str] = {
    "app.name": "Offline Document QA",
    "app.tagline": "Private, cited answers from your own documents",
    "nav.skip": "Skip to content",
    "nav.chat": "Chat",
    "nav.documents": "Documents",
    "nav.settings": "Settings",
    "nav.exit": "Exit",
    "nav.theme": "Theme",
    "theme.auto": "Theme: system",
    "theme.light": "Theme: light",
    "theme.dark": "Theme: dark",
    "theme.aria": "Change colour theme",
    "lang.en": "English",
    "lang.fa": "فارسی",
    "lang.switch": "Interface language",
    "common.cancel": "Cancel",
    "common.close": "Close",
    "common.save": "Save",
    "common.reset": "Reset",
    "common.reset_defaults": "Restore defaults",
    "common.delete": "Delete",
    "common.retry": "Retry",
    "common.reindex": "Re-index",
    "common.report": "Report",
    "common.copy": "Copy",
    "common.copied": "Copied",
    "common.loading": "Loading…",
    "common.error": "Error",
    "common.all": "All",
    "common.none": "None",
    "common.selected": "Selected",
    "common.documents": "documents",
    "common.document": "document",
    "common.page": "page",
    "common.pages": "pages",
    "common.chunks": "chunks",
    "common.ocr_pages": "OCR pages",
    "common.language": "Language",
    "common.size": "Size",
    "common.created": "Created",
    "common.actions": "Actions",
    "common.status": "Status",
    "common.details": "Details",
    "common.not_available": "Not available",
    "common.on": "On",
    "common.off": "Off",
    "common.yes": "Yes",
    "common.no": "No",
    "common.back": "Back",
    "common.refresh": "Refresh",
    "common.unknown": "Unknown",
    "common.ready": "Ready",
    "common.processing": "Processing",
    "common.failed": "Failed",
    "common.na": "n/a",
    "common.seconds": "s",
    "common.minutes": "min",
    "common.eta": "about {seconds}s left",
    "common.confirm_delete_document": (
        "Delete “{name}”? Its file, chunks and index entries will be removed."
    ),
    "common.confirm_delete_conversation": (
        "Delete this conversation and all of its questions and answers?"
    ),
    "footer.offline": "Runs fully offline · 100% local",
    "footer.privacy": "No cloud, no telemetry, no external assets",
    "home.title": "Ask your documents. Get cited answers.",
    "home.lead": (
        "Persian, Arabic and English documents stay on this machine. Every answer "
        "is checked against the selected passages and links back to the original text."
    ),
    "home.lead_alt": (
        "از میان اسناد خود به فارسی، عربی و انگلیسی پرسش کنید و پاسخ مستند دریافت کنید. "
        "همه‌چیز روی همین رایانه اجرا می‌شود؛ بدون ابر و بدون ارسال داده."
    ),
    "home.start_chat": "Start a conversation",
    "home.manage_documents": "Manage documents",
    "home.offline_title": "Offline by design",
    "home.offline_text": (
        "The language model, embeddings, OCR and fonts are all local. The server "
        "binds to loopback only."
    ),
    "home.citations_title": "Evidence or refusal",
    "home.citations_text": (
        "Answers must quote the selected evidence verbatim. Unsupported answers "
        "are withheld instead of guessed."
    ),
    "home.languages_title": "Persian, Arabic, English",
    "home.languages_text": (
        "Harakat, ZWNJ, Arabic/Persian yeh and kaf, and digit variants are "
        "normalized for search without changing the quoted original."
    ),
    "home.status_title": "Local status",
    "home.llm_ready": "Language model ready",
    "home.llm_unavailable": "Language model unavailable",
    "home.docs_ready": "{ready} of {total} documents ready",
    "home.open_settings": "Open settings",
    "docs.title": "Documents",
    "docs.lead": (
        "Upload files, watch extraction and indexing progress, and choose which "
        "documents chat may search."
    ),
    "docs.upload_title": "Add documents",
    "docs.upload_hint": "Drop files here or choose them from this computer.",
    "docs.upload_browse": "Choose files",
    "docs.upload_drop": "Release to upload",
    "docs.uploading": "Uploading…",
    "docs.upload_progress": "Upload {percent}%",
    "docs.upload_done": "Upload complete",
    "docs.upload_failed": "Upload failed",
    "docs.upload_none": "Choose at least one file.",
    "docs.upload_types": "PDF, Office, EPUB, HTML, CSV, text and images",
    "docs.list_title": "Your library",
    "docs.empty": "No documents yet.",
    "docs.empty_hint": "Upload a PDF, Word file, text file or image to begin.",
    "docs.scope_title": "Chat scope",
    "docs.scope_help": (
        "Choose what chat may search. Selecting no documents enables the "
        "explicitly ungrounded direct-model mode."
    ),
    "docs.scope_all": "All ready documents",
    "docs.scope_selected": "Only selected documents",
    "docs.scope_selected_help": "Enable one or more ready documents below for search and chat.",
    "docs.scope_none": "No documents (direct model)",
    "docs.scope_summary_all": "All ready documents ({count})",
    "docs.scope_summary_selected": "{count} selected documents",
    "docs.scope_summary_none": "No documents — model knowledge only",
    "docs.scope_enable_document": "Enable for search & chat",
    "docs.scope_disable_document": "Disable for search & chat",
    "docs.scope_enabled": "Enabled for search & chat",
    "docs.scope_disabled": "Disabled for search & chat",
    "docs.scope_on": "Enabled",
    "docs.scope_off": "Disabled",
    "docs.ready_only_hint": "Only ready documents can answer questions.",
    "docs.report_title": "Extraction report",
    "docs.report_empty": "No extraction report is available yet.",
    "docs.delete_confirm": "Delete “{name}”?",
    "docs.retrieval_mode": "Retrieval",
    "docs.ocr": "OCR",
    "docs.ocr_summary": "{pages} pages · confidence {confidence}",
    "docs.pages_chunks": "{pages} pages · {chunks} chunks",
    "docs.uploaded_at": "Uploaded",
    "docs.indexed_at": "Indexed",
    "docs.no_report": "No report",
    "docs.chat_with_selected": "Start chat",
    "docs.refresh": "Refresh",
    "docs.scope_saved": "Scope saved",
    "docs.polling": "Updating live progress…",
    "docs.file_too_large": "This file is larger than the configured limit.",
    "docs.status.uploaded": "Uploaded",
    "docs.status.queued": "Queued",
    "docs.status.extracting": "Extracting",
    "docs.status.ocr": "Running OCR",
    "docs.status.chunking": "Chunking",
    "docs.status.embedding": "Embedding",
    "docs.status.indexing": "Indexing",
    "docs.status.ready": "Ready",
    "docs.status.failed": "Failed",
    "docs.message.created": "Uploaded",
    "docs.message.replaced": "Replaced the previous version",
    "docs.message.identical": "Identical file; nothing changed",
    "docs.message.duplicate": "This content already exists",
    "docs.message.renamed": "Existing content renamed",
    "chat.title": "Chat",
    "chat.new": "New conversation",
    "chat.conversations": "Conversations",
    "chat.no_conversations": "No conversations yet.",
    "chat.scope_title": "Search scope",
    "chat.scope_help": "Only checked, ready documents are searched.",
    "chat.scope_indicator_all": "Searching all ready documents",
    "chat.scope_indicator_selected": "Searching {count} selected documents",
    "chat.scope_indicator_none": "No documents selected — direct model mode",
    "chat.scope_indicator_loading": "Loading documents…",
    "chat.placeholder": "Ask a question about your documents…",
    "chat.model_label": "Model",
    "chat.local_models_group": "Local models",
    "chat.online_models_group": "Online models",
    "chat.model_none": "No model available",
    "chat.model_connecting": "Checking connection…",
    "chat.model_connected": "Connected",
    "chat.model_disconnected": "Not connected",
    "chat.model_saving": "Switching model…",
    "chat.model_save_failed": "Could not switch model.",
    "chat.send": "Send",
    "chat.stop": "Stop",
    "chat.stopping": "Stopping…",
    "chat.regenerate": "Regenerate",
    "chat.copy": "Copy answer",
    "chat.copy_question": "Copy question",
    "chat.copy_sources": "Copy sources",
    "chat.thinking": "Searching and checking evidence…",
    "chat.generating": "Generating a grounded answer…",
    "chat.empty_title": "Ask your first question",
    "chat.empty_text": (
        "Select documents on the left, then ask in Persian, Arabic or English. "
        "Every factual answer will include verifiable citations or an explicit refusal."
    ),
    "chat.you": "You",
    "chat.assistant": "Assistant",
    "chat.verified": "Verified citations",
    "chat.unverified": "Not verified",
    "chat.grounded": "Grounded in documents",
    "chat.ungrounded": "Answered by the model without documents",
    "chat.exam": "Answered from the stored answer key",
    "chat.direct": "Direct model",
    "chat.confidence": "Confidence",
    "chat.confidence_high": "High",
    "chat.confidence_medium": "Medium",
    "chat.confidence_low": "Low",
    "chat.sources": "Sources",
    "chat.sources_expand": "Show source details",
    "chat.no_sources": "No sources for this answer.",
    "chat.source": "Source",
    "chat.open_source": "Open original passage",
    "chat.source_missing": "The original passage is no longer available.",
    "chat.refused": "Not answered",
    "chat.cancelled": "Generation stopped",
    "chat.error": "Could not answer",
    "chat.confirmation_required": "Confirmation required",
    "chat.direct_confirm_title": "Answer without documents?",
    "chat.direct_confirm_intro": (
        "You selected no documents. The model can answer from its general "
        "knowledge, but the result cannot be grounded in your files."
    ),
    "chat.direct_confirm_ok": "Continue without documents",
    "chat.direct_confirm_cancel": "Let me select documents",
    "chat.direct_ungrounded_notice": (
        "This answer was not found in your documents and was generated by the model."
    ),
    "chat.exam_notice": "This question matched the stored question bank.",
    "chat.stop_requested": "Stopping generation…",
    "chat.network_error": "The local server could not be reached.",
    "chat.generation_in_progress": (
        "Another answer is being generated. Wait for it to finish or stop it first."
    ),
    "chat.no_documents": "No documents are selected.",
    "chat.send_failed": "The question could not be sent.",
    "chat.conversation_deleted": "Conversation deleted.",
    "chat.sources_for_answer": "Sources for this answer",
    "chat.source_page": "Page {page}",
    "chat.source_section": "Section",
    "chat.source_quote": "Verified quote",
    "chat.source_full": "Open full passage",
    "chat.source_verified": "Quote verified",
    "chat.answer_key": "Answer key",
    "chat.match": "Match",
    "chat.scope_changed": "Scope changed",
    "chat.delete_confirm": "Delete this conversation?",
    "chat.retry_failed": "Could not retry the question.",
    "source.title": "Original passage",
    "source.close": "Close",
    "source.page": "Page {page}",
    "source.section": "Section: {section}",
    "source.quote": "Cited quote",
    "source.full_text": "Full passage",
    "source.copy_quote": "Copy cited quote",
    "source.copy_full_text": "Copy full passage",
    "source.verified_quote": "The highlighted span is the exact verified quote.",
    "source.unverified_quote": "The quote could not be located in this passage.",
    "source.document_missing": "The source document has been deleted.",
    "source.loading": "Loading passage…",
    "settings.title": "Settings",
    "settings.lead": (
        "Safe runtime defaults for the local model, retrieval, OCR and chunking. "
        "Changes are stored locally and apply to new requests and jobs."
    ),
    "settings.saved": "Settings saved.",
    "settings.reset_done": "Settings restored to environment defaults.",
    "settings.restart_hint": (
        "A change to the language model profile may make the next request reload "
        "the local model."
    ),
    "settings.current": "Current",
    "settings.default": "Default",
    "settings.overridden": "Changed",
    "settings.unsaved": "Unsaved changes",
    "settings.save": "Save settings",
    "settings.reset_all": "Restore defaults",
    "settings.reset_confirm": "Discard all settings-page changes and restore defaults?",
    "settings.danger_note": (
        "Local model files are picked only from the models directory. Online "
        "provider credentials are stored in the owner-only local settings file "
        "and are never shown again; the app remains offline unless you explicitly "
        "enable an online provider."
    ),
    "settings.groups.llm": "Language model",
    "settings.groups.online": "Online LLM provider",
    "settings.groups.retrieval": "Retrieval and refusal",
    "settings.groups.qa": "Grounded answering",
    "settings.groups.ocr": "OCR and PDF",
    "settings.groups.chunking": "Chunking",
    "settings.llm_status": "Model readiness",
    "settings.llm_ready": "Ready",
    "settings.llm_unavailable": "Unavailable",
    "settings.models_title": "Model selection",
    "settings.models_lead": (
        "Choose one of the local GGUF models or a model from your connected "
        "online provider."
    ),
    "settings.local_models": "Local model",
    "settings.local_model_default": "Default (profile / environment)",
    "settings.local_model_empty": "No local GGUF models found",
    "settings.online_models": "Online model",
    "settings.online_model_placeholder": "Select a model or type its id",
    "settings.models_not_loaded": "Load models to choose…",
    "settings.models_choose": "Choose a model…",
    "settings.models_empty": "No models available",
    "settings.models_loaded": "Models loaded.",
    "settings.models_failed": "Could not load the model list.",
    "settings.fetch_models": "Load models",
    "settings.test_connection": "Test connection",
    "settings.online_connection_title": "Online LLM connection",
    "settings.online_connection_help": (
        "Saves nothing by itself; use Save settings after a successful test. "
        "The API key is stored only in the local owner-only settings file."
    ),
    "settings.online_checking": "Checking online connection…",
    "settings.online_testing": "Testing connection…",
    "settings.online_connected": "Online LLM connected",
    "settings.online_disconnected": "Online LLM not connected",
    "settings.online_disabled": "Online LLM disabled (local model)",
    "settings.online_not_configured": "Online LLM not configured",
    "settings.key_configured": "Configured",
    "settings.key_not_configured": "Not set",
    "settings.key_placeholder": "Enter API key (if required)",
    "settings.key_configured_placeholder": "Key saved — leave empty to keep",
    "pref.llm_profile.label": "Model profile",
    "pref.llm_profile.help": "small fits low-RAM machines; medium/large improve quality.",
    "pref.llm_context.label": "Context size (tokens)",
    "pref.llm_context.help": "Total context window reserved for prompts and answers.",
    "pref.llm_max_tokens.label": "Answer budget (tokens)",
    "pref.llm_max_tokens.help": "Maximum generated tokens per answer.",
    "pref.llm_threads.label": "CPU threads",
    "pref.llm_threads.help": "Threads used by llama.cpp for generation.",
    "pref.local_model.label": "Local model file",
    "pref.local_model.help": "Overrides the profile when a local GGUF model is selected.",
    "pref.online_enabled.label": "Use online LLM",
    "pref.online_enabled.help": (
        "When enabled, answers use the configured OpenAI-compatible provider "
        "instead of the local model."
    ),
    "pref.online_provider.label": "Provider name",
    "pref.online_provider.help": "A label such as OpenAI, OpenRouter, Groq or Ollama.",
    "pref.online_base_url.label": "Base URL",
    "pref.online_base_url.help": (
        "OpenAI-compatible API base URL, for example https://api.openai.com/v1."
    ),
    "pref.online_api_key.label": "API key",
    "pref.online_api_key.help": (
        "Sent only to the configured provider. Leave blank to keep the saved key."
    ),
    "pref.online_model.label": "Online model",
    "pref.online_model.help": (
        "Model id sent to the provider. Load the provider's models to pick one."
    ),
    "pref.online_timeout.label": "Request timeout (seconds)",
    "pref.online_timeout.help": "Maximum wait for the online provider request.",
    "pref.confidence.label": "Minimum confidence",
    "pref.confidence.help": "Below this value the answer is refused as insufficient.",
    "pref.coverage.label": "Minimum query coverage",
    "pref.coverage.help": "Share of the query terms that must occur in the top passage.",
    "pref.top_k.label": "Passages after reranking",
    "pref.top_k.help": "Number of evidence passages kept for answer context.",
    "pref.min_hits.label": "Minimum passages",
    "pref.min_hits.help": "Evidence below this count is refused.",
    "pref.strict.label": "Strict citation verification",
    "pref.strict.help": "Withhold answers whose quotes or citations fail verification.",
    "pref.direct.label": "Allow direct-model mode",
    "pref.direct.help": "Permit ungrounded answers after explicit confirmation.",
    "pref.model_only.label": "Answer from model only (skip documents)",
    "pref.model_only.help": (
        "Do not search or cite documents. Answers come from the local or online "
        "model and are marked as model-generated."
    ),
    "pref.max_sources.label": "Maximum sources",
    "pref.max_sources.help": "Evidence blocks packed into one model prompt.",
    "pref.ocr_enabled.label": "Enable OCR",
    "pref.ocr_enabled.help": "Use Tesseract for scanned pages and images.",
    "pref.ocr_languages.label": "OCR languages",
    "pref.ocr_languages.help": "Tesseract language codes, for example fas+ara+eng.",
    "pref.ocr_dpi.label": "OCR DPI",
    "pref.ocr_dpi.help": "Rasterization resolution for scanned PDF pages.",
    "pref.pdf_ocr.label": "PDF OCR fallback",
    "pref.pdf_ocr.help": "OCR pages whose native text layer is missing or damaged.",
    "pref.pdf_quality.label": "PDF quality threshold",
    "pref.pdf_quality.help": "Native text below this score triggers OCR fallback.",
    "pref.chunk_target.label": "Target chunk size (tokens)",
    "pref.chunk_target.help": "Preferred size for retrieval chunks.",
    "pref.chunk_max.label": "Maximum chunk size (tokens)",
    "pref.chunk_max.help": "Hard cap before a new chunk starts; must be ≥ target.",
    "pref.chunk_overlap.label": "Chunk overlap ratio",
    "pref.chunk_overlap.help": "Fraction of the previous chunk repeated for context.",
    "pref.chunk_headings.label": "Keep heading chunks",
    "pref.chunk_headings.help": "Index section headings as their own chunks.",
    "errors.required": "This value is required.",
    "errors.number": "Enter a valid number.",
    "errors.invalid": "Enter a valid value.",
    "errors.range": "The value is outside the safe range.",
    "errors.choice": "Choose one of the allowed values.",
    "errors.format": "Use language codes separated by plus signs, such as fas+ara+eng.",
    "errors.url": "Enter a valid http:// or https:// URL without credentials.",
    "errors.chunk_order": "Maximum chunk size must be greater than or equal to the target.",
    "errors.context_order": "Answer budget must be smaller than the context size.",
    "errors.generic": "Something went wrong.",
    "errors.generation_busy": (
        "Another answer is being generated. Wait for it to finish or stop it first."
    ),
    "errors.invalid_language": "Unsupported interface language.",
    "errors.not_local": "The Exit action is only available from this computer.",
    "errors.no_pid": "No supervisor PID file was found. Start the app with run.sh.",
    "errors.invalid_pid": "The supervisor PID file is invalid.",
    "errors.pid_self": "Refusing to signal the web process itself.",
    "errors.stale_pid": "The supervisor process is no longer running.",
    "errors.signal_failed": "The supervisor could not be signalled.",
    "errors.upload_none": "Choose at least one file.",
    "exit.confirm": "Stop the local server and all of its background workers?",
    "exit.button": "Stop server",
    "exit.title": "Stop the server",
    "exit.text": "This sends a stop request to the run.sh supervisor.",
    "exit.failed_title": "The server could not be stopped",
    "exit.failed_text": (
        "The Exit endpoint is only available from loopback and only when the "
        "run.sh supervisor is running."
    ),
    "exit.local_only": "Available from this computer only.",
    "exit.stopped_title": "The server is stopping",
    "exit.stopped_text": (
        "The supervisor was signalled. The web server and ingestion worker will "
        "exit shortly; it is safe to close this window."
    ),
    "exit.stopped_hint": "You can restart later with the run script.",
    "exit.stopped_close": "Close this window",
    "exit.pid_label": "Supervisor PID",
    "exit.signal_sent": "Stop request accepted.",
    "auth.logout": "Sign out",
    "auth.logout_aria": "Sign out of the current account",
    "auth.signed_in_as": "Signed in as {username}",
    "auth.login": "Sign in",
    "login.title": "Sign in",
    "login.lead": "Enter your local account to continue.",
    "login.username": "Username",
    "login.password": "Password",
    "login.submit": "Sign in",
    "login.hint": "The default administrator is created during installation.",
    "login.error.required": "Enter both username and password.",
    "login.error.invalid": "The username or password is incorrect.",
    "login.error.inactive": "This account is disabled.",
    "login.expired": "You were signed out automatically after 15 minutes of inactivity.",
    "login.success": "Welcome, {username}.",
    "login.logged_out": "You have been signed out.",
    "session.expiring": "Your session expires in {seconds} seconds due to inactivity.",
    "session.expired": "Your session expired. Please sign in again.",
    "clock.label": "Local date and time",
    "theme.toggle": "Toggle light/dark mode",
    "lang.current": "Language",
    "filters.title": "Filters",
    "filters.search": "Search",
    "filters.search_placeholder": "Filter by file name…",
    "filters.status": "Status",
    "filters.language": "Language",
    "filters.created": "Created date",
    "filters.any_date": "Any date",
    "filters.all": "All",
    "filters.clear": "Clear filters",
    "filters.active": "{count} filters active",
    "filters.results": "{shown} of {total} documents",
    "docs.no_matches": "No documents match the current filters.",
    "docs.view.cards": "Card view",
    "docs.view.table": "Table view",
    "table.filename": "File name",
    "table.status": "Status",
    "table.language": "Language",
    "table.pages": "Pages",
    "table.chunks": "Chunks",
    "table.size": "Size",
    "table.created": "Created",
    "table.actions": "Actions",
    "table.filter_column": "Filter {column}",
    "table.sort_column": "Sort by {column}",
    "table.empty": "No documents",
    "picker.select_date": "Select date",
    "picker.select_time": "Select time",
    "picker.today": "Today",
    "picker.now": "Now",
    "picker.clear": "Clear",
    "picker.done": "Done",
    "picker.prev_month": "Previous month",
    "picker.next_month": "Next month",
    "picker.hours": "Hour",
    "picker.minutes": "Minute",
    "picker.seconds": "Second",
    "picker.open": "Open date picker",
    "picker.clear_value": "Clear value",
}

_FA: dict[str, str] = {
    "app.name": "پرسش و پاسخ آفلاین اسناد",
    "app.tagline": "پاسخ‌های خصوصی و مستند از اسناد خودتان",
    "nav.skip": "رفتن به محتوا",
    "nav.chat": "گفتگو",
    "nav.documents": "اسناد",
    "nav.settings": "تنظیمات",
    "nav.exit": "خروج",
    "nav.theme": "پوسته",
    "theme.auto": "پوسته: سیستم",
    "theme.light": "پوسته: روشن",
    "theme.dark": "پوسته: تیره",
    "theme.aria": "تغییر پوستهٔ رنگی",
    "lang.en": "English",
    "lang.fa": "فارسی",
    "lang.switch": "زبان رابط",
    "common.cancel": "انصراف",
    "common.close": "بستن",
    "common.save": "ذخیره",
    "common.reset": "بازنشانی",
    "common.reset_defaults": "بازگرداندن پیش‌فرض‌ها",
    "common.delete": "حذف",
    "common.retry": "تلاش دوباره",
    "common.reindex": "نمایه‌سازی دوباره",
    "common.report": "گزارش",
    "common.copy": "رونوشت",
    "common.copied": "رونوشت شد",
    "common.loading": "در حال بارگذاری…",
    "common.error": "خطا",
    "common.all": "همه",
    "common.none": "هیچ‌کدام",
    "common.selected": "انتخاب‌شده",
    "common.documents": "سند",
    "common.document": "سند",
    "common.page": "صفحه",
    "common.pages": "صفحه",
    "common.chunks": "قطعه",
    "common.ocr_pages": "صفحه‌های OCR",
    "common.language": "زبان",
    "common.size": "حجم",
    "common.created": "ایجاد",
    "common.actions": "کارها",
    "common.status": "وضعیت",
    "common.details": "جزئیات",
    "common.not_available": "ناموجود",
    "common.on": "روشن",
    "common.off": "خاموش",
    "common.yes": "بله",
    "common.no": "نه",
    "common.back": "بازگشت",
    "common.refresh": "تازه‌سازی",
    "common.unknown": "نامشخص",
    "common.ready": "آماده",
    "common.processing": "در حال پردازش",
    "common.failed": "ناموفق",
    "common.na": "ناموجود",
    "common.seconds": "ثانیه",
    "common.minutes": "دقیقه",
    "common.eta": "حدود {seconds} ثانیه باقی مانده",
    "common.confirm_delete_document": (
        "«{name}» حذف شود؟ فایل، قطعه‌ها و ردیف‌های نمایهٔ آن پاک می‌شوند."
    ),
    "common.confirm_delete_conversation": (
        "این گفتگو و همهٔ پرسش‌ها و پاسخ‌های آن حذف شود؟"
    ),
    "footer.offline": "کاملاً آفلاین · ۱۰۰٪ محلی",
    "footer.privacy": "بدون ابر، بدون رهگیری، بدون منبع بیرونی",
    "home.title": "از اسناد خود بپرسید؛ پاسخ مستند بگیرید.",
    "home.lead": (
        "اسناد فارسی، عربی و انگلیسی روی همین رایانه می‌مانند. هر پاسخ با "
        "قطعه‌های انتخابی بررسی می‌شود و به متن اصلی پیوند دارد."
    ),
    "home.lead_alt": (
        "Ask cited questions about your own documents in Persian, Arabic and "
        "English. Everything runs on this machine — no cloud, no telemetry."
    ),
    "home.start_chat": "شروع گفتگو",
    "home.manage_documents": "مدیریت اسناد",
    "home.offline_title": "آفلاین به‌صورت طراحی‌شده",
    "home.offline_text": (
        "مدل زبانی، امبدینگ، OCR و قلم‌ها همه محلی‌اند. سرور فقط به loopback "
        "گوش می‌دهد."
    ),
    "home.citations_title": "شواهد یا خودداری",
    "home.citations_text": (
        "پاسخ باید شاهد انتخاب‌شده را عیناً نقل کند. پاسخ بی‌پشتوانه به‌جای "
        "حدس زدن ارائه نمی‌شود."
    ),
    "home.languages_title": "فارسی، عربی، انگلیسی",
    "home.languages_text": (
        "حرکات، نیم‌فاصله، ی و ک عربی/فارسی و ارقام برای جست‌وجو یکسان می‌شوند، "
        "بی‌آنکه نقل‌قول اصلی تغییر کند."
    ),
    "home.status_title": "وضعیت محلی",
    "home.llm_ready": "مدل زبانی آماده است",
    "home.llm_unavailable": "مدل زبانی در دسترس نیست",
    "home.docs_ready": "{ready} از {total} سند آماده است",
    "home.open_settings": "بازکردن تنظیمات",
    "docs.title": "اسناد",
    "docs.lead": (
        "فایل بارگذاری کنید، پیشرفت استخراج و نمایه‌سازی را ببینید و مشخص کنید "
        "گفتگو کدام اسناد را جست‌وجو کند."
    ),
    "docs.upload_title": "افزودن سند",
    "docs.upload_hint": "فایل‌ها را اینجا رها کنید یا از رایانه انتخاب کنید.",
    "docs.upload_browse": "انتخاب فایل",
    "docs.upload_drop": "برای بارگذاری رها کنید",
    "docs.uploading": "در حال بارگذاری…",
    "docs.upload_progress": "بارگذاری {percent}٪",
    "docs.upload_done": "بارگذاری کامل شد",
    "docs.upload_failed": "بارگذاری ناموفق بود",
    "docs.upload_none": "دست‌کم یک فایل انتخاب کنید.",
    "docs.upload_types": "PDF، آفیس، EPUB، HTML، CSV، متن و تصویر",
    "docs.list_title": "کتابخانهٔ شما",
    "docs.empty": "هنوز سندی ندارید.",
    "docs.empty_hint": "برای شروع یک PDF، فایل Word، متن یا تصویر بارگذاری کنید.",
    "docs.scope_title": "دامنهٔ گفتگو",
    "docs.scope_help": (
        "مشخص کنید گفتگو چه چیزی را جست‌وجو کند. انتخاب نکردن هیچ سندی، حالت "
        "مستقیم و بدون اتکا به سند را فعال می‌کند."
    ),
    "docs.scope_all": "همهٔ اسناد آماده",
    "docs.scope_selected": "فقط اسناد انتخاب‌شده",
    "docs.scope_selected_help": "یک یا چند سند آماده را در ادامه برای جست‌وجو و گفتگو فعال کنید.",
    "docs.scope_none": "هیچ سندی (پاسخ مستقیم مدل)",
    "docs.scope_summary_all": "همهٔ اسناد آماده ({count})",
    "docs.scope_summary_selected": "{count} سند انتخاب‌شده",
    "docs.scope_summary_none": "هیچ سندی — فقط دانش مدل",
    "docs.scope_enable_document": "فعال‌سازی برای جست‌وجو و گفتگو",
    "docs.scope_disable_document": "غیرفعال‌سازی برای جست‌وجو و گفتگو",
    "docs.scope_enabled": "فعال برای جست‌وجو و گفتگو",
    "docs.scope_disabled": "غیرفعال برای جست‌وجو و گفتگو",
    "docs.scope_on": "فعال",
    "docs.scope_off": "غیرفعال",
    "docs.ready_only_hint": "فقط اسناد آماده می‌توانند پاسخ بدهند.",
    "docs.report_title": "گزارش استخراج",
    "docs.report_empty": "هنوز گزارش استخراجی موجود نیست.",
    "docs.delete_confirm": "«{name}» حذف شود؟",
    "docs.retrieval_mode": "بازیابی",
    "docs.ocr": "OCR",
    "docs.ocr_summary": "{pages} صفحه · اطمینان {confidence}",
    "docs.pages_chunks": "{pages} صفحه · {chunks} قطعه",
    "docs.uploaded_at": "بارگذاری",
    "docs.indexed_at": "نمایه‌سازی",
    "docs.no_report": "بدون گزارش",
    "docs.chat_with_selected": "شروع گفتگو",
    "docs.refresh": "تازه‌سازی",
    "docs.scope_saved": "دامنه ذخیره شد",
    "docs.polling": "به‌روزرسانی زندهٔ پیشرفت…",
    "docs.file_too_large": "این فایل از حد مجاز بزرگ‌تر است.",
    "docs.status.uploaded": "بارگذاری شد",
    "docs.status.queued": "در صف",
    "docs.status.extracting": "استخراج متن",
    "docs.status.ocr": "اجرای OCR",
    "docs.status.chunking": "قطعه‌بندی",
    "docs.status.embedding": "ساخت امبدینگ",
    "docs.status.indexing": "ساخت نمایه",
    "docs.status.ready": "آماده",
    "docs.status.failed": "ناموفق",
    "docs.message.created": "بارگذاری شد",
    "docs.message.replaced": "نسخهٔ پیشین جایگزین شد",
    "docs.message.identical": "فایل یکسان است؛ تغییری نکرد",
    "docs.message.duplicate": "این محتوا از قبل وجود دارد",
    "docs.message.renamed": "محتوای موجود تغییر نام یافت",
    "chat.title": "گفتگو",
    "chat.new": "گفتگوی تازه",
    "chat.conversations": "گفتگوها",
    "chat.no_conversations": "هنوز گفتگویی نیست.",
    "chat.scope_title": "دامنهٔ جست‌وجو",
    "chat.scope_help": "فقط اسناد آماده و تیک‌خورده جست‌وجو می‌شوند.",
    "chat.scope_indicator_all": "جست‌وجو در همهٔ اسناد آماده",
    "chat.scope_indicator_selected": "جست‌وجو در {count} سند انتخاب‌شده",
    "chat.scope_indicator_none": "هیچ سندی انتخاب نشده — حالت مستقیم مدل",
    "chat.scope_indicator_loading": "در حال بارگذاری اسناد…",
    "chat.placeholder": "دربارهٔ اسناد خود بپرسید…",
    "chat.model_label": "مدل",
    "chat.local_models_group": "مدل‌های محلی",
    "chat.online_models_group": "مدل‌های آنلاین",
    "chat.model_none": "مدلی در دسترس نیست",
    "chat.model_connecting": "در حال بررسی اتصال…",
    "chat.model_connected": "متصل",
    "chat.model_disconnected": "قطع",
    "chat.model_saving": "در حال تغییر مدل…",
    "chat.model_save_failed": "تغییر مدل ممکن نشد.",
    "chat.send": "ارسال",
    "chat.stop": "توقف",
    "chat.stopping": "در حال توقف…",
    "chat.regenerate": "پاسخ دوباره",
    "chat.copy": "رونوشت پاسخ",
    "chat.copy_question": "رونوشت پرسش",
    "chat.copy_sources": "رونوشت منابع",
    "chat.thinking": "در حال جست‌وجو و بررسی شواهد…",
    "chat.generating": "در حال تولید پاسخ مستند…",
    "chat.empty_title": "نخستین پرسش را بپرسید",
    "chat.empty_text": (
        "در سمت راست اسناد را انتخاب کنید و به فارسی، عربی یا انگلیسی بپرسید. "
        "هر پاسخ واقعی ارجاع قابل بررسی یا خودداری صریح خواهد داشت."
    ),
    "chat.you": "شما",
    "chat.assistant": "دستیار",
    "chat.verified": "ارجاع‌های بررسی‌شده",
    "chat.unverified": "بررسی‌نشده",
    "chat.grounded": "مستند به اسناد",
    "chat.ungrounded": "پاسخ مدل بدون اتکا به اسناد",
    "chat.exam": "پاسخ از کلید ذخیره‌شدهٔ آزمون",
    "chat.direct": "مدل مستقیم",
    "chat.confidence": "اطمینان",
    "chat.confidence_high": "بالا",
    "chat.confidence_medium": "متوسط",
    "chat.confidence_low": "پایین",
    "chat.sources": "منابع",
    "chat.sources_expand": "نمایش جزئیات منابع",
    "chat.no_sources": "برای این پاسخ منبعی نیست.",
    "chat.source": "منبع",
    "chat.open_source": "بازکردن قطعهٔ اصلی",
    "chat.source_missing": "قطعهٔ اصلی دیگر در دسترس نیست.",
    "chat.refused": "پاسخ داده نشد",
    "chat.cancelled": "تولید پاسخ متوقف شد",
    "chat.error": "پاسخ ممکن نشد",
    "chat.confirmation_required": "نیاز به تأیید",
    "chat.direct_confirm_title": "بدون سند پاسخ داده شود؟",
    "chat.direct_confirm_intro": (
        "هیچ سندی انتخاب نکرده‌اید. مدل می‌تواند از دانش عمومی پاسخ دهد، اما "
        "نتیجه به اسناد شما مستند نخواهد بود."
    ),
    "chat.direct_confirm_ok": "ادامه بدون سند",
    "chat.direct_confirm_cancel": "بگذارید سند انتخاب کنم",
    "chat.direct_ungrounded_notice": (
        "این پاسخ در اسناد شما پیدا نشد و توسط مدل ساخته شده است."
    ),
    "chat.exam_notice": "این پرسش با بانک پرسش ذخیره‌شده مطابقت داشت.",
    "chat.stop_requested": "در حال توقف تولید پاسخ…",
    "chat.network_error": "سرور محلی در دسترس نبود.",
    "chat.generation_in_progress": (
        "پاسخ دیگری در حال تولید است. تا پایان آن صبر کنید یا نخست آن را متوقف کنید."
    ),
    "chat.no_documents": "هیچ سندی انتخاب نشده است.",
    "chat.send_failed": "پرسش ارسال نشد.",
    "chat.conversation_deleted": "گفتگو حذف شد.",
    "chat.sources_for_answer": "منابع این پاسخ",
    "chat.source_page": "صفحهٔ {page}",
    "chat.source_section": "بخش",
    "chat.source_quote": "نقل‌قول بررسی‌شده",
    "chat.source_full": "بازکردن قطعهٔ کامل",
    "chat.source_verified": "نقل‌قول بررسی شد",
    "chat.answer_key": "کلید پاسخ",
    "chat.match": "میزان تطابق",
    "chat.scope_changed": "دامنه تغییر کرد",
    "chat.delete_confirm": "این گفتگو حذف شود؟",
    "chat.retry_failed": "پرسش دوباره ارسال نشد.",
    "source.title": "قطعهٔ اصلی",
    "source.close": "بستن",
    "source.page": "صفحهٔ {page}",
    "source.section": "بخش: {section}",
    "source.quote": "نقل‌قول ارجاع‌شده",
    "source.full_text": "متن کامل قطعه",
    "source.copy_quote": "رونوشت نقل‌قول ارجاع‌شده",
    "source.copy_full_text": "رونوشت متن کامل قطعه",
    "source.verified_quote": "بخش برجسته همان نقل‌قول بررسی‌شده است.",
    "source.unverified_quote": "نقل‌قول در این قطعه پیدا نشد.",
    "source.document_missing": "سند مبدأ حذف شده است.",
    "source.loading": "در حال بارگذاری قطعه…",
    "settings.title": "تنظیمات",
    "settings.lead": (
        "پیش‌فرض‌های ایمن و زمان‌اجرا برای مدل محلی، بازیابی، OCR و قطعه‌بندی. "
        "تغییرها محلی ذخیره می‌شوند و بر درخواست‌ها و کارهای تازه اثر می‌گذارند."
    ),
    "settings.saved": "تنظیمات ذخیره شد.",
    "settings.reset_done": "تنظیمات به پیش‌فرض‌های محیط بازگشت.",
    "settings.restart_hint": (
        "تغییر پروفایل مدل ممکن است باعث بارگذاری دوبارهٔ مدل محلی در درخواست "
        "بعدی شود."
    ),
    "settings.current": "کنونی",
    "settings.default": "پیش‌فرض",
    "settings.overridden": "تغییرکرده",
    "settings.unsaved": "تغییرهای ذخیره‌نشده",
    "settings.save": "ذخیرهٔ تنظیمات",
    "settings.reset_all": "بازگرداندن پیش‌فرض‌ها",
    "settings.reset_confirm": "همهٔ تغییرهای صفحهٔ تنظیمات دور ریخته و پیش‌فرض‌ها بازگردانده شود؟",
    "settings.danger_note": (
        "مدل‌های محلی فقط از پوشهٔ models انتخاب می‌شوند. اطلاعات ارائه‌دهندهٔ آنلاین "
        "در پروندهٔ تنظیمات محلیِ مخصوص مالک ذخیره و دیگر نمایش داده نمی‌شود؛ "
        "برنامه تا وقتی ارائه‌دهندهٔ آنلاین را صریحاً فعال نکنید آفلاین می‌ماند."
    ),
    "settings.groups.llm": "مدل زبانی",
    "settings.groups.online": "ارائه‌دهندهٔ LLM آنلاین",
    "settings.groups.retrieval": "بازیابی و خودداری",
    "settings.groups.qa": "پاسخ مستند",
    "settings.groups.ocr": "OCR و PDF",
    "settings.groups.chunking": "قطعه‌بندی",
    "settings.llm_status": "آمادگی مدل",
    "settings.llm_ready": "آماده",
    "settings.llm_unavailable": "ناموجود",
    "settings.models_title": "انتخاب مدل",
    "settings.models_lead": (
        "یکی از مدل‌های محلی GGUF یا مدلی از ارائه‌دهندهٔ آنلاین متصل را انتخاب کنید."
    ),
    "settings.local_models": "مدل محلی",
    "settings.local_model_default": "پیش‌فرض (پروفایل / محیط)",
    "settings.local_model_empty": "هیچ مدل محلی GGUF پیدا نشد",
    "settings.online_models": "مدل آنلاین",
    "settings.online_model_placeholder": "مدل را انتخاب کنید یا شناسهٔ آن را بنویسید",
    "settings.models_not_loaded": "برای انتخاب، مدل‌ها را بارگذاری کنید…",
    "settings.models_choose": "یک مدل انتخاب کنید…",
    "settings.models_empty": "مدلی در دسترس نیست",
    "settings.models_loaded": "مدل‌ها بارگذاری شدند.",
    "settings.models_failed": "دریافت فهرست مدل‌ها ناموفق بود.",
    "settings.fetch_models": "بارگذاری مدل‌ها",
    "settings.test_connection": "آزمایش اتصال",
    "settings.online_connection_title": "اتصال LLM آنلاین",
    "settings.online_connection_help": (
        "خودش چیزی ذخیره نمی‌کند؛ پس از آزمایش موفق، تنظیمات را ذخیره کنید. "
        "کلید API فقط در پروندهٔ محلی تنظیماتِ مخصوص مالک نگه‌داری می‌شود."
    ),
    "settings.online_checking": "در حال بررسی اتصال آنلاین…",
    "settings.online_testing": "در حال آزمایش اتصال…",
    "settings.online_connected": "LLM آنلاین متصل است",
    "settings.online_disconnected": "LLM آنلاین متصل نیست",
    "settings.online_disabled": "LLM آنلاین خاموش است (مدل محلی)",
    "settings.online_not_configured": "LLM آنلاین پیکربندی نشده است",
    "settings.key_configured": "ثبت شده",
    "settings.key_not_configured": "ثبت نشده",
    "settings.key_placeholder": "کلید API را وارد کنید (در صورت نیاز)",
    "settings.key_configured_placeholder": "کلید ذخیره شده — برای حفظ، خالی بگذارید",
    "pref.llm_profile.label": "پروفایل مدل",
    "pref.llm_profile.help": "small برای رایانهٔ کم‌حافظه؛ medium/large کیفیت بهتر.",
    "pref.llm_context.label": "اندازهٔ زمینه (توکن)",
    "pref.llm_context.help": "کل پنجرهٔ زمینه برای پرسش و پاسخ.",
    "pref.llm_max_tokens.label": "سهمیهٔ پاسخ (توکن)",
    "pref.llm_max_tokens.help": "بیشترین توکن تولیدی برای هر پاسخ.",
    "pref.llm_threads.label": "رشته‌های پردازنده",
    "pref.llm_threads.help": "تعداد رشته‌های llama.cpp برای تولید.",
    "pref.local_model.label": "پروندهٔ مدل محلی",
    "pref.local_model.help": "وقتی مدل محلی GGUF انتخاب شود، جای پروفایل را می‌گیرد.",
    "pref.online_enabled.label": "استفاده از LLM آنلاین",
    "pref.online_enabled.help": (
        "با فعال بودن، پاسخ‌ها از ارائه‌دهندهٔ آنلاین سازگار با OpenAI به‌جای "
        "مدل محلی استفاده می‌کنند."
    ),
    "pref.online_provider.label": "نام ارائه‌دهنده",
    "pref.online_provider.help": "یک برچسب مانند OpenAI، OpenRouter، Groq یا Ollama.",
    "pref.online_base_url.label": "نشانی پایه (Base URL)",
    "pref.online_base_url.help": (
        "نشانی پایهٔ API سازگار با OpenAI، مثلاً https://api.openai.com/v1."
    ),
    "pref.online_api_key.label": "کلید API",
    "pref.online_api_key.help": (
        "فقط به ارائه‌دهندهٔ پیکربندی‌شده فرستاده می‌شود. برای حفظ کلید ذخیره‌شده، خالی بگذارید."
    ),
    "pref.online_model.label": "مدل آنلاین",
    "pref.online_model.help": (
        "شناسهٔ مدلی که به ارائه‌دهنده فرستاده می‌شود. برای انتخاب، مدل‌های ارائه‌دهنده را بارگذاری کنید."
    ),
    "pref.online_timeout.label": "مهلت درخواست (ثانیه)",
    "pref.online_timeout.help": "بیشترین زمان انتظار برای درخواست ارائه‌دهندهٔ آنلاین.",
    "pref.confidence.label": "کمترین اطمینان",
    "pref.confidence.help": "کمتر از این مقدار، پاسخ به سبب شواهد ناکافی رد می‌شود.",
    "pref.coverage.label": "کمترین پوشش پرسش",
    "pref.coverage.help": "سهم واژه‌های پرسش که باید در قطعهٔ نخست باشد.",
    "pref.top_k.label": "قطعه‌های پس از بازچینش",
    "pref.top_k.help": "شمار قطعه‌های شواهد نگه‌داشته برای زمینهٔ پاسخ.",
    "pref.min_hits.label": "کمترین قطعه",
    "pref.min_hits.help": "کمتر از این تعداد، شواهد ناکافی است.",
    "pref.strict.label": "بررسی سخت‌گیرانهٔ ارجاع",
    "pref.strict.help": "پاسخ‌هایی که نقل‌قول یا ارجاعشان تأیید نشود ارائه نمی‌شوند.",
    "pref.direct.label": "اجازهٔ حالت مستقیم مدل",
    "pref.direct.help": "پاسخ بدون اتکا به سند، فقط پس از تأیید صریح.",
    "pref.model_only.label": "پاسخ فقط از مدل (بدون جست‌وجو در اسناد)",
    "pref.model_only.help": (
        "اسناد را جست‌وجو یا ارجاع نمی‌کند؛ پاسخ از مدل محلی یا آنلاین ساخته "
        "می‌شود و به‌عنوان پاسخ مدل علامت می‌خورد."
    ),
    "pref.max_sources.label": "بیشترین منبع",
    "pref.max_sources.help": "شمار بلوک‌های شواهد در یک پرسش مدل.",
    "pref.ocr_enabled.label": "فعال‌کردن OCR",
    "pref.ocr_enabled.help": "استفاده از Tesseract برای صفحه‌ها و تصویرهای اسکن‌شده.",
    "pref.ocr_languages.label": "زبان‌های OCR",
    "pref.ocr_languages.help": "کدهای زبان Tesseract، مثلاً fas+ara+eng.",
    "pref.ocr_dpi.label": "DPI در OCR",
    "pref.ocr_dpi.help": "تفکیک‌پذیری رستر کردن صفحه‌های اسکن‌شده.",
    "pref.pdf_ocr.label": "OCR جایگزین PDF",
    "pref.pdf_ocr.help": "OCR صفحه‌هایی که لایهٔ متنشان ناقص یا خراب است.",
    "pref.pdf_quality.label": "آستانهٔ کیفیت PDF",
    "pref.pdf_quality.help": "متن بومی پایین‌تر از این امتیاز، OCR را فعال می‌کند.",
    "pref.chunk_target.label": "اندازهٔ هدف قطعه (توکن)",
    "pref.chunk_target.help": "اندازهٔ ترجیحی قطعه‌های بازیابی.",
    "pref.chunk_max.label": "بیشترین اندازهٔ قطعه (توکن)",
    "pref.chunk_max.help": "سقف سخت پیش از شروع قطعهٔ تازه؛ باید ≥ هدف باشد.",
    "pref.chunk_overlap.label": "نسبت هم‌پوشانی قطعه",
    "pref.chunk_overlap.help": "بخشی از قطعهٔ پیشین که برای زمینه تکرار می‌شود.",
    "pref.chunk_headings.label": "نگه‌داشتن قطعهٔ سرتیتر",
    "pref.chunk_headings.help": "نمایه‌سازی سرتیترهای بخش به‌صورت قطعهٔ جدا.",
    "errors.required": "این مقدار لازم است.",
    "errors.number": "یک عدد معتبر وارد کنید.",
    "errors.invalid": "یک مقدار معتبر وارد کنید.",
    "errors.range": "مقدار بیرون از محدودهٔ ایمن است.",
    "errors.choice": "یکی از مقدارهای مجاز را انتخاب کنید.",
    "errors.format": "کدهای زبان را با علامت + جدا کنید، مانند fas+ara+eng.",
    "errors.url": "یک نشانی معتبر http:// یا https:// بدون اطلاعات ورود وارد کنید.",
    "errors.chunk_order": "بیشترین اندازهٔ قطعه باید بزرگ‌تر یا مساوی هدف باشد.",
    "errors.context_order": "سهمیهٔ پاسخ باید کمتر از اندازهٔ زمینه باشد.",
    "errors.generic": "خطایی رخ داد.",
    "errors.generation_busy": (
        "پاسخ دیگری در حال تولید است. تا پایان آن صبر کنید یا نخست آن را متوقف کنید."
    ),
    "errors.invalid_language": "زبان رابط پشتیبانی نمی‌شود.",
    "errors.not_local": "خروج فقط از همین رایانه ممکن است.",
    "errors.no_pid": "فایل PID ناظر پیدا نشد. برنامه را با run.sh اجرا کنید.",
    "errors.invalid_pid": "فایل PID ناظر نامعتبر است.",
    "errors.pid_self": "ارسال سیگنال به خودِ فرایند وب مجاز نیست.",
    "errors.stale_pid": "فرایند ناظر دیگر در حال اجرا نیست.",
    "errors.signal_failed": "ارسال سیگنال به ناظر ناموفق بود.",
    "errors.upload_none": "دست‌کم یک فایل انتخاب کنید.",
    "exit.confirm": "سرور محلی و همهٔ کارگرهای پس‌زمینهٔ آن متوقف شوند؟",
    "exit.button": "توقف سرور",
    "exit.title": "توقف سرور",
    "exit.text": "این کار درخواست توقف را به ناظر run.sh می‌فرستد.",
    "exit.failed_title": "سرور متوقف نشد",
    "exit.failed_text": (
        "نقطهٔ خروج فقط از loopback و تنها وقتی ناظر run.sh در حال اجراست "
        "در دسترس است."
    ),
    "exit.local_only": "فقط از همین رایانه در دسترس است.",
    "exit.stopped_title": "سرور در حال توقف است",
    "exit.stopped_text": (
        "به ناظر سیگنال داده شد. سرور وب و کارگر دریافت به‌زودی خارج می‌شوند؛ "
        "بستن این پنجره بی‌خطر است."
    ),
    "exit.stopped_hint": "بعداً می‌توانید با اسکریپت اجرا دوباره شروع کنید.",
    "exit.stopped_close": "بستن این پنجره",
    "exit.pid_label": "PID ناظر",
    "exit.signal_sent": "درخواست توقف پذیرفته شد.",
    "auth.logout": "خروج از حساب",
    "auth.logout_aria": "خروج از حساب کاربری فعلی",
    "auth.signed_in_as": "وارد شده با {username}",
    "auth.login": "ورود",
    "login.title": "ورود به سامانه",
    "login.lead": "برای ادامه وارد حساب محلی خود شوید.",
    "login.username": "نام کاربری",
    "login.password": "گذرواژه",
    "login.submit": "ورود",
    "login.hint": "حساب مدیر پیش‌فرض هنگام نصب ایجاد می‌شود.",
    "login.error.required": "نام کاربری و گذرواژه را وارد کنید.",
    "login.error.invalid": "نام کاربری یا گذرواژه نادرست است.",
    "login.error.inactive": "این حساب غیرفعال است.",
    "login.expired": "به دلیل ۱۵ دقیقه بی‌فعالیتی به‌طور خودکار خارج شدید.",
    "login.success": "خوش آمدید، {username}.",
    "login.logged_out": "از حساب خود خارج شدید.",
    "session.expiring": "نشست شما به دلیل بی‌فعالیتی تا {seconds} ثانیه دیگر منقضی می‌شود.",
    "session.expired": "نشست شما منقضی شد. لطفاً دوباره وارد شوید.",
    "clock.label": "تاریخ و ساعت محلی",
    "theme.toggle": "تغییر حالت روشن/تاریک",
    "lang.current": "زبان",
    "filters.title": "فیلترها",
    "filters.search": "جستجو",
    "filters.search_placeholder": "فیلتر بر اساس نام فایل…",
    "filters.status": "وضعیت",
    "filters.language": "زبان",
    "filters.created": "تاریخ ایجاد",
    "filters.any_date": "هر تاریخی",
    "filters.all": "همه",
    "filters.clear": "لغو فیلترها",
    "filters.active": "{count} فیلتر فعال",
    "filters.results": "{shown} از {total} سند",
    "docs.no_matches": "هیچ سندی با فیلترهای فعلی مطابقت ندارد.",
    "docs.view.cards": "نمای کارتی",
    "docs.view.table": "نمای جدولی",
    "table.filename": "نام فایل",
    "table.status": "وضعیت",
    "table.language": "زبان",
    "table.pages": "صفحات",
    "table.chunks": "قطعه‌ها",
    "table.size": "حجم",
    "table.created": "تاریخ ایجاد",
    "table.actions": "عملیات",
    "table.filter_column": "فیلتر {column}",
    "table.sort_column": "مرتب‌سازی بر اساس {column}",
    "table.empty": "سندی وجود ندارد",
    "picker.select_date": "انتخاب تاریخ",
    "picker.select_time": "انتخاب ساعت",
    "picker.today": "امروز",
    "picker.now": "اکنون",
    "picker.clear": "پاک کردن",
    "picker.done": "تأیید",
    "picker.prev_month": "ماه قبل",
    "picker.next_month": "ماه بعد",
    "picker.hours": "ساعت",
    "picker.minutes": "دقیقه",
    "picker.seconds": "ثانیه",
    "picker.open": "باز کردن انتخابگر تاریخ",
    "picker.clear_value": "پاک کردن مقدار",
}

TRANSLATIONS: dict[str, dict[str, str]] = {
    key: {"en": value, "fa": _FA.get(key, value)} for key, value in _EN.items()
}
# Include a Persian key that is not present in English, if one is ever added.
for _key, _value in _FA.items():
    TRANSLATIONS.setdefault(_key, {"en": _key, "fa": _value})


def normalize_ui_language(value: str | None) -> str:
    code = str(value or "").strip().lower()
    return code if code in SUPPORTED_UI_LANGUAGES else DEFAULT_UI_LANGUAGE


def translate(key: str, language: str = "en", **values: object) -> str:
    """Translate one key, formatting optional named placeholders safely."""

    code = normalize_ui_language(language)
    entry = TRANSLATIONS.get(str(key))
    if entry is None:
        return str(key)
    text = entry.get(code) or entry.get(DEFAULT_UI_LANGUAGE) or str(key)
    if values:
        try:
            return text.format(**values)
        except (KeyError, IndexError, ValueError):
            return text
    return text


def ui_strings(language: str = "en") -> dict[str, str]:
    code = normalize_ui_language(language)
    return {
        key: (entry.get(code) or entry.get(DEFAULT_UI_LANGUAGE) or key)
        for key, entry in TRANSLATIONS.items()
    }


def missing_translation_keys() -> list[str]:
    """Utility used by tests/docs to keep both dictionaries in sync."""

    return sorted(set(_EN) ^ set(_FA))


def translation_table() -> Mapping[str, Mapping[str, str]]:
    return TRANSLATIONS


__all__ = [
    "DEFAULT_UI_LANGUAGE",
    "SUPPORTED_UI_LANGUAGES",
    "TRANSLATIONS",
    "missing_translation_keys",
    "normalize_ui_language",
    "translate",
    "translation_table",
    "ui_strings",
]
