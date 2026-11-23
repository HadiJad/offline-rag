"""Evaluation harness for offline retrieval and grounded-QA quality.

The package is importable without model weights.  ``scripts/eval.py`` is the
command-line entry point; the modules here stay pure enough to unit test:

* :mod:`apps.evaluation.datasets` loads and validates the gold set and builds an
  isolated, indexed corpus from it;
* :mod:`apps.evaluation.metrics` contains dependency-free Recall@k/MRR and
  threshold-selection helpers;
* :mod:`apps.evaluation.harness` runs retrieval, refusal, exam and grounded
  pipeline measurements and returns a structured report.
"""
