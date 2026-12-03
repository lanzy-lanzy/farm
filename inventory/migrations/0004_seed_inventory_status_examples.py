from datetime import timedelta

from django.db import migrations
from django.utils import timezone


def seed_status_examples(apps, schema_editor):
    # Demo inventory items intentionally disabled; users add inventory manually.
    pass


class Migration(migrations.Migration):
    dependencies = [
        ("inventory", "0003_protect_inventory_history"),
        ("dashboard", "0002_seed_farm_data"),
    ]

    operations = [migrations.RunPython(seed_status_examples, migrations.RunPython.noop)]
