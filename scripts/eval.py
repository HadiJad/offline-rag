#!/usr/bin/env python
"""Run the offline retrieval / grounded-QA evaluation harness.

The default run needs no model weights, network or documents: it builds a tiny
in-memory corpus from ``tests/eval/gold_set.json`` and measures retrieval,
refusal, exam-answer and citation/quote verification behaviour with deterministic
backends.  Use ``--embedding auto --reranker auto --llm auto`` on a host with the
real models to measure model-dependent quality.

Examples:

    .venv/bin/python scripts/eval.py
    .venv/bin/python scripts/eval.py --tune
    .venv/bin/python scripts/eval.py --embedding auto --reranker auto --llm auto
    .venv/bin/python scripts/eval.py --json data/eval-report.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Evaluate offline retrieval and grounded QA on the gold set.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--gold",
        default=str(ROOT / "tests" / "eval" / "gold_set.json"),
        help="Gold-set JSON file",
    )
    parser.add_argument(
        "--settings",
        default=os.environ.get("DJANGO_SETTINGS_MODULE", "config.settings.eval"),
        help="Django settings module (an isolated profile is recommended)",
    )
    parser.add_argument(
        "--embedding",
        choices=("hash", "auto", "none"),
        default="hash",
        help="Embedding backend: deterministic hash, local model, or lexical only",
    )
    parser.add_argument(
        "--reranker",
        choices=("heuristic", "auto", "none"),
        default="heuristic",
        help="Reranker backend",
    )
    parser.add_argument(
        "--llm",
        choices=("fake", "auto", "none"),
        default="fake",
        help="Oracle fake backend, the local GGUF, or skip pipeline generation",
    )
    parser.add_argument("--top-k", type=int, default=8, help="Answer context hits")
    parser.add_argument(
        "--hash-dimension", type=int, default=384, help="Hashing embedding size"
    )
    parser.add_argument(
        "--tune",
        action="store_true",
        help="Show the threshold sweep section and recommended values",
    )
    parser.add_argument(
        "--json", metavar="PATH", help="Write the full report as JSON ('-' = stdout)"
    )
    parser.add_argument(
        "--markdown", metavar="PATH", help="Write the Markdown report to a file"
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Exit non-zero when baseline quality gates fail",
    )
    parser.add_argument(
        "--no-migrate",
        action="store_true",
        help="Do not create the isolated database schema",
    )
    parser.add_argument(
        "--quiet", action="store_true", help="Do not print the Markdown report"
    )
    return parser.parse_args(argv)


def _baseline_checks(metrics: dict) -> list[tuple[str, bool, str]]:
    retrieval = metrics["retrieval"]
    unanswerable = metrics["unanswerable"]
    exam = metrics["exam"]
    pipeline = metrics["pipeline"]
    checks: list[tuple[str, bool, str]] = []
    if retrieval["count"]:
        checks.append(
            (
                "Recall@5 >= 0.80",
                retrieval["recall@5"] >= 0.80,
                f"{retrieval['recall@5']:.2%}",
            )
        )
        checks.append(
            (
                "Answerable sufficient >= 0.80",
                retrieval["sufficient_rate"] >= 0.80,
                f"{retrieval['sufficient_rate']:.2%}",
            )
        )
    if unanswerable["count"]:
        checks.append(
            (
                "Unanswerable refusal >= 0.90",
                unanswerable["refusal_rate"] >= 0.90,
                f"{unanswerable['refusal_rate']:.2%}",
            )
        )
    if exam["count"]:
        checks.append(
            (
                "Exam accuracy >= 0.80",
                exam["accuracy"] >= 0.80,
                f"{exam['accuracy']:.2%}",
            )
        )
    if pipeline["count"]:
        checks.append(
            (
                "Pipeline quote validity >= 0.95",
                pipeline["quote_rate"] >= 0.95,
                f"{pipeline['quote_rate']:.2%}",
            )
        )
        checks.append(
            (
                "Missing-evidence refusal >= 0.90",
                pipeline["missing_refusal_rate"] >= 0.90,
                f"{pipeline['missing_refusal_rate']:.2%}",
            )
        )
    return checks


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    os.environ["DJANGO_SETTINGS_MODULE"] = args.settings
    import django

    django.setup()

    from django.core.management import call_command

    from apps.evaluation.harness import EvaluationOptions, run_evaluation

    isolated = args.settings.endswith((".eval", ".test"))
    if not args.no_migrate:
        if isolated:
            call_command("migrate", verbosity=0, interactive=False)
        else:
            print(
                f"warning: {args.settings} is not an isolated evaluation profile; "
                "skipping automatic migrations. Run them yourself if needed.",
                file=sys.stderr,
            )

    try:
        report = run_evaluation(
            args.gold,
            options=EvaluationOptions(
                embedding=args.embedding,
                reranker=args.reranker,
                llm=args.llm,
                top_k=args.top_k,
                hash_dimension=args.hash_dimension,
                tune=args.tune,
            ),
        )
    except Exception as exc:  # noqa: BLE001 - one clear CLI failure line
        print(f"evaluation failed: {exc}", file=sys.stderr)
        return 2

    if not args.quiet and args.json != "-":
        print(report.render(), end="")
    if args.markdown:
        path = Path(args.markdown)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(report.render(), encoding="utf-8")
    if args.json:
        payload = json.dumps(report.as_dict(), ensure_ascii=False, indent=2)
        if args.json == "-":
            print(payload)
        else:
            path = Path(args.json)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(payload + "\n", encoding="utf-8")
            if not args.quiet:
                print(f"\nJSON report: {path}")

    if args.check:
        checks = _baseline_checks(report.metrics())
        failed = [name for name, ok, _ in checks if not ok]
        for name, ok, value in checks:
            print(f"[{'PASS' if ok else 'FAIL'}] {name} ({value})", file=sys.stderr)
        if failed:
            print(f"quality gates failed: {', '.join(failed)}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
