# Local LLM

The project runs a multilingual instruct model **in-process** through
`llama-cpp-python` and a local GGUF file. There is no Ollama, no model server
and no network call. CPU-only is supported; GPU offload is configured by layer
count when the installed runtime supports it.

The QA layer talks to `apps.llm.base.LLMBackend`, not to llama.cpp directly, so
an alternative runtime (for example Hugging Face `transformers`) can be added
without changing prompts, retrieval or verification.

## Why Qwen2.5 GGUF

| Profile | Model | Quantisation | Approx. size | Licence |
|---|---|---|---|---|
| `small` | Qwen2.5-3B-Instruct | Q4_K_M | 2.0 GiB | Apache-2.0 |
| `medium` | Qwen2.5-7B-Instruct | Q4_K_M | 4.5 GiB | Apache-2.0 |
| `large` | Qwen2.5-14B-Instruct | Q4_K_M | 8.6 GiB | Apache-2.0 |

Qwen2.5-Instruct has strong Persian/Arabic/English coverage for its size,
permissive licensing, official GGUF releases and a ChatML template that
llama.cpp handles reliably. The profiles are configuration, not code:
`LLM_PROFILE=small|medium|large` plus optional per-profile file paths. Real-weight
quality/throughput numbers still require the downloaded GGUFs; `scripts/eval.py
--llm auto` is the measurement path, and if a better local model wins, only the
registry defaults change. See `DECISIONS.md` D-015.

## Architecture

```mermaid
flowchart LR
    QA[apps.qa answer pipeline] --> API[LLMBackend.generate]
    API --> REG[registry: cache + profile resolution]
    REG --> RES[profiles.resolve_model_file]
    RES --> FS[(models/llm/*.gguf)]
    API --> CPP[llama-cpp-python in-process]
    CPP --> FS
    QA --> CAN[CancellationToken]
    CAN -. checked between deltas .-> CPP
    HEALTH[/health/ + llm_status] --> REG
```

## Module map

| Module | Purpose |
|---|---|
| `apps/llm/base.py` | Interface, messages, generation options, cancellation, status, errors, token estimates, ChatML/plain templates |
| `apps/llm/profiles.py` | Profile→file resolution, local-path validation, GGUF header inspection, human-readable sizes |
| `apps/llm/llama_cpp_backend.py` | Lazy model load, context check, streaming, cancellation, serialized generation |
| `apps/llm/registry.py` | Factory, process-wide cache, status/public status, reset |
| `apps/llm/management/commands/llm_status.py` | Readiness CLI without loading the model |

A short module README is at `apps/llm/README.md`.

## Data contracts

```python
ChatMessage(role="system" | "user" | "assistant", content=str)

GenerationOptions(
    max_tokens=768,
    temperature=0.0,
    top_p=0.95,
    repeat_penalty=1.05,
    stop=("<|im_end|>",),
    seed=-1,
)

LLMBackend.generate(messages, options=None, cancellation=None) -> Iterator[str]
LLMBackend.generate_text(...) -> str          # convenience
LLMBackend.count_tokens(text) -> int          # exact after load, estimate before
LLMBackend.close() -> None
```

`GenerationOptions` is validated on construction (temperature 0–2, top-p in
(0, 1], repeat penalty 1–2, at least one output token). `ChatMessage` rejects
unknown roles; empty conversations are rejected.

### Cancellation

```python
token = CancellationToken()
answer = backend.generate(messages, cancellation=token)
next(answer)          # first delta
token.cancel()        # UI stop button
list(answer)          # stops promptly; no further deltas
```

The token is thread-safe. The backend checks it before loading a pre-cancelled
request, before generation and between every delta. Partial text already emitted
is kept so the UI can show what was generated.

## Model resolution

```text
LLM_MODEL_PATH_<PROFILE>   (e.g. LLM_MODEL_PATH_MEDIUM)
  → LLM_MODEL_PATH
  → LLM_MODEL_DIR/<canonical filename>
  → deterministic scan: *.gguf with profile size token, instruct/chat, q4_k_m preferred
```

