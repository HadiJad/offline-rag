# Local model files

This directory is gitignored. Nothing here is downloaded at runtime.

## LLM profiles (GGUF, `models/llm/`)

| Profile | Canonical filename | Approx. Q4_K_M size | Licence |
|---|---|---|---|
| `small` | `qwen2.5-3b-instruct-q4_k_m.gguf` | ~2.0 GiB | Apache-2.0 |
| `medium` | `qwen2.5-7b-instruct-q4_k_m.gguf` | ~4.5 GiB | Apache-2.0 |
| `large` | `qwen2.5-14b-instruct-q4_k_m.gguf` | ~8.6 GiB | Apache-2.0 |

Source: the official `Qwen/Qwen2.5-3B-Instruct-GGUF` repository for `small`;
`medium` and `large` use bartowski's single-file Q4_K_M conversions of the same
Apache-2.0 Qwen2.5-Instruct weights because the official 7B/14B repos ship split
shards, which the loader does not support yet. A file with a different but
recognizable name (contains the profile size, `instruct`/`chat` and preferably
`q4_k_m`) is discovered deterministically; an explicit path in `LLM_MODEL_PATH`
or `LLM_MODEL_PATH_<PROFILE>` always wins. URLs are rejected.

Verify a file without loading it:

```bash
python manage.py llm_status --json
python manage.py llm_status --profile medium
```

The check validates existence, size and the `GGUF` magic header. Pinned URLs,
sizes and SHA-256 values live in `scripts/models.lock`;
`scripts/download_models.sh` verifies them after every download, and
`scripts/download_models.sh --verify-only` re-checks an existing tree.

### Low-RAM override

A host with less than ~4 GiB of RAM can use a smaller local GGUF, for example a
Qwen2.5-1.5B-Instruct Q4_K_M file (Apache-2.0). Place it anywhere local and point
`LLM_MODEL_PATH` at it; the selected profile still supplies context, thread and
token limits. The file is not in `models.lock` because it is an operator-supplied
override, and it must be copied offline like any other model. Readiness and
`/health/` always report the exact file that will be loaded.

## Tesseract data (`models/tessdata/`)

`scripts/download_models.sh --tessdata` installs `fas`, `ara`, `eng` and `osd`
from `tessdata_best`. When the directory is present, `scripts/run.sh` exports it
as `TESSDATA_PREFIX`; the Tesseract binary itself is a system dependency.

## Embeddings / reranker (`models/`)

| Directory | Model | Licence |
|---|---|---|
| `bge-m3/` | BAAI/bge-m3 sentence-transformers directory | MIT |
| `bge-reranker-v2-m3/` | BAAI/bge-reranker-v2-m3 | Apache-2.0 |

These are optional: without them the app runs explicitly lexical-only. See
`docs/en/retrieval.md` for rebuilding the FAISS index after changing a model.
