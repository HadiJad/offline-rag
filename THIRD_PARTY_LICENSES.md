# Third-party licenses

This project is MIT-licensed. Runtime components and model weights are not
vendored in git; the table below records the licenses that must be respected
when building an offline bundle. It is updated as components are integrated.

| Component | Version / file | License | Notes |
|---|---|---|---|
| Django | 5.2.x | BSD-3-Clause | Web framework |
| gunicorn | 27.0.1 | MIT | WSGI server (`gthread`) |
| WhiteNoise | 6.12.0 | MIT | Serves collected static files from gunicorn |
| Python | 3.10+ | PSF-2.0 | Runtime |
| SQLite | system | Public domain | Metadata store; FTS5 enabled |
| Tesseract OCR | 5.x | Apache-2.0 | OCR engine |
| tessdata_best (`fas`, `ara`, `eng`, `osd`) | pinned commit `e12c65a` | Apache-2.0 | Bundled/downloaded Tesseract data |
| PyMuPDF | 1.24+ | AGPL-3.0 (or commercial) | PDF parsing; see decision log |
| python-docx / python-pptx / openpyxl | current | MIT | Office formats |
| Pillow | current | HPND | Images |
| OpenCV (`opencv-python-headless`) | current | Apache-2.0 | OCR preprocessing |
| FAISS (`faiss-cpu`) | current | MIT | Vector index |
| BAAI/bge-m3 | model weights | MIT | Embeddings |
| BAAI/bge-reranker-v2-m3 | model weights | Apache-2.0 | Reranker |
| sentence-transformers | 6.3.x | Apache-2.0 | Optional embedding/reranker runtime |
| PyTorch | current CPU wheel | BSD-3-Clause | Optional ML runtime |
| Qwen2.5-3B/7B/14B-Instruct GGUF | Q4_K_M | Apache-2.0 | Default LLM profiles |
| llama-cpp-python | 0.3.x | MIT | LLM backend (bundles llama.cpp, MIT) |
| Vazirmatn font | latest | OFL-1.1 | Persian UI font |
| Noto Naskh Arabic | latest | OFL-1.1 | Arabic UI font |
| HTMX (if used) | current | BSD-2-Clause | Vendored frontend |
| Sample documents (`samples/`, `tests/eval/gold_set.json`) | repository | CC0-1.0 | Original demo/evaluation text; no third-party content |

**PyMuPDF licensing note:** PyMuPDF is AGPL-3.0. For an MIT project, either
comply with AGPL for the combined distribution or obtain a commercial license.
This is tracked in `docs/DECISIONS.md`; a pure-Python fallback is planned as an
optional extraction backend.
