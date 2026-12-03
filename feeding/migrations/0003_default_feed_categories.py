from django.db import migrations


def seed_default_feed_categories(apps, schema_editor):
    FeedCategory = apps.get_model("feeding", "FeedCategory")
    for name, desc in [
        ("Chick Starter", "High-protein starter crumbs for chicks"),
        ("Grower Mash / Pellets", "Balanced grower feeds for pullets and broilers"),
        ("Layer Mash", "Calcium-rich mash for laying hens"),
        ("Finisher Feeds", "Finishing ration for market-ready broilers"),
        ("Pre-Lay / Booster", "Transition and booster feed supplements"),
    ]:
        FeedCategory.objects.get_or_create(name=name, defaults={"description": desc})


class Migration(migrations.Migration):
    dependencies = [("feeding", "0002_feedcategory_feedingrecord_feed_category")]
    operations = [migrations.RunPython(seed_default_feed_categories, migrations.RunPython.noop)]
