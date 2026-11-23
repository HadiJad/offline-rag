"""Request middleware that applies persisted settings-page preferences."""

from __future__ import annotations

import logging

from config.runtime_preferences import apply_runtime_preferences

logger = logging.getLogger(__name__)


class RuntimePreferencesMiddleware:
    """Apply the small validated settings overlay before every request.

    The file is tiny and only read when present.  Applying it here means a
    saved retrieval/OCR/chunking change takes effect on the next request
    without restarting the web process.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        try:
            apply_runtime_preferences()
        except Exception:  # pragma: no cover - a broken file must not break the UI
            logger.exception("Could not apply runtime preferences")
        return self.get_response(request)
