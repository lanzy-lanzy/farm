from datetime import timedelta

from django.db import migrations
from django.utils import timezone


def seed_status_examples(apps, schema_editor):
    database = schema_editor.connection.alias
    category, _ = apps.get_model("inventory", "InventoryCategory").objects.using(database).get_or_create(
        name="Demo Inventory", defaults={"description": "Sample records for checking inventory statuses."}
    )
    unit, _ = apps.get_model("inventory", "Unit").objects.using(database).get_or_create(
        name="Piece", defaults={"abbreviation": "pc"}
    )
    items = apps.get_model("inventory", "InventoryItem").objects.using(database)
    defaults = {
        "unit": unit, "quantity": 0, "cost_per_unit": 0, "is_active": True,
        "description": "Demo item for testing. No physical stock is associated with this record.",
    }
    items.get_or_create(
        category=category, name="[DEMO] Low-stock sample",
        defaults={**defaults, "reorder_level": 5},
    )
    items.get_or_create(
        category=category, name="[DEMO] Expired sample",
        defaults={**defaults, "reorder_level": 0, "expiration_date": timezone.localdate() - timedelta(days=1)},
    )


class Migration(migrations.Migration):
    dependencies = [
        ("inventory", "0003_protect_inventory_history"),
        ("dashboard", "0002_seed_farm_data"),
    ]

    operations = [migrations.RunPython(seed_status_examples, migrations.RunPython.noop)]
