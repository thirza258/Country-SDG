from django.core.management.base import BaseCommand, CommandError

from intelligence.ingestion import run_ingestion
from intelligence.models import DataSource


class Command(BaseCommand):
    help = ("Refresh one registered source, or every enabled source independently. "
            "A failure in one source does not stop the others.")

    def add_arguments(self, parser):
        parser.add_argument("source", nargs="?", help="Source key, for example world_bank or un_sdg.")
        parser.add_argument("--indicator", action="append", default=[], help="Limit to an indicator code (repeatable).")
        parser.add_argument("--country", action="append", default=[], help="Limit to an ISO3 code (repeatable).")
        parser.add_argument("--all", action="store_true", help="Run every enabled source with an adapter.")
        parser.add_argument("--force", action="store_true", help="Ignore the open circuit breaker.")
        parser.add_argument("--triggered-by", default="command", help="Audit label for the ingestion run.")

    def handle(self, *args, **options):
        if options["all"]:
            if options["source"]:
                raise CommandError("Pass either a source key or --all, not both.")
            sources = list(DataSource.objects.filter(enabled=True).exclude(adapter_key="").order_by("priority"))
        else:
            if not options["source"]:
                raise CommandError("Pass a source key or --all.")
            sources = list(DataSource.objects.filter(key=options["source"]))
            if not sources:
                raise CommandError(f"No registered source with key {options['source']!r}.")

        failures = 0
        for source in sources:
            self.stdout.write(f"Refreshing {source.key} ({source.organization})...")
            run = run_ingestion(
                source.key,
                indicators=options["indicator"] or None,
                countries=options["country"] or None,
                triggered_by=options["triggered_by"],
                force=options["force"],
            )
            line = (f"  {run.status}: {run.records_imported:,} imported, "
                    f"{run.records_skipped:,} skipped, {run.records_rejected:,} rejected")
            if run.status == "failed":
                failures += 1
                self.stderr.write(self.style.ERROR(line))
                if run.error_details:
                    self.stderr.write(f"  {run.error_details[:500]}")
            elif run.status == "skipped":
                self.stdout.write(self.style.WARNING(line))
                if run.error_details:
                    self.stdout.write(f"  {run.error_details}")
            else:
                self.stdout.write(self.style.SUCCESS(line))

        if failures:
            raise CommandError(f"{failures} source refresh(es) failed; existing observations were retained.")