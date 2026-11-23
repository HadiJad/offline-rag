"""Isolated settings for ``scripts/eval.py``.

The evaluation harness creates a temporary corpus and indexes it.  Reusing the
test profile keeps that work out of the real ``data/`` directory and the
developer's SQLite database: an in-memory database plus temporary index/media
directories are created per process.  Model files are still read from
``MODELS_DIR`` when ``--embedding auto`` / ``--llm auto`` is requested.
"""

from config.settings.test import *  # noqa: F401,F403
