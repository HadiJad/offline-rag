# Sample documents

Small, original, **CC0 / public-domain** documents for demos, manual testing and
screenshots. Upload them from the web UI or use them to sanity-check extraction,
OCR and the exam-question pipeline.

| File | Language | Contents |
|---|---|---|
| [`fa/iran.txt`](fa/iran.txt) | Persian | Geography and culture notes with ZWNJ and Persian digits, plus a four-question bank |
| [`ar/water.txt`](ar/water.txt) | Arabic (with harakat) | Three states of water and freezing/boiling points, plus a multiple-choice question |
| [`en/silk-road.txt`](en/silk-road.txt) | English | Short Silk Road history note with a multiple-choice and a true/false question |
| [`mixed/cache.txt`](mixed/cache.txt) | Mixed fa/en | HTTP caching and offline notes in mixed Persian/English text |

Every file is plain UTF-8 text so it exercises the text extractor, normalization
and question-aware chunking without needing external assets. OCR is *not*
exercised by these files; add a local scanned PDF or image for that.

## License

All files in this directory are released under **CC0 1.0 Universal**
(public-domain dedication). They contain no personal or third-party content and
may be copied, modified and redistributed freely. They are also the source
material for `tests/eval/gold_set.json`.

## Demo questions

See [`sample-questions.md`](sample-questions.md).
