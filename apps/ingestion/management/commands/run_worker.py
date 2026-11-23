"""Supervised ingestion worker.

Run with ``python manage.py run_worker``.  It is intentionally simple: SQLite is
the queue, exactly one worker is recommended, and SIGINT/SIGTERM stop it after
the current job finishes.  Startup recovers jobs whose worker disappeared.
"""

from __future__ import annotations

import signal
import threading

from django.core.management.base import BaseCommand, CommandError

from apps.ingestion.jobs import default_worker_id, worker_loop


class Command(BaseCommand):
    help = "Run the durable ingestion worker (extraction + chunking)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--once",
            action="store_true",
            help="Process at most one job, then exit (useful for tests).",
        )
        parser.add_argument(
            "--max-jobs",
            type=int,
            default=None,
            help="Stop after N jobs (default: run until stopped).",
        )
        parser.add_argument(
            "--poll-interval",
            type=float,
            default=None,
            help="Seconds to sleep when the queue is empty.",
        )
        parser.add_argument(
            "--worker-id",
            default=default_worker_id(),
            help="Identifier stored on claimed jobs.",
        )
        parser.add_argument(
            "--stale-seconds",
            type=int,
            default=None,
            help="Heartbeat age after which a running job is recovered.",
        )

    def handle(self, *args, **options):
        if options["max_jobs"] is not None and options["max_jobs"] < 0:
            raise CommandError("--max-jobs must be zero or positive")

        stop_event = threading.Event()

        def _stop(signum, frame):  # noqa: ARG001 - signal signature
            self.stdout.write(
                self.style.WARNING(f"Signal {signum} received; stopping after current job")
            )
            stop_event.set()

        previous_int = signal.signal(signal.SIGINT, _stop)
        previous_term = signal.signal(signal.SIGTERM, _stop)
        try:
            if options["stale_seconds"] is not None:
                from apps.ingestion.jobs import recover_stale_jobs

                for job in recover_stale_jobs(options["stale_seconds"]):
                    self.stdout.write(f"Recovered stale job {job.pk}")
            processed = worker_loop(
                worker_id=options["worker_id"],
                once=options["once"],
                max_jobs=options["max_jobs"],
                poll_interval=options["poll_interval"],
                stop_event=stop_event,
            )
            self.stdout.write(self.style.SUCCESS(f"Worker stopped after {processed} job(s)"))
        finally:
            signal.signal(signal.SIGINT, previous_int)
            signal.signal(signal.SIGTERM, previous_term)
