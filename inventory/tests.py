from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import InventoryItem, InventoryCategory, Unit, InventoryTransaction

User = get_user_model()


class InventoryModelTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="admin", password="admin123", role="admin")
        self.category = InventoryCategory.objects.create(name="Feed")
        self.unit = Unit.objects.create(name="Test Kilogram", abbreviation="kg")
        self.item = InventoryItem.objects.create(
            category=self.category,
            name="Chicken Feed",
            quantity=50,
            unit=self.unit,
            reorder_level=20,
            cost_per_unit=10,
            created_by=self.user,
        )

    def test_item_creation(self):
        self.assertTrue(InventoryItem.objects.filter(category=self.category, name="Chicken Feed").exists())

    def test_low_stock(self):
        self.assertFalse(self.item.is_low_stock())
        self.item.quantity = 10
        self.assertTrue(self.item.is_low_stock())

    def test_not_expired(self):
        self.assertFalse(self.item.is_expired())

    def test_expired(self):
        self.item.expiration_date = timezone.now().date() - timezone.timedelta(days=1)
        self.assertTrue(self.item.is_expired())

    def test_str_representation(self):
        self.assertEqual(str(self.item), "Chicken Feed (50 kg)")

    def test_stock_in_transaction(self):
        InventoryTransaction.objects.create(
            item=self.item,
            transaction_type="in",
            quantity=30,
            created_by=self.user,
        )
        self.item.refresh_from_db()
        self.assertEqual(self.item.quantity, 80)

    def test_stock_out_transaction(self):
        InventoryTransaction.objects.create(
            item=self.item,
            transaction_type="out",
            quantity=10,
            created_by=self.user,
        )
        self.item.refresh_from_db()
        self.assertEqual(self.item.quantity, 40)


class InventoryViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="admin", password="admin123", role="admin")
        self.client.force_login(self.user)
        self.category = InventoryCategory.objects.create(name="Feed")
        self.unit = Unit.objects.create(name="Test Kilogram", abbreviation="kg")
        self.item = InventoryItem.objects.create(
            category=self.category,
            name="Chicken Feed",
            quantity=50,
            unit=self.unit,
            reorder_level=20,
            cost_per_unit=10,
            created_by=self.user,
        )

    def test_inventory_list_view(self):
        response = self.client.get(reverse("inventory:inventory_list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Chicken Feed")

    def test_item_crud_works_from_pages_and_modal(self):
        create_url = reverse("inventory:inventory_create")
        list_url = reverse("inventory:inventory_list")
        payload = {
            "name": "Starter feed", "category": self.category.pk, "unit": self.unit.pk,
            "quantity": "12.5", "cost_per_unit": "50", "reorder_level": "4",
            "date_purchased": "2026-12-01",
        }
        page = self.client.get(create_url)
        self.assertContains(page, '<select name="category"', html=False)
        invalid = self.client.post(create_url, {**payload, "quantity": "-1"}, HTTP_HX_REQUEST="true")
        self.assertContains(invalid, "Ensure this value is greater than or equal to 0.")
        self.assertContains(invalid, 'value="2026-12-01"')
        saved = self.client.post(create_url, payload, HTTP_HX_REQUEST="true")
        self.assertEqual(saved.headers["HX-Redirect"], list_url)
        item = InventoryItem.objects.get(name="Starter feed")
        self.assertContains(self.client.get(reverse("inventory:inventory_detail", args=[item.pk])), item.name)

        edit_url = reverse("inventory:inventory_update", args=[item.pk])
        self.assertContains(self.client.get(edit_url), "Record a stock movement")
        response = self.client.post(edit_url, {**payload, "name": "Grower feed", "quantity": "99"})
        self.assertRedirects(response, list_url)
        item.refresh_from_db()
        self.assertEqual(item.name, "Grower feed")
        self.assertEqual(str(item.quantity), "12.50")

        delete_url = reverse("inventory:inventory_delete", args=[item.pk])
        self.assertContains(self.client.get(delete_url), "Grower feed")
        self.assertRedirects(self.client.post(delete_url), list_url)
        self.assertFalse(InventoryItem.objects.filter(pk=item.pk).exists())

    def test_stock_movements_keep_history_and_cannot_target_another_item(self):
        other = InventoryItem.objects.create(category=self.category, unit=self.unit, name="Other feed")
        url = reverse("inventory:transaction_create_item", args=[self.item.pk])
        self.assertContains(self.client.get(url), "new on-hand quantity")
        for quantity in ("", "51"):
            response = self.client.post(url, {"transaction_type": "out", "quantity": quantity})
            self.assertTrue(response.context["form"].errors["quantity"])
        self.assertFalse(self.item.transactions.exists())

        response = self.client.post(url, {
            "item": other.pk, "transaction_type": "out", "quantity": "35", "reference": "Feed issue",
        }, follow=True)
        self.assertContains(response, "Feed issue")
        self.assertContains(response, "Stock Out")
        self.item.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual(self.item.quantity, 15)
        self.assertEqual(other.quantity, 0)
        delete_url = reverse("inventory:inventory_delete", args=[self.item.pk])
        self.assertContains(self.client.post(delete_url), "has stock movement history")
        self.assertEqual(self.item.transactions.count(), 1)
        self.assertTrue(self.user.notifications.filter(notification_type="low_stock").exists())

    def test_can_manage_lookups_and_cannot_delete_ones_in_use(self):
        for kind, used, model, field in (
            ("category", self.category, InventoryCategory, "description"),
            ("unit", self.unit, Unit, "abbreviation"),
        ):
            with self.subTest(kind=kind):
                list_url = reverse(f"inventory:{kind}_list")
                create_url = reverse(f"inventory:{kind}_create")
                self.assertContains(self.client.get(list_url), used.name)
                self.assertContains(self.client.get(create_url), field)
                self.assertRedirects(self.client.post(create_url, {"name": "Spare", field: "abc"}), list_url)
                lookup = model.objects.get(name="Spare")
                edit_url = reverse(f"inventory:{kind}_update", args=[lookup.pk])
                self.assertRedirects(self.client.post(edit_url, {"name": "Spare", field: "xyz"}), list_url)
                lookup.refresh_from_db()
                self.assertEqual(getattr(lookup, field), "xyz")
                delete_url = reverse(f"inventory:{kind}_delete", args=[lookup.pk])
                self.assertRedirects(self.client.post(delete_url), list_url)
                self.assertFalse(model.objects.filter(pk=lookup.pk).exists())
                blocked_url = reverse(f"inventory:{kind}_delete", args=[used.pk])
                self.assertContains(self.client.post(blocked_url), "is in use and cannot be deleted")

    def test_invalid_category_does_not_break_list_or_print(self):
        for route in ("inventory_list", "inventory_print"):
            for category in ("invalid", "999999999999999999999999"):
                response = self.client.get(reverse(f"inventory:{route}"), {"category": category})
                self.assertContains(response, "Chicken Feed")

    def test_add_item_with_blank_optional_numbers_uses_model_defaults(self):
        response = self.client.post(reverse("inventory:inventory_create"), {
            "name": "New supply", "category": self.category.pk, "unit": self.unit.pk,
            "quantity": "", "cost_per_unit": "", "reorder_level": "",
        })
        self.assertRedirects(response, reverse("inventory:inventory_list"))
        item = InventoryItem.objects.get(name="New supply")
        self.assertEqual((item.quantity, item.cost_per_unit, item.reorder_level), (0, 0, 10))

    def test_seeded_stock_statuses_can_be_filtered_without_losing_card_counts(self):
        category = InventoryCategory.objects.get(name="Demo Inventory")
        samples = {
            "low_stock": "[DEMO] Low-stock sample",
            "expired": "[DEMO] Expired sample",
        }
        for status, name in samples.items():
            with self.subTest(status=status):
                filters = {"category": category.pk, "status": status}
                response = self.client.get(reverse("inventory:inventory_list"), filters)
                self.assertEqual([item.name for item in response.context["items"]], [name])
                self.assertEqual(response.context["stat_low_stock"], 1)
                self.assertEqual(response.context["stat_expired"], 1)
                self.assertEqual(response.context["stat_total_value"], 0)
                printed = self.client.get(reverse("inventory:inventory_print"), filters)
                self.assertEqual([item.name for item in printed.context["items"]], [name])


class InventoryTransactionSafetyTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="admin", password="admin123", role="admin")
        category = InventoryCategory.objects.create(name="Feed")
        unit = Unit.objects.create(name="Test Kilogram", abbreviation="kg")
        self.item = InventoryItem.objects.create(
            category=category, name="Chicken Feed", quantity=50, unit=unit,
            reorder_level=20, created_by=self.user,
        )

    def test_overdraw_transaction_is_rejected(self):
        from django.core.exceptions import ValidationError

        with self.assertRaises(ValidationError):
            InventoryTransaction.objects.create(
                item=self.item, transaction_type="out", quantity=60, created_by=self.user
            )
        self.item.refresh_from_db()
        self.assertEqual(self.item.quantity, 50)
        self.assertFalse(self.item.transactions.exists())

    def test_editing_a_transaction_does_not_reapply_it(self):
        txn = InventoryTransaction.objects.create(
            item=self.item, transaction_type="out", quantity=10, created_by=self.user
        )
        txn.notes = "corrected note"
        txn.save()
        self.item.refresh_from_db()
        self.assertEqual(self.item.quantity, 40)


class AdjustStockServiceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="admin", password="admin123", role="admin")
        category = InventoryCategory.objects.create(name="Feed")
        unit = Unit.objects.create(name="Test Kilogram", abbreviation="kg")
        self.item = InventoryItem.objects.create(
            category=category, name="Chicken Feed", quantity=50, unit=unit,
            reorder_level=20, created_by=self.user,
        )

    def test_adjust_stock_out_alerts_low_stock(self):
        from inventory.services import adjust_stock

        adjust_stock(self.item, "out", 35, reference="Test deduct", user=self.user)
        self.item.refresh_from_db()
        self.assertEqual(self.item.quantity, 15)
        from notifications.models import Notification

        self.assertTrue(
            Notification.objects.filter(notification_type="low_stock", title__icontains="Chicken Feed").exists()
        )

    def test_sale_stock_block_reason_only_when_mapped(self):
        from inventory.services import sale_stock_block_reason

        self.assertIsNone(sale_stock_block_reason("dressed", 999))
        self.item.sales_product_type = "dressed"
        self.item.save()
        self.assertIsNone(sale_stock_block_reason("dressed", 50))
        self.assertIn("Chicken Feed", sale_stock_block_reason("dressed", 51))


class NotificationUtilTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="admin", password="admin123", role="admin")
        self.category = InventoryCategory.objects.create(name="Feed")
        self.unit = Unit.objects.create(name="Test Kilogram", abbreviation="kg")
        self.item = InventoryItem.objects.create(
            category=self.category,
            name="Chicken Feed",
            quantity=5,
            unit=self.unit,
            reorder_level=20,
            created_by=self.user,
        )

    def test_low_stock_notification_creation(self):
        from notifications.utils import notify_low_stock

        notify_low_stock(self.item)
        from notifications.models import Notification

        self.assertTrue(Notification.objects.filter(notification_type="low_stock").exists())


