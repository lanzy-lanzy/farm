from django.db import migrations


def seed_default_flock_categories(apps, schema_editor):
    FlockCategory = apps.get_model("flocks", "FlockCategory")
    for name, desc in [
        ("Layer", "Egg-laying hen batches"),
        ("Broiler", "Meat-type chicken batches"),
        ("Pullet / Grower", "Developing young hens"),
        ("Day-Old Chicks", "Newly hatched starter chicks"),
        ("Native / Free-Range", "Native or free-range poultry"),
    ]:
        FlockCategory.objects.get_or_create(name=name, defaults={"description": desc})


class Migration(migrations.Migration):
    dependencies = [("flocks", "0002_flockcategory_flockbatch_category")]
    operations = [migrations.RunPython(seed_default_flock_categories, migrations.RunPython.noop)]
