"""Report local GGUF model readiness without loading the model."""

from __future__ import annotations

import json

from django.core.management.base import BaseCommand, CommandError

from apps.llm.profiles import human_size
from apps.llm.registry import describe_status, llm_status


class Command(BaseCommand):
    help = (
        "Check the configured local LLM profile, file, GGUF header and runtime "
        "without loading the model. Exits non-zero when no model is usable."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--profile",
            choices=("small", "medium", "large"),
            help="Override LLM_PROFILE for this check.",
        )
        parser.add_argument(
            "--json",
            action="store_true",
            dest="as_json",
            help="Print a machine-readable status object.",
        )

    def handle(self, *args, **options):
        status = llm_status(profile=options.get("profile"))
        if options.get("as_json"):
            self.stdout.write(json.dumps(status.as_dict(), ensure_ascii=False))
        else:
            self.stdout.write(describe_status(status))
            if status.model_path:
                self.stdout.write(f"  file: {status.model_path}")
                if status.model_size_bytes:
                    self.stdout.write(f"  size: {human_size(status.model_size_bytes)}")
            if not status.available:
                self.stdout.write(
                    "  Fix: copy the GGUF under MODELS_DIR/llm (expected name "
                    "in docs/llm.md) or run scripts/download_models.sh."
                )
        if not status.available:
            raise CommandError("Local LLM is not ready")