A candidate must be a regular local file, at least 1 KiB, beginning with the
`GGUF` magic bytes; the GGUF version is reported. URLs and strings containing
`://` are rejected. Split shard sets are not yet supported.

Canonical filenames live in `models/README.md`; `models/` is gitignored.
`scripts/download_models.sh` fetches and checksums them. For a manual
air-gapped copy, run `python manage.py llm_status` to verify the header/size.

## Lifecycle and caching

Loading a 3B–14B GGUF per request is impossible. `get_llm_backend()` caches one
backend per process with a key that includes backend, profile, model path,
context, threads, GPU layers, batch size and chat format. If any key component
changes, the old model is closed and a new lazy backend is returned.
`reset_llm_backend()` is exposed for settings changes, tests and shutdown.
The web app, ingestion and retrieval never load the model implicitly.

`llm_status()` and `/health/` never load the model. They check
`importlib.util.find_spec("llama_cpp")` and the local file only, so a missing
model does not stall the landing page.

## Prompt formats

| `LLM_CHAT_FORMAT` | Behaviour |
|---|---|
| `auto` (default) | `create_chat_completion`; llama.cpp uses the template embedded in the GGUF |
| `chatml` | Deterministic ChatML (`<|im_start|>role … <|im_end|>`) via `create_completion` |
| `plain` | `SYSTEM:`/`USER:`/`ASSISTANT:` labels via `create_completion` |

`format_prompt()` is public for logging/tests and is used for context
accounting. In `auto` mode a small template allowance is added because the
exact GGUF template is rendered inside llama.cpp.

## Context accounting

Before generation the backend renders the prompt and counts tokens:

* after load, with `llama.tokenize` (exact);
* before load, the deterministic heuristic (words ÷ 1.35 or characters ÷ 3,
  whichever is larger) plus a template allowance in `auto` mode.

If `prompt_tokens + max_tokens > LLM_CONTEXT_SIZE`, generation raises
`LLMContextOverflowError` with needed/available counts. The backend never
silently truncates evidence; M9 trims retrieved context and conversation
history against this budget before calling the model.

## Generation policy

* Temperature defaults to `0.0`, as required for grounded answering.
* `max_tokens` (default 768) leaves room for citations/quotes in the answer.
* Stop sequences default to `<|im_end|>`; `plain`/`chatml` users can add EOS
  marks through `LLM_STOP_SEQUENCES` (comma-separated).
* One generation at a time per process (`RLock`); llama.cpp contexts are not
  thread-safe.
* Runtime exceptions are wrapped as `LLMError`; unloadable model/runtime as
  `LLMUnavailableError`.
* No retries or hidden fallback model. M9 decides whether to regenerate with a
  stricter prompt or refuse.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `LLM_PROFILE` | `small` | `small`, `medium`, `large` |
| `LLM_BACKEND` | `llama_cpp` | Backend id (`disabled` is also accepted by status/factory) |
| `LLM_MODEL_DIR` | `./models/llm` | Directory searched for profile GGUFs |
| `LLM_MODEL_PATH` | empty | Global local file override |
| `LLM_MODEL_PATH_SMALL` / `_MEDIUM` / `_LARGE` | empty | Per-profile override (highest priority) |
| `LLM_CONTEXT_SIZE` | `4096` | Context window in tokens |
| `LLM_THREADS` | half the CPUs | CPU threads |
| `LLM_TEMPERATURE` | `0.0` | Sampling temperature |
| `LLM_TOP_P` | `0.95` | Nucleus sampling |
| `LLM_REPEAT_PENALTY` | `1.05` | Repetition penalty |
| `LLM_MAX_TOKENS` | `768` | Default answer budget |
| `LLM_SEED` | `-1` | Deterministic seed; `-1` = runtime default |
| `LLM_GPU_LAYERS` | `0` | Layers offloaded to GPU; 0 = CPU |
| `LLM_BATCH_SIZE` | `512` | llama.cpp prompt batch |
| `LLM_CHAT_FORMAT` | `auto` | `auto`, `chatml`, `plain` |
| `LLM_STOP_SEQUENCES` | `<|im_end|>` | Comma-separated stop strings |
| `LLM_VERBOSE` | `0` | llama.cpp native logging |

