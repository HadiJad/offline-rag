# Local model files

This directory is gitignored. Nothing here is downloaded at runtime.

## LLM profiles (GGUF, `models/llm/`)

| Profile | Canonical filename | Approx. Q4_K_M size | Licence |
|---|---|---|---|
| `small` | `qwen2.5-3b-instruct-q4_k_m.gguf` | ~2.0 GiB | Apache-2.0 |
| `medium` | `qwen2.5-7b-instruct-q4_k_m.gguf` | ~4.5 GiB | Apache-2.0 |
| `large` | `qwen2.5-14b-instruct-q4_k_m.gguf` | ~8.6 GiB | Apache-2.0 |

Source: the official `Qwen/Qwen2.5-*-Instruct-GGUF` repositories. A file with a
different but recognizable name (contains the profile size, `instruct`/`chat`
and preferably `q4_k_m`) is discovered deterministically; an explicit path in
`LLM_MODEL_PATH` or `LLM_MODEL_PATH_<PROFILE>` always wins. URLs are rejected.

Verify a file without loading it:

```bash
python manage.py llm_status --json
python manage.py llm_status --profile medium
```

The check validates existence, size and the `GGUF` magic header. Checksums are
recorded in `models/checksums.sha256` by `scripts/download_models.sh` (M11);
verify a manually copied file with:

```bash
sha256sum models/llm/*.gguf
```

## Embeddings / reranker (`models/`)

| Directory | Model | Licence |
|---|---|---|
| `bge-m3/` | BAAI/bge-m3 sentence-transformers directory | MIT |
| `bge-reranker-v2-m3/` | BAAI/bge-reranker-v2-m3 | Apache-2.0 |

These are optional: without them the app runs explicitly lexical-only. See
`docs/en/retrieval.md` for rebuilding the FAISS index after changing a model.
