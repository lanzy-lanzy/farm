from django.conf import settings
from django.db import models


class EggProduction(models.Model):
    flock = models.ForeignKey(
        "flocks.FlockBatch", on_delete=models.CASCADE, related_name="egg_productions"
    )
    production_date = models.DateField()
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

    def save(self, *args, **kwargs):
        prev_good = 0
        if self.pk:
            prev_good = (
                EggProduction.objects.filter(pk=self.pk)
                .values_list("good_eggs", flat=True)
                .first()
                or 0
            )
        self.total_eggs = self.good_eggs + self.cracked_eggs + self.rejected_eggs
        super().save(*args, **kwargs)
        from inventory.services import sync_egg_production_to_inventory

        sync_egg_production_to_inventory(self, previous_good_eggs=prev_good)

    def delete(self, *args, **kwargs):
        good_to_reverse = self.good_eggs or 0
        if good_to_reverse > 0:
            from inventory.services import sync_egg_production_to_inventory

            self.good_eggs = 0
            sync_egg_production_to_inventory(self, previous_good_eggs=good_to_reverse)
        super().delete(*args, **kwargs)

    def production_rate(self):
        if self.flock and self.flock.current_quantity:
            return round(
                (self.total_eggs / self.flock.current_quantity) * 100, 2
            )
        return 0
