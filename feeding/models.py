from django.conf import settings
from django.db import models


class FeedCategory(models.Model):
    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Feed Category"
        verbose_name_plural = "Feed Categories"
        ordering = ["name"]

    def __str__(self):
        return self.name


class FeedingRecord(models.Model):
    flock = models.ForeignKey(
        "flocks.FlockBatch", on_delete=models.CASCADE, related_name="feeding_records"
    )
    feed_category = models.ForeignKey(
        FeedCategory,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="feeding_records",
    )
    feed_item = models.ForeignKey(
        "inventory.InventoryItem",
        on_delete=models.PROTECT,
        related_name="feeding_records",
    )
    quantity_used = models.DecimalField(max_digits=10, decimal_places=2)
    unit = models.ForeignKey(
        "inventory.Unit",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="feeding_records",
    )
    feeding_date = models.DateField()
    feeding_time = models.TimeField(blank=True, null=True)
    remarks = models.TextField(blank=True, null=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Feeding Record"
        verbose_name_plural = "Feeding Records"
        ordering = ["-feeding_date", "-feeding_time"]

    def __str__(self):
        return f"{self.flock.batch_number} - {self.feed_item.name} ({self.feeding_date})"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        from inventory.services import sync_feeding_to_inventory

        sync_feeding_to_inventory(self)