## Readiness and troubleshooting

```bash
python manage.py llm_status
python manage.py llm_status --profile medium --json
curl -s http://127.0.0.1:8000/health/ | python -m json.tool
```

Common status reasons:

| Reason | Fix |
|---|---|
| `llama-cpp-python is not installed` | `pip install -r requirements-llm.txt` (built for this Python/OS) |
| `Model file not found` / `No GGUF model` | copy the file to `models/llm/` with the canonical name or set `LLM_MODEL_PATH` |
| `does not start with the GGUF magic header` | corrupted or non-GGUF file; re-copy and verify size |
| `Unsupported LLM backend` | set `LLM_BACKEND=llama_cpp` |
| `backend is disabled` | remove `LLM_BACKEND=disabled` |
| context overflow at query time | reduce retrieved context/conversation history or raise `LLM_CONTEXT_SIZE` |
| `Illegal instruction` while loading | the wheel targets newer CPU instructions; build with `GGML_NATIVE=OFF` and `GGML_AVX2=OFF` (see below) |

Loading failures after a valid status usually mean an incompatible wheel, a
corrupt file or insufficient RAM. Try the `small` profile and fewer threads.
On memory pressure reduce `LLM_CONTEXT_SIZE` and `LLM_BATCH_SIZE`.

### CPUs without AVX2/FMA/F16C/BMI2

The prebuilt CPU wheel may crash with `Illegal instruction` on older x86-64
processors (for example Sandy Bridge). Build a portable wheel against the
lowest instruction set you need:

```bash
CMAKE_ARGS="-DGGML_NATIVE=OFF -DGGML_AVX=ON -DGGML_AVX2=OFF \
  -DGGML_FMA=OFF -DGGML_F16C=OFF -DGGML_BMI2=OFF" \
  pip install --no-binary llama-cpp-python llama-cpp-python==0.3.38
```

The build needs a C++ toolchain and several minutes; keep
`CMAKE_BUILD_PARALLEL_LEVEL` low on memory-constrained hosts. A GGUF smaller
than the profile default (for example a 1.5B Q4_K_M file) works by pointing
`LLM_MODEL_PATH` at it; the profile selects settings, not the file name.

## Tests

```bash
.venv/bin/python -m pytest tests/unit/test_llm_*.py -q
```

No test imports `llama_cpp` or needs a model. A fake factory receives exactly
the kwargs the real runtime would, so context/thread/GPU settings and model
paths are verified. Tests cover profiles, URL rejection, invalid GGUF headers,
streaming, ChatML/plain prompts, cancellation, context overflow, tokenizer
accounting, runtime failure wrapping, cached reload, status/health/CLI and
disabled/unsupported backends.

## How to change

* **Different model** — copy a GGUF and set `LLM_MODEL_PATH_<PROFILE>`. Keep the
  answer policy and tests; rerun `llm_status`.
* **New runtime** — implement `LLMBackend` and add a factory branch. Do not
  bypass `GenerationOptions` validation, cancellation or context accounting.
* **Hardware tuning** — `LLM_GPU_LAYERS`, `LLM_THREADS`, `LLM_BATCH_SIZE`.
* **Add a template** — extend `LLM_CHAT_FORMAT` and `format_prompt()` with a
  deterministic renderer; cover it with a unit test.
* **Longer conversations** — M9 must allocate the shared context between
  system prompt, evidence and history; the backend only enforces the hard limit.
