from django.core.management.base import BaseCommand, CommandError

from learning.services.content import ContentError, content_root, seed_courses


class Command(BaseCommand):
    help = "Load Markdown/YAML course content from learning/content into the database."

    def add_arguments(self, parser):
        parser.add_argument(
            "--path",
            default="",
            help="Alternative content directory (defaults to learning/content).",
        )
        parser.add_argument(
            "--prune",
            action="store_true",
            help="Delete courses, modules and lessons whose source files no longer exist.",
        )
        parser.add_argument(
            "--quiet",
            action="store_true",
            help="Only print errors, not the summary.",
        )

    def handle(self, *args, **options):
        root = options["path"] or content_root()
        try:
            stats = seed_courses(
                root,
                verbosity=0 if options["quiet"] else 1,
                prune=options["prune"],
                stdout=self.stdout,
            )
        except ContentError as exc:
            raise CommandError(str(exc)) from exc
        if options["quiet"]:
            self.stdout.write(self.style.SUCCESS(
                f"Seed complete: {stats['courses']} course(s), {stats['lessons']} lesson(s)."
            ))