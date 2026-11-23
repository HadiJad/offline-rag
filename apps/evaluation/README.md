# Evaluation

This app is the offline quality harness for Milestone 12. It has no models and
no migrations.

- `datasets.py` loads and validates `tests/eval/gold_set.json` and builds a small
  indexed corpus from its blocks using the normal normalization and indexing
  path.
- `metrics.py` holds pure Recall@k/MRR/accuracy/threshold helpers.
- `harness.py` measures retrieval, refusal, exam-question accuracy and the
  grounded pipeline. Without model weights it uses the hashing embedding,
  heuristic reranker and an oracle LLM that only repeats gold evidence found in
  the supplied context.

Run it with:

```bash
.venv/bin/python scripts/eval.py --embedding hash --reranker heuristic --llm fake
```

See `docs/en/testing.md` for the metric definitions and the current baseline.
