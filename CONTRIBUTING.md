# Contributing

Thanks for helping improve Offline Document QA.

## Ground rules

1. **Offline by default.** No runtime network calls, no CDN assets, no
   telemetry. New dependencies must be installable from a local wheelhouse.
2. **Accuracy over cleverness.** Retrieval/answer changes need evidence in the
   evaluation harness, not just a plausible demo.
3. **Persian/Arabic text care.** Preserve display text exactly; only the
   normalized search form may be aggressively rewritten.
4. **Tests.** Every bug fix needs a regression test. Run:

   ```bash
   .venv/bin/python -m pytest
   .venv/bin/ruff check .
   ```

5. **Docs in the same commit.** Update `docs/en/` and `docs/fa/` plus
   `docs/PROGRESS.md`/`docs/DECISIONS.md` when behaviour or decisions change.

## Commit style

Conventional commits, e.g. `feat(nlp): add ZWNJ-aware query variants`,
`fix(documents): remove orphan FTS rows on replace`.

## Pull requests

Describe what changed, how it was verified (commands/tests), and any
trade-offs. Do not commit models, data, `.env`, or personal documents.