class InventorySyncAndOrganizationTests(TestCase):
    """Flocks, Feeding, Eggs, Medicine, and Products automatically sync into Inventory."""

    def setUp(self):
        self.admin = User.objects.create_user(
            username="sync_admin", password="StrongPass123!", role="admin"
        )
        self.today = timezone.localdate()

    def test_flocks_and_deaths_sync_to_inventory(self):
        from deaths.models import DeathRecord
        from flocks.models import FlockBatch

        flock = FlockBatch.objects.create(
            batch_number="SYNC-FLOCK-01",
            breed="Lohmann Brown",
            quantity=200,
            date_acquired=self.today,
            growing_stage="layer",
            status="active",
        )
        item = InventoryItem.objects.get(flock=flock)
        self.assertEqual(item.source_module, "flocks")
        self.assertEqual(item.quantity, Decimal("200"))
        self.assertIn("SYNC-FLOCK-01", item.name)

        # Recording a death updates flock.current_quantity and re-syncs inventory
        DeathRecord.objects.create(flock=flock, date_recorded=self.today, quantity=15)
        item.refresh_from_db()
        self.assertEqual(item.quantity, Decimal("185"))

    def test_egg_production_create_update_delete_syncs_to_inventory(self):
        from eggs.models import EggProduction
        from flocks.models import FlockBatch
        from inventory.services import get_or_create_egg_inventory_item

        egg_item = get_or_create_egg_inventory_item()
        before = egg_item.quantity

        flock = FlockBatch.objects.create(
            batch_number="SYNC-EGG-01",
            breed="Layer",
            quantity=100,
            date_acquired=self.today,
        )
        egg = EggProduction.objects.create(
            flock=flock,
            production_date=self.today,
            good_eggs=90,
            cracked_eggs=5,
            rejected_eggs=2,
        )
        egg_item.refresh_from_db()
        self.assertEqual(egg_item.quantity, before + Decimal("90"))

        # Update good eggs from 90 -> 120 (+30)
        egg.good_eggs = 120
        egg.save()
        egg_item.refresh_from_db()
        self.assertEqual(egg_item.quantity, before + Decimal("120"))

        # Delete reverses the 120 eggs
        egg.delete()
        egg_item.refresh_from_db()
        self.assertEqual(egg_item.quantity, before)

    def test_feeding_and_medicine_sync_to_inventory(self):
        from feeding.models import FeedingRecord
        from flocks.models import FlockBatch
        from medicine.models import MedicineRecord

        flock = FlockBatch.objects.create(
            batch_number="SYNC-FEED-01",
            breed="Broiler",
            quantity=50,
            date_acquired=self.today,
        )
        feed_cat, _ = InventoryCategory.objects.get_or_create(name="Feeds")
        kg_unit, _ = Unit.objects.get_or_create(name="Kilogram", defaults={"abbreviation": "kg"})
        feed = InventoryItem.objects.create(
            category=feed_cat, name="Sync Test Mash", quantity=Decimal("40"), unit=kg_unit
        )

        FeedingRecord.objects.create(
            flock=flock, feed_item=feed, quantity_used=Decimal("10"), feeding_date=self.today
        )
        feed.refresh_from_db()
        self.assertEqual(feed.quantity, Decimal("30"))
        self.assertEqual(feed.source_module, "feeding")

        # Medicine record without explicit medicine_item auto-creates & links an inventory item
        med = MedicineRecord.objects.create(
            flock=flock,
            medicine_type="vitamin",
            medicine_name="Sync Electrolyte Plus",
            dosage="5ml/L",
            quantity_used=Decimal("2"),
            date_administered=self.today,
        )
        med.refresh_from_db()
        self.assertIsNotNone(med.medicine_item)
        self.assertEqual(med.medicine_item.source_module, "medicine")
        self.assertEqual(med.medicine_item.name, "Sync Electrolyte Plus")

    def test_products_sync_and_organized_inventory_tabs(self):
        from django.urls import reverse
        from sales.models import Product

        prod = Product.objects.create(
            name="Fresh Organic Eggs (Dozen)",
            product_type="eggs",
            unit_label="dozen",
            unit_price=Decimal("120.00"),
            is_active=True,
        )
        item = InventoryItem.objects.get(product=prod)
        self.assertEqual(item.source_module, "products")
        self.assertEqual(item.name, "Fresh Organic Eggs (Dozen)")
        self.assertEqual(item.cost_per_unit, Decimal("120.00"))

        # Rename product -> inventory item name updates automatically
        prod.name = "Organic Brown Eggs (Dozen)"
        prod.save()
        item.refresh_from_db()
        self.assertEqual(item.name, "Organic Brown Eggs (Dozen)")

        # Organized module tabs & Sync All endpoint
        self.client.force_login(self.admin)
        sync_resp = self.client.post(reverse("inventory:inventory_sync"))
        self.assertEqual(sync_resp.status_code, 302)

        prod_tab = self.client.get(reverse("inventory:inventory_list"), {"source": "products"})
        self.assertEqual(prod_tab.status_code, 200)
        self.assertContains(prod_tab, "Organic Brown Eggs (Dozen)")

    def test_clean_empty_start_and_products_rely_on_eggs_and_flocks(self):
        from deaths.models import DeathRecord
        from eggs.models import EggProduction
        from feeding.models import FeedingRecord
        from flocks.models import FlockBatch
        from medicine.models import MedicineRecord
        from sales.models import Product, SalesRecord

        # Freshly migrated database has 0 seeded operational records
        self.assertEqual(InventoryItem.objects.count(), 0)
        self.assertEqual(FlockBatch.objects.count(), 0)
        self.assertEqual(FeedingRecord.objects.count(), 0)
        self.assertEqual(EggProduction.objects.count(), 0)
        self.assertEqual(MedicineRecord.objects.count(), 0)
        self.assertEqual(Product.objects.count(), 0)
        self.assertEqual(SalesRecord.objects.count(), 0)

        # User manually adds Products first (both start at 0)
        egg_prod = Product.objects.create(
            name="Fresh Eggs (Tray)", product_type="eggs", unit_label="tray", unit_price=Decimal("210.00")
        )
        chicken_prod = Product.objects.create(
            name="Live Chicken", product_type="chicken", unit_label="pc", unit_price=Decimal("190.00")
        )
        egg_prod_inv = InventoryItem.objects.get(product=egg_prod)
        chicken_prod_inv = InventoryItem.objects.get(product=chicken_prod)
        self.assertEqual(egg_prod_inv.quantity, Decimal("0"))
        self.assertEqual(chicken_prod_inv.quantity, Decimal("0"))

        # User adds a Flock (100 birds) -> Live Chicken product inventory auto-updates to 100
        flock = FlockBatch.objects.create(
            batch_number="MANUAL-001", breed="Layer", quantity=100, date_acquired=self.today, status="active"
        )
        chicken_prod_inv.refresh_from_db()
        self.assertEqual(chicken_prod_inv.quantity, Decimal("100"))

        # User records Egg Production (90 good eggs) -> Eggs (Tray) auto-updates to 3 trays
        EggProduction.objects.create(flock=flock, production_date=self.today, good_eggs=90)
        egg_prod_inv.refresh_from_db()
        self.assertEqual(egg_prod_inv.quantity, Decimal("3"))

        # User records 10 deaths -> Live Chicken product inventory auto-updates to 90
        DeathRecord.objects.create(flock=flock, date_recorded=self.today, quantity=10)
        chicken_prod_inv.refresh_from_db()
        self.assertEqual(chicken_prod_inv.quantity, Decimal("90"))

    def test_egg_harvest_by_size_syncs_to_inventory_and_size_matched_products(self):
        from eggs.models import EggProduction
        from flocks.models import FlockBatch
        from sales.models import Product

        flock = FlockBatch.objects.create(
            batch_number="LAYER-SIZE-01",
            breed="Lohmann",
            quantity=300,
            date_acquired=self.today,
            status="active",
        )
        small_prod = Product.objects.create(
            name="Fresh Farm Eggs", product_type="eggs", egg_size="small", unit_label="tray", unit_price=Decimal("180.00")
        )
        large_prod = Product.objects.create(
            name="Fresh Farm Eggs", product_type="eggs", egg_size="large", unit_label="tray", unit_price=Decimal("220.00")
        )

        harvest = EggProduction.objects.create(
            flock=flock,
            production_date=self.today,
            small_eggs=60,
            large_eggs=90,
            cracked_eggs=5,
            rejected_eggs=2,
        )
        self.assertEqual(harvest.good_eggs, 150)
        self.assertEqual(harvest.total_eggs, 157)

        # Per-size Eggs inventory items created & populated
        inv_small = InventoryItem.objects.get(source_module="eggs", name="Farm Eggs — Small")
        inv_large = InventoryItem.objects.get(source_module="eggs", name="Farm Eggs — Large")
        self.assertEqual(inv_small.quantity, Decimal("60"))
        self.assertEqual(inv_large.quantity, Decimal("90"))

        # Size-matched Product inventory items auto-sync in trays (60/30=2, 90/30=3)
        prod_inv_small = InventoryItem.objects.get(product=small_prod)
        prod_inv_large = InventoryItem.objects.get(product=large_prod)
        self.assertEqual(prod_inv_small.quantity, Decimal("2"))
        self.assertEqual(prod_inv_large.quantity, Decimal("3"))

        # Editing harvest updates both per-size inventory and product trays
        harvest.large_eggs = 120
        harvest.save()
        inv_large.refresh_from_db()
        prod_inv_large.refresh_from_db()
        self.assertEqual(inv_large.quantity, Decimal("120"))
        self.assertEqual(prod_inv_large.quantity, Decimal("4"))

    def test_harvest_and_flock_auto_create_products_and_sale_deducts_all_linked(self):
        from eggs.models import EggProduction
        from flocks.models import FlockBatch
        from inventory.services import deduct_for_sale
        from sales.models import Product, SalesRecord

        # 1. Recording a flock auto-creates sellable 'Live Chicken' Product + Inventory
        flock = FlockBatch.objects.create(
            batch_number="AUTO-PROD-01",
            breed="Lohmann Brown",
            quantity=100,
            date_acquired=self.today,
            status="active",
        )
        chicken_prod = Product.objects.get(product_type="chicken")
        chicken_prod_inv = InventoryItem.objects.get(product=chicken_prod)
        flock_inv = InventoryItem.objects.get(flock=flock)
        self.assertEqual(chicken_prod_inv.quantity, Decimal("100"))
        self.assertEqual(flock_inv.quantity, Decimal("100"))

        # 2. Recording an egg harvest auto-creates sellable sized Egg Products + Inventory
        EggProduction.objects.create(
            flock=flock,
            production_date=self.today,
            small_eggs=60,
            large_eggs=90,
        )
        small_prod = Product.objects.get(product_type="eggs", egg_size="small")
        large_prod = Product.objects.get(product_type="eggs", egg_size="large")
        small_prod_inv = InventoryItem.objects.get(product=small_prod)
        large_prod_inv = InventoryItem.objects.get(product=large_prod)
        inv_large = InventoryItem.objects.get(source_module="eggs", name="Farm Eggs — Large")
        inv_good = InventoryItem.objects.get(source_module="eggs", name="Farm Eggs (Good)")
        self.assertEqual(small_prod_inv.quantity, Decimal("2"))
        self.assertEqual(large_prod_inv.quantity, Decimal("3"))

        # 3. Selling 2 trays of 'Fresh Eggs (Large)' deducts 60 pcs from Large Eggs, Total Good Eggs, and Large Product
        egg_sale = SalesRecord.objects.create(
            product_type="eggs",
            product_name=large_prod.display_name(),
            quantity=Decimal("2"),
            unit_price=Decimal("220.00"),
            date_sold=self.today,
            payment_status="paid",
            amount_paid=Decimal("440.00"),
        )
        deduct_for_sale(egg_sale, user=self.admin)

        inv_large.refresh_from_db()
        inv_good.refresh_from_db()
        large_prod_inv.refresh_from_db()
        small_prod_inv.refresh_from_db()
        self.assertEqual(inv_large.quantity, Decimal("30"))
        self.assertEqual(inv_good.quantity, Decimal("90"))
        self.assertEqual(large_prod_inv.quantity, Decimal("1"))
        self.assertEqual(small_prod_inv.quantity, Decimal("2"))  # untouched!

        # 4. Selling 25 heads of 'Live Chicken' deducts from FlockBatch, Flock Inventory, and Chicken Product Inventory
        chicken_sale = SalesRecord.objects.create(
            product_type="chicken",
            product_name=chicken_prod.display_name(),
            quantity=Decimal("25"),
            unit_price=Decimal("190.00"),
            date_sold=self.today,
            payment_status="paid",
            amount_paid=Decimal("4750.00"),
        )
        deduct_for_sale(chicken_sale, user=self.admin)

        flock.refresh_from_db()
        flock_inv.refresh_from_db()
        chicken_prod_inv.refresh_from_db()
        self.assertEqual(flock.current_quantity, 75)
        self.assertEqual(flock_inv.quantity, Decimal("75"))
        self.assertEqual(chicken_prod_inv.quantity, Decimal("75"))

    def test_cracked_and_rejected_eggs_sell_at_low_price_and_sync_prices_to_inventory(self):
        from eggs.models import EggProduction
        from flocks.models import FlockBatch
        from inventory.services import deduct_for_sale
        from sales.models import Product, SalesRecord

        flock = FlockBatch.objects.create(
            batch_number="GRADE-01",
            breed="ISA Brown",
            quantity=200,
            date_acquired=self.today,
            status="active",
        )
        EggProduction.objects.create(
            flock=flock,
            production_date=self.today,
            large_eggs=60,
            cracked_eggs=60,
            rejected_eggs=30,
        )

        cracked_prod = Product.objects.get(product_type="eggs", egg_size="cracked")
        rejected_prod = Product.objects.get(product_type="eggs", egg_size="rejected")
        self.assertEqual(cracked_prod.unit_price, Decimal("90.00"))
        self.assertEqual(rejected_prod.unit_price, Decimal("60.00"))

        cracked_inv = InventoryItem.objects.get(source_module="eggs", name="Farm Eggs — Cracked")
        rejected_inv = InventoryItem.objects.get(source_module="eggs", name="Farm Eggs — Rejected")
        cracked_prod_inv = InventoryItem.objects.get(product=cracked_prod)
        rejected_prod_inv = InventoryItem.objects.get(product=rejected_prod)
        self.assertEqual(cracked_inv.quantity, Decimal("60"))
        self.assertEqual(cracked_prod_inv.quantity, Decimal("2"))
        self.assertEqual(rejected_prod_inv.quantity, Decimal("1"))
        # Price synced to both product inventory (₱90/tray) and per-piece egg inventory (₱3.00/pc)
        self.assertEqual(cracked_prod_inv.cost_per_unit, Decimal("90.00"))
        self.assertEqual(cracked_inv.cost_per_unit, Decimal("3.00"))

        # Updating product selling price syncs immediately to both product & source inventory
        cracked_prod.unit_price = Decimal("120.00")
        cracked_prod.save()
        cracked_prod_inv.refresh_from_db()
        cracked_inv.refresh_from_db()
        self.assertEqual(cracked_prod_inv.cost_per_unit, Decimal("120.00"))
        self.assertEqual(cracked_inv.cost_per_unit, Decimal("4.00"))

        # Selling 1 tray of Cracked Eggs deducts 30 pcs from Farm Eggs — Cracked (60 -> 30) & product (2 -> 1)
        sale = SalesRecord.objects.create(
            product_type="eggs",
            product_name=cracked_prod.display_name(),
            quantity=Decimal("1"),
            unit_price=Decimal("120.00"),
            date_sold=self.today,
            payment_status="paid",
            amount_paid=Decimal("120.00"),
        )
        deduct_for_sale(sale, user=self.admin)
        cracked_inv.refresh_from_db()
        cracked_prod_inv.refresh_from_db()
        self.assertEqual(cracked_inv.quantity, Decimal("30"))
        self.assertEqual(cracked_prod_inv.quantity, Decimal("1"))
