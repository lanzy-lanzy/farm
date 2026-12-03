from django.conf import settings
from django.db import models


class EggProduction(models.Model):
    SIZE_FIELDS = [
        ("small", "Small", "small_eggs"),
        ("medium", "Medium", "medium_eggs"),
        ("large", "Large", "large_eggs"),
        ("extra_large", "Extra Large (XL)", "extra_large_eggs"),
        ("jumbo", "Jumbo", "jumbo_eggs"),
    ]

    flock = models.ForeignKey(
        "flocks.FlockBatch", on_delete=models.CASCADE, related_name="egg_productions"
    )
    production_date = models.DateField()

    # Harvested good eggs broken down by size
    pewee_eggs = models.PositiveIntegerField(default=0)
    pullet_eggs = models.PositiveIntegerField(default=0)
    small_eggs = models.PositiveIntegerField(default=0)
    medium_eggs = models.PositiveIntegerField(default=0)
    large_eggs = models.PositiveIntegerField(default=0)
    extra_large_eggs = models.PositiveIntegerField(default=0)
    jumbo_eggs = models.PositiveIntegerField(default=0)

    good_eggs = models.PositiveIntegerField(default=0)
    cracked_eggs = models.PositiveIntegerField(default=0)
    rejected_eggs = models.PositiveIntegerField(default=0)
    total_eggs = models.PositiveIntegerField(default=0)
    remarks = models.TextField(blank=True, null=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Egg Production"
        verbose_name_plural = "Egg Productions"
        ordering = ["-production_date"]
        unique_together = ["flock", "production_date"]

    def __str__(self):
        return f"{self.flock.batch_number} - {self.total_eggs} eggs ({self.production_date})"

    def size_counts(self):
        return {code: getattr(self, field_name) or 0 for code, _, field_name in self.SIZE_FIELDS}

    def size_breakdown(self):
        return [
            (label, getattr(self, field_name) or 0)
            for _, label, field_name in self.SIZE_FIELDS
            if (getattr(self, field_name) or 0) > 0
        ]

    def save(self, *args, **kwargs):
        prev_good = 0
        prev_cracked = 0
        prev_rejected = 0
        prev_sizes = {code: 0 for code, _, _ in self.SIZE_FIELDS}
        if self.pk:
            prev = EggProduction.objects.filter(pk=self.pk).first()
            if prev is not None:
                prev_good = prev.good_eggs or 0
                prev_cracked = prev.cracked_eggs or 0
                prev_rejected = prev.rejected_eggs or 0
                prev_sizes = prev.size_counts()

        sized_total = sum(self.size_counts().values())
        if sized_total > 0:
            self.good_eggs = sized_total
        self.total_eggs = (self.good_eggs or 0) + (self.cracked_eggs or 0) + (self.rejected_eggs or 0)
        super().save(*args, **kwargs)
        from inventory.services import sync_egg_production_to_inventory

        sync_egg_production_to_inventory(
            self,
            previous_good_eggs=prev_good,
            previous_sizes=prev_sizes,
            previous_cracked_eggs=prev_cracked,
            previous_rejected_eggs=prev_rejected,
        )

    def delete(self, *args, **kwargs):
        prev_good = self.good_eggs or 0
        prev_cracked = self.cracked_eggs or 0
        prev_rejected = self.rejected_eggs or 0
        prev_sizes = self.size_counts()
        if prev_good > 0 or prev_cracked > 0 or prev_rejected > 0 or any(prev_sizes.values()):
            from inventory.services import sync_egg_production_to_inventory

            for _, _, field_name in self.SIZE_FIELDS:
                setattr(self, field_name, 0)
            self.good_eggs = 0
            self.cracked_eggs = 0
            self.rejected_eggs = 0
            sync_egg_production_to_inventory(
                self,
                previous_good_eggs=prev_good,
                previous_sizes=prev_sizes,
                previous_cracked_eggs=prev_cracked,
                previous_rejected_eggs=prev_rejected,
            )
        super().delete(*args, **kwargs)

    def production_rate(self):
        if self.flock and self.flock.current_quantity:
            return round((self.total_eggs / self.flock.current_quantity) * 100, 2)
        return 0
