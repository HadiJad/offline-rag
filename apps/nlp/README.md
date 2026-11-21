# `apps/nlp` — multilingual text primitives

See [`docs/en/nlp.md`](../../docs/en/nlp.md) for the full specification and
[`docs/fa/nlp.md`](../../docs/fa/nlp.md) for the Persian version.

Quick API:

```python
from apps.nlp import (
    normalize_display, normalize_search, make_text_forms,
    detect_language, tokenize_for_index, generate_query_variants,
)

forms = make_text_forms("كِتَابٌ می\u200cخواهم")
forms.display          # faithful display text
forms.search.text      # "کتاب میخواهم"
forms.strict.text      # "كتاب می\u200cخواهم"
forms.search.source_span(0, 4)  # map a match back to the original

detect_language("این یک متن فارسی است.").code  # "fa"
tokens = tokenize_for_index("کتابها")           # words/stems/ngrams
variants = generate_query_variants("می خواهم")   # weighted variants
```
