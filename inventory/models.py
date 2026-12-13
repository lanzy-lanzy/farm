from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import F, Q
from django.utils import timezone

# Kept in sync with sales.SalesRecord.PRODUCT_CHOICES (importing sales here would
# couple the apps; the FK-free mapping on this field is what sales conversion reads).
SALES_PRODUCT_CHOICES = [
    ("eggs", "Eggs"),
    ("chicken", "Live Chicken"),
    ("dressed", "Dressed Chicken"),
    ("manure", "Manure"),
    ("other", "Other"),
]

SOURCE_MODULE_CHOICES = [
    ("manual", "Manual / Supplies"),
    ("flocks", "Flocks"),
    ("feeding", "Feeding"),
    ("eggs", "Eggs"),
    ("deaths", "Deaths"),
    ("medicine", "Medicine"),
    ("products", "Products"),
    ("delivery", "Supplier Delivery"),
]


def stock_status_filters():
    expired = Q(expiration_date__isnull=False, expiration_date__lte=timezone.localdate())
    low_stock = Q(quantity__lte=F("reorder_level"))
    return {"expired": expired, "low_stock": low_stock & ~expired, "in_stock": ~low_stock & ~expired}


class InventoryCategory(models.Model):
    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = "Inventory Categories"
        ordering = ["name"]

    def __str__(self):
        return self.name


class Unit(models.Model):
    name = models.CharField(max_length=50, unique=True)
    abbreviation = models.CharField(max_length=10)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.abbreviation})"


class InventoryItem(models.Model):
    category = models.ForeignKey(
        InventoryCategory, on_delete=models.PROTECT, related_name="items"
    )
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True, null=True)
    quantity = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="items")
    supplier = models.ForeignKey(
        "suppliers.Supplier",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="inventory_items",
    )
    cost_per_unit = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    date_purchased = models.DateField(blank=True, null=True)
    expiration_date = models.DateField(blank=True, null=True)
    reorder_level = models.DecimalField(
        max_digits=10, decimal_places=2, default=10, help_text="Minimum quantity before alert"
    )
    sales_product_type = models.CharField(
        max_length=20,
        choices=SALES_PRODUCT_CHOICES,
        blank=True,
        null=True,
        unique=True,
        help_text="Optional: recorded sales of this product type deduct from this item's stock.",
    )
    source_module = models.CharField(
        max_length=20,
        choices=SOURCE_MODULE_CHOICES,
        default="manual",
        help_text="Origin module that owns or synchronizes this inventory item.",
    )
    flock = models.OneToOneField(
        "flocks.FlockBatch",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="inventory_item",
    )
    product = models.OneToOneField(
        "sales.Product",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="inventory_item",
    )
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Inventory Item"
        verbose_name_plural = "Inventory Items"
        ordering = ["category", "name"]

    def __str__(self):
        return f"{self.name} ({self.quantity} {self.unit.abbreviation})"

    def is_low_stock(self):
        return self.quantity <= self.reorder_level

    def is_expired(self):
        return self.expiration_date is not None and self.expiration_date <= timezone.localdate()


class InventoryTransaction(models.Model):
    TRANSACTION_TYPES = [
        ("in", "Stock In"),
        ("out", "Stock Out"),
        ("adjustment", "Adjustment"),
    ]

    item = models.ForeignKey(
        InventoryItem, on_delete=models.PROTECT, related_name="transactions"
    )
    transaction_type = models.CharField(max_length=20, choices=TRANSACTION_TYPES)
    quantity = models.DecimalField(max_digits=10, decimal_places=2)
    reference = models.CharField(max_length=200, blank=True, null=True)
    notes = models.TextField(blank=True, null=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Inventory Transaction"
        verbose_name_plural = "Inventory Transactions"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.get_transaction_type_display()} - {self.item.name}"

    def clean(self):
        if self.quantity is not None and self.quantity < 0:
            raise ValidationError({"quantity": "Quantity must not be negative."})
        if self.transaction_type == "out" and self.item_id and self.quantity is not None:
            shortfall = self.item.quantity - self.quantity
            if shortfall < 0:
                raise ValidationError(
                    {
                        "quantity": f"Only {self.item.quantity} "
                        f"{self.item.unit.abbreviation} of {self.item.name} in stock."
                    }
                )

    def save(self, *args, **kwargs):
        if self.pk is not None:
            # The quantity effect is applied once, at creation; edits never re-apply it.
            super().save(*args, **kwargs)
            return
        with transaction.atomic():
            item = InventoryItem.objects.select_for_update().get(pk=self.item_id)
            if self.quantity < 0:
                raise ValidationError({"quantity": "Quantity must not be negative."})
            if self.transaction_type == "in":
                new_quantity = item.quantity + self.quantity
            elif self.transaction_type == "out":
                new_quantity = item.quantity - self.quantity
                if new_quantity < 0:
                    raise ValidationError(
                        {
                            "quantity": f"Cannot remove {self.quantity} from {item.name}: "
                            f"only {item.quantity} in stock."
                        }
                    )
            else:  # adjustment: quantity is the new on-hand value
                new_quantity = self.quantity
            try:
                new_quantity = InventoryItem._meta.get_field("quantity").clean(new_quantity, item)
            except ValidationError as error:
                raise ValidationError({"quantity": error}) from error
            item.quantity = new_quantity
            item.save(update_fields=["quantity", "updated_at"])
            self.item = item
            super().save(*args, **kwargs)
