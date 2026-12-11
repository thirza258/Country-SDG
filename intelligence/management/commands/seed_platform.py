from django.core.management.base import BaseCommand

from intelligence.seeding import seed_all


class Command(BaseCommand):
    help = "Load the bundled official snapshots into the normalised database."

    def add_arguments(self, parser):
        parser.add_argument("--quiet", action="store_true", help="Only print the summary.")

    def handle(self, *args, **options):
        stats = seed_all(verbosity=0 if options["quiet"] else 1)
        self.stdout.write(self.style.SUCCESS(
            "Seeded {sources} sources, {countries} countries, {goals} goals, "
            "{targets} targets, {indicators} indicators; {imported:,} observations "
            "({skipped:,} skipped, {rejected:,} rejected).".format(**stats)
        ))