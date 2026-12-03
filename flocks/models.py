from django.conf import settings
from django.db import models
from django.utils import timezone


class FlockCategory(models.Model):
    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Flock Category"
        verbose_name_plural = "Flock Categories"
        ordering = ["name"]

    def __str__(self):
        return self.name


class FlockBatch(models.Model):
    STATUS_CHOICES = [
        ("active", "Active"),
        ("sold", "Sold"),
        ("depleted", "Depleted"),
        ("culled", "Culled"),
    ]

    STAGE_CHOICES = [
        ("chick", "Chick"),
        ("grower", "Grower"),
        ("layer", "Layer"),
        ("broiler", "Broiler"),
    ]

    BREED_CHOICES = [
        ("Lohmann Brown", "Lohmann Brown (Layer)"),
        ("ISA Brown", "ISA Brown (Layer)"),
        ("Dekalb White", "Dekalb White (Layer)"),
        ("Hy-Line Brown", "Hy-Line Brown (Layer)"),
        ("Babcock", "Babcock (Layer)"),
        ("Rhode Island Red", "Rhode Island Red (Dual-Purpose)"),
        ("Cobb 500", "Cobb 500 (Broiler)"),
        ("Ross 308", "Ross 308 (Broiler)"),
        ("Arbor Acres", "Arbor Acres (Broiler)"),
        ("Sasso", "Sasso (Free-Range)"),
        ("Kabir", "Kabir (Heritage)"),
        ("Philippine Native", "Philippine Native"),
        ("Other", "Other"),
    ]

    batch_number = models.CharField(max_length=50, unique=True)
    category = models.ForeignKey(
        FlockCategory,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="flocks",
    )
    feed_item = models.ForeignKey(
        "inventory.InventoryItem",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_flocks",
        help_text="Primary feed item assigned to this flock batch.",
    )
    breed = models.CharField(max_length=100)
    quantity = models.PositiveIntegerField()
    current_quantity = models.PositiveIntegerField(blank=True, null=True)
    age_days = models.PositiveIntegerField(default=0)
    source = models.CharField(max_length=200, blank=True, null=True)
    date_acquired = models.DateField()
    growing_stage = models.CharField(max_length=20, choices=STAGE_CHOICES, default="chick")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="active")
    notes = models.TextField(blank=True, null=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Flock Batch"
        verbose_name_plural = "Flock Batches"
        ordering = ["-date_acquired"]

    def __str__(self):
        return f"{self.batch_number} - {self.breed}"

    def save(self, *args, **kwargs):
        if self.current_quantity is None:
            self.current_quantity = self.quantity
        super().save(*args, **kwargs)
        from inventory.services import sync_flock_to_inventory

        sync_flock_to_inventory(self)

    def remaining_stock(self):
        return self.current_quantity or self.quantity

    def death_count(self):
        return self.death_records.aggregate(total=models.Sum("quantity"))["total"] or 0

    def sold_count(self):
        return self.sales_records.aggregate(total=models.Sum("quantity"))["total"] or 0
