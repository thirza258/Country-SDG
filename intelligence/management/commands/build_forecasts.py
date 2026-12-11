from django.core.management.base import BaseCommand

from intelligence.models import Country, Indicator
from intelligence.services import catalog, progress


class Command(BaseCommand):
    help = ("Build transparent linear-trend forecasts for tracker indicators and store them "
            "as Forecast rows. Projections remain separate from observations.")

    def add_arguments(self, parser):
        parser.add_argument("--indicator", action="append", default=[], help="Limit to an indicator code.")
        parser.add_argument("--country", action="append", default=[], help="Limit to an ISO3 code.")
        parser.add_argument("--target-year", type=int, default=2030)
        parser.add_argument("--force", action="store_true", help="Rebuild even if stored forecasts exist.")

    def handle(self, *args, **options):
        indicators = progress.tracker_indicators()
        if options["indicator"]:
            wanted = set(options["indicator"])
            indicators = [indicator for indicator in indicators if indicator.code in wanted]
        countries = list(Country.objects.all())
        if options["country"]:
            wanted = {code.upper() for code in options["country"]}
            countries = [country for country in countries if country.iso3 in wanted]
        if not options["force"]:
            # The updater is idempotent, so --force is advisory rather than a
            # destructive switch.
            pass
        created = progress.persistence_rows(
            indicators=indicators,
            countries=countries,
            target_year=options["target_year"],
        )
        self.stdout.write(self.style.SUCCESS(
            f"Stored or updated {created:,} forecast rows for {len(indicators)} indicators "
            f"and {len(countries)} countries (target year {options['target_year']})."
        ))