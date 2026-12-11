"""Seed the bundled Release 1 courses after the schema is created.

The ``seed_courses`` command remains the supported way to refresh content after
an author edits Markdown or YAML.  This data migration makes a fresh deployment
useful immediately after ``migrate`` without a separate step, exactly as the
intelligence catalogue is seeded by its own data migration.
"""

from django.db import migrations


def seed_content(apps, schema_editor):
    # Import the service lazily so migration state and the live model classes
    # stay in step; content file discovery uses settings.BASE_DIR.
    from learning.services.content import seed_courses

    seed_courses(verbosity=0)


def unseed_content(apps, schema_editor):
    # Content is the same data an author can re-seed at any time.  Deleting it
    # on a reverse migration would also delete learner progress, so the reverse
    # operation is intentionally a no-op.
    pass


class Migration(migrations.Migration):
    dependencies = [
        ("learning", "0001_initial"),
        ("intelligence", "0002_seed_reference_data"),
    ]

    operations = [
        migrations.RunPython(seed_content, unseed_content),
    ]