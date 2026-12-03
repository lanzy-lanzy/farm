from django.db import migrations


def reset_operational_data(apps, schema_editor):
    """Reset populated operational data on deploy so the user can add records manually.

    Preserves user accounts, farm profile, buyer/supplier contacts, and lookup
    tables (categories and units).
    """
    FeedingRecord = apps.get_model("feeding", "FeedingRecord")
    EggProduction = apps.get_model("eggs", "EggProduction")
    MedicineRecord = apps.get_model("medicine", "MedicineRecord")
    DeathRecord = apps.get_model("deaths", "DeathRecord")
    SalesRecord = apps.get_model("sales", "SalesRecord")
    OrderRequest = apps.get_model("buyers", "OrderRequest")
    DeliveryNotice = apps.get_model("suppliers", "DeliveryNotice")
    SupplyItem = apps.get_model("suppliers", "SupplyItem")
    InventoryTransaction = apps.get_model("inventory", "InventoryTransaction")
    InventoryItem = apps.get_model("inventory", "InventoryItem")
    InventoryCategory = apps.get_model("inventory", "InventoryCategory")
    Product = apps.get_model("sales", "Product")
    FlockBatch = apps.get_model("flocks", "FlockBatch")

    OrderRequest.objects.filter(sales_record__isnull=False).update(sales_record=None)
    DeliveryNotice.objects.filter(inventory_item__isnull=False).update(inventory_item=None)
    SupplyItem.objects.filter(inventory_item__isnull=False).update(inventory_item=None)

    FeedingRecord.objects.all().delete()
    EggProduction.objects.all().delete()
    MedicineRecord.objects.all().delete()
    DeathRecord.objects.all().delete()
    SalesRecord.objects.all().delete()
    InventoryTransaction.objects.all().delete()
    InventoryItem.objects.all().delete()
    Product.objects.all().delete()
    FlockBatch.objects.all().delete()
    InventoryCategory.objects.filter(name="Demo Inventory").delete()


class Migration(migrations.Migration):

    dependencies = [
        ("dashboard", "0003_rename_manila_egg_traders"),
        ("inventory", "0005_inventoryitem_flock_inventoryitem_product_and_more"),
        ("sales", "0006_reset_sales_records"),
        ("flocks", "0001_initial"),
        ("feeding", "0001_initial"),
        ("eggs", "0001_initial"),
        ("medicine", "0001_initial"),
        ("deaths", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(reset_operational_data, migrations.RunPython.noop),
    ]
