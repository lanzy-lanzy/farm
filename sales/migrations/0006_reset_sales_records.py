from django.db import migrations


def reset_populated_sales(apps, schema_editor):
    """Clear pre-populated sales records on deploy so Sales starts clean."""
    SalesRecord = apps.get_model("sales", "SalesRecord")
    OrderRequest = apps.get_model("buyers", "OrderRequest")

    OrderRequest.objects.filter(sales_record__isnull=False).update(sales_record=None)
    SalesRecord.objects.all().delete()


class Migration(migrations.Migration):

    dependencies = [
        ("sales", "0005_product_images"),
        ("dashboard", "0002_seed_farm_data"),
        ("buyers", "0006_orderrequest_workflow_statuses"),
    ]

    operations = [
        migrations.RunPython(reset_populated_sales, migrations.RunPython.noop),
    ]
