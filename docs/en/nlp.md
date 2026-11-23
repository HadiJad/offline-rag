# Persian / Arabic / English NLP

The `apps/nlp` package is the accuracy foundation of the project. Retrieval and
answering are only as good as the text normalization beneath them, so every
rule here is explicit, configurable where sensible, and unit-tested.

## Two text forms

| Form | Purpose | What is preserved / changed |
|---|---|---|
| **display** | Citations, quotes, UI | Original logical order; harakat, tatweel, ZWNJ and presentation forms preserved. Only NFC, line-ending normalization, BOM/control/BiDi removal and trailing-space trimming. |
| **search (loose)** | Indexing, matching | NFKC/presentation-form folding, diacritics/tatweel removed, letter/digit/punctuation unification, ZWNJ removed (or spaced/preserved on request). |
| **search (strict)** | Exact quoted matches | Same cleanup, but hamza/yeh/kaf/teh-marbuta distinctions and ZWNJ are preserved. |

Stored text is always in **logical order**. Visual/BiDi reordering is a display
concern only (`dir="auto"` in templates); it is never applied to data.

## Normalization pipeline (loose search form)

1. **NFKC per source character**, with an exact offset map. This folds Arabic
   presentation forms (`U+FB50–FDFF`, `U+FE70–FEFF`) to base letters and expands
   ligatures such as `ﻻ` → `لا` while remembering the original index.
2. **Remove invisible/control characters**: BOM, soft hyphen, LRM/RLM, LRE/RLE/
   PDF/LRO/RLO, LRI/RLI/FSI/PDI, ZWSP, ZWJ, word joiner. ZWNJ is handled
   separately because it is meaningful in Persian.
3. **Remove Arabic diacritics and Quranic marks**: `U+0610–061A`,
   `U+064B–065F`, `U+0670`, `U+06D6–06ED`, `U+08D3–08E1`, `U+08E3–08FF`.
   This makes `كَتَبَ` and `كتب` identical for search while the display form
   keeps the harakat.
4. **Remove tatweel/kashida** (`U+0640`).
5. **Unify letters (loose form only)**:
   - `ي ى ئ` → `ی`
   - `ك` → `ک`
   - `ة` → `ه`; `ۀ ۂ ۃ` → `ه`
   - `أ إ آ ٱ ٲ ٳ ٵ` → `ا`
   - `ؤ` → `و`
   - standalone `ء` and combining hamza are dropped
   - `ە ہ ھ` → `ه`
   - Persian `پ چ ژ گ` are preserved.
6. **Digits → ASCII**: Persian `۰–۹`, Arabic-Indic `٠–٩`, Western `0–9`.
7. **Canonical punctuation**: `،`→`,`, `؛`→`;`, `؟`→`?`, `٪`→`%`, `٫`→`.`,
   `٬`→`,`, `«»`→`"`, `۔`→`.`, dashes→`-`, ellipsis→`...`, non-breaking
   spaces→space.
8. **ZWNJ handling**: loose default removes ZWNJ; `zwnj="space"` turns it into a
   space; `zwnj="preserve"` keeps it. Strict defaults to preserve.
9. **Whitespace collapse** to single spaces and trimming.

The pipeline is idempotent: applying it twice yields the same search text.

### Why not make `می خواهم` and `میخواهم` globally identical?

`می` can be a standalone Persian word ("wine"), so unconditionally joining every
`می ` would corrupt some text. Instead, `normalize_search` is a pure,
predictable transform, and the **variant generator** (`generate_query_variants`)
produces joined, spaced and half-space forms. Retrieval fuses those variants.
The acceptance test asserts that every pair meets in at least one search form.

## Offset mapping

`normalize_search()` returns a `NormalizedText`:

```python
from apps.nlp import normalize_search

nt = normalize_search("مي\u200cخواهم")
nt.text                    # "میخواهم"
nt.offsets                 # (0, 1, 3, 4, 5, 6, 7)
nt.source_span(0, 3)       # (0, 4) — includes the removed ZWNJ
nt.source_text(0, 3)       # "مي\u200cخ"
```

The offset map is character-level, so a retrieved normalized match can be
highlighted exactly in the original passage. When NFKC expands one glyph into
several letters, all output characters point to the same source index.

## Language detection

`detect_language(text)` returns `LanguageResult(code, confidence, scores)` with
`fa`, `ar`, `en`, `mixed` or `unknown`. It combines:

- Arabic-script vs Latin script ratios;
- Persian-only letters (`پ چ ژ گ`) and Persian yeh/kaf (`ی ک`);
- Arabic-specific cues (`ي ك ة ى`) and harakat;
- small distinctive word lists for Persian and Arabic.

Short ambiguous strings return `unknown` with low confidence instead of a
guess. `detect_script()` reports `arabic`, `latin`, `mixed`, `other` or `none`.
The detector is used per query, per paragraph and per chunk.

## Tokenization and lexical views

`tokenize_for_index(text)` returns three views:

1. **words** — normalized, lowercased Latin, script-aware word boundaries;
2. **stems** — conservative light stemming:
   - Persian: `می/نمی` prefixes, `ها/های/هایی/تر/ترین/مان/تان/شان/ام/ات/اش/یم/ید/ند` suffixes;
   - Arabic: `ال` prefix (with exceptions such as `الله`), `ات/ون/ين/ان/ها/هم/كم/نا` suffixes;
   - English: light plural/`ing`/`ed` rules with exception lists.
   No token is shortened below three characters; ambiguous single words are
   left untouched.
3. **character 3–5-grams** with word boundaries, to survive spelling variants.

Stopword lists exist for fa/ar/en but are **not** used to drop evidence by
default; they are available for query content-token checks.

## Query variants

`generate_query_variants(query)` returns deduplicated, weighted `QueryVariant`s:

- loose base (weight 1.0) and strict form (1.15 for exact quotes);
- ZWNJ/space/joined forms and Persian affix variants;
- Arabic↔Persian yeh/kaf variants;
- diacritic-stripped form;
- Persian/Arabic-Indic/Western digit representations;
- one-token-at-a-time affix replacements.

The result is bounded (`max_variants`, default 32) and sorted by weight.
`expand_query_terms()` converts all variants into words, stems and n-grams for
FTS5.

## Line-break and spacing repair

`repair_line_breaks()` joins hyphenated line endings and broken lines
conservatively, while preserving paragraph breaks, sentence endings and list
markers. `repair_persian_spacing()` is opt-in and only fixes high-confidence
patterns (`می خواهم` → `می‌خواهم`, `کتاب ها` → `کتاب‌ها`). Ingestion decides
whether to apply it; the default is off to avoid changing meaning.

## Tests

`tests/unit/test_nlp_normalize.py`, `test_nlp_language.py`,
`test_nlp_tokenize.py` and `test_nlp_variants.py` cover every character class,
digit, diacritic, ZWNJ mode, offset case, language family and acceptance pair.
Run:

```bash
.venv/bin/python -m pytest tests/unit -q
```

## Known limitations

- Per-character NFKC loses cross-character composition; this is harmless
  because combining marks are removed from the search form and the display form
  uses full-string NFC.
- Persian/Arabic short strings without distinctive cues can be ambiguous; the
  detector reports `unknown`/`mixed` rather than over-claiming.
- Light stemming is deliberately conservative and may miss some valid stems;
  M12 did not change the default, and the three FTS views remain stored so
  future evaluation can tune their weights.
