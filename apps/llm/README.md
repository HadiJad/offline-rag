# Local LLM backend

`apps/llm` runs the language model in-process with
`llama-cpp-python` and a local GGUF file. No Ollama daemon, no HTTP model
server and no network access are involved. The QA layer (M9) depends only on
the backend-neutral `LLMBackend` interface, so a Hugging Face `transformers`
engine can be added later without changing prompts or verification.

## Modules

| Module | Responsibility |
|---|---|
| `base.py` | `LLMBackend`, `ChatMessage`, `GenerationOptions`, `CancellationToken`, `LLMStatus`, errors, token estimation, ChatML/plain renderers |
| `profiles.py` | `small/medium/large` resolution, local path validation, GGUF magic/version inspection, deterministic discovery |
| `llama_cpp_backend.py` | Lazy in-process GGUF loading, prompt/context accounting, streaming, cancellation, serialized generation |
| `registry.py` | Factory, process-wide cache with reload-on-setting-change, sanitized status snapshot |
| `management/commands/llm_status.py` | CLI readiness check (`--json`, `--profile`) without loading the model |

## Profiles and files

| Profile | Canonical file | Intended hardware |
|---|---|---|
| `small` | `qwen2.5-3b-instruct-q4_k_m.gguf` | ~4–8 GB RAM, CPU |
| `medium` | `qwen2.5-7b-instruct-q4_k_m.gguf` | ~12 GB RAM |
| `large` | `qwen2.5-14b-instruct-q4_k_m.gguf` | ~20 GB RAM / GPU |

Resolution order:

1. `LLM_MODEL_PATH_<PROFILE>` (e.g. `LLM_MODEL_PATH_MEDIUM`);
2. global `LLM_MODEL_PATH`;
3. `LLM_MODEL_DIR/<canonical name>`;
4. deterministic scan of `LLM_MODEL_DIR` for `.gguf` files containing the
   profile size token (`3b`/`7b`/`14b`), `instruct` or `chat`, preferring
   `q4_k_m`.

A URL or any string containing `://` is rejected. A candidate is accepted only
if it is a regular file of at least 1 KiB whose first four bytes are `GGUF`.
Split GGUF shards are not yet supported.

## Lifecycle

* `resolve_llm_backend()` validates configuration and returns a lazy backend;
  the GGUF is loaded on the first `generate()`.
* `get_llm_backend()` caches one backend per process. The cache key includes
  backend, profile, model path, context, threads, GPU layers, batch size and
  chat format; a change closes the old model and reloads.
* `reset_llm_backend()` closes and clears the cache (settings changes, tests,
  shutdown).
* `close()` releases the llama.cpp model; it is idempotent.

Loading is synchronous and can take seconds for a 7B model. The health endpoint
does **not** load it.

## Generation

`generate(messages, options=None, cancellation=None)` yields text deltas.

* Temperature defaults to `0.0`; `GenerationOptions` validates ranges.
* `LLM_CHAT_FORMAT=auto` (default) lets llama.cpp use the GGUF chat template via
  `create_chat_completion`. `chatml` and `plain` render deterministic prompts
  and use `create_completion` (useful for missing/broken templates and tests).
* A `CancellationToken` is checked between deltas; setting it stops the stream
  promptly while keeping already-emitted text. Generation is serialized with an
  `RLock` because one llama.cpp context is not thread-safe.
* Context accounting renders the prompt, tokenizes it with the model when
  loaded (heuristic otherwise, plus a template allowance in `auto` mode) and
  raises `LLMContextOverflowError` if `prompt + max_tokens` exceeds
  `LLM_CONTEXT_SIZE`. Evidence is never silently truncated here; M9 trims the
  retrieved context within the budget.
* Runtime errors are wrapped in `LLMError`; missing runtime/model raises
  `LLMUnavailableError` with an actionable message.

## GPU and CPU

CPU-only is the default (`LLM_GPU_LAYERS=0`). On a CUDA build set
`LLM_GPU_LAYERS` to the number of layers to offload (or a large value for all).
On Apple Silicon, llama.cpp uses Metal when built normally. GPU availability is
a property of the installed `llama-cpp-python` build; the app only passes layers.

## Readiness

`llm_status()` performs no import of `llama_cpp` beyond
`importlib.util.find_spec` and no model load. It reports:

* backend/profile and resolved model name/size;
* GGUF validity and reason if unusable;
* whether the runtime package is installed;
* context size, GPU layers and device.

`GET /health/` includes the sanitized form (no local path). CLI:

```bash
python manage.py llm_status
python manage.py llm_status --profile medium --json
```

Non-zero exit means generation is not possible; ingestion/retrieval still work.

## Offline guarantees

* The model path is always a local file; URLs are rejected.
* llama.cpp does not fetch tokenizers or metadata from the network.
* `HF_HUB_OFFLINE`, `TRANSFORMERS_OFFLINE` and telemetry switches are set at
  settings import before any ML import.
* Tests inject a fake runtime; they never import `llama_cpp` or download a model.

## Tests

`tests/unit/test_llm_base.py`, `test_llm_profiles.py`,
`test_llm_llamacpp.py` and `test_llm_registry.py` cover message/options
validation, templates, token estimation, profile resolution (canonical,
explicit, override, discovery, URL rejection, invalid magic), factory errors,
cache reload, status/health/CLI, streaming, ChatML/plain paths, temperature 0,
stop sequences, cancellation, context overflow, tokenizer accounting and runtime
failure wrapping.

## How to change

* **Model within a profile** — point `LLM_MODEL_PATH_<PROFILE>` at another local
  GGUF; no code change. Verify with `manage.py llm_status`.
* **Alternative runtime** — implement `LLMBackend` (`model_name`,
  `context_size`, `generate`) and return it from a new factory branch in
  `registry.py`; keep `get_llm_backend()` caching semantics.
* **Prompt format** — use `LLM_CHAT_FORMAT=chatml|plain`, or add a renderer in
  `base.py`; keep `format_prompt()` and `context_usage()` consistent.
* **Context policy** — M9 owns evidence trimming. Do not silently drop messages
  inside the backend; raise the explicit overflow error instead.
