from django.conf import settings
from django.db import models


class DeathRecord(models.Model):
    flock = models.ForeignKey(
        "flocks.FlockBatch", on_delete=models.CASCADE, related_name="death_records"
    )
    date_recorded = models.DateField()
    quantity = models.PositiveIntegerField()
    cause_of_death = models.CharField(max_length=200, blank=True, null=True)
    symptoms = models.TextField(blank=True, null=True)
    action_taken = models.TextField(blank=True, null=True)
    remarks = models.TextField(blank=True, null=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        # Keep the historical physical table so the mortality -> deaths app rename
        # is data-preserving: existing rows stay in place, nothing is migrated.
        db_table = "mortality_mortalityrecord"
        verbose_name = "Death Record"
        verbose_name_plural = "Death Records"
        ordering = ["-date_recorded"]

    def __str__(self):
        return f"{self.flock.batch_number} - {self.quantity} died ({self.date_recorded})"

    def save(self, *args, **kwargs):
        old_qty = 0
        old_flock = None
        if self.pk:
            prev = DeathRecord.objects.filter(pk=self.pk).select_related("flock").first()
            if prev is not None:
                old_qty = prev.quantity or 0
                old_flock = prev.flock

        super().save(*args, **kwargs)

        from inventory.services import sync_deaths_to_inventory

        if old_flock is not None and old_flock.pk != self.flock_id:
            # Restore quantity to previous flock and resync its deaths inventory
            base_old = old_flock.current_quantity if old_flock.current_quantity is not None else old_flock.quantity
            old_flock.current_quantity = min(old_flock.quantity, max(0, base_old + old_qty))
            old_flock.save()
            sync_deaths_to_inventory(old_flock, user=self.recorded_by)
            delta = self.quantity or 0
        else:
            delta = (self.quantity or 0) - old_qty

        if self.flock:
            base = self.flock.current_quantity if self.flock.current_quantity is not None else self.flock.quantity
            self.flock.current_quantity = min(self.flock.quantity, max(0, base - delta))
            self.flock.save()
            sync_deaths_to_inventory(self.flock, user=self.recorded_by, death_record=self)

    def delete(self, *args, **kwargs):
        flock = self.flock
        qty = self.quantity or 0
        actor = self.recorded_by
        result = super().delete(*args, **kwargs)
        if flock is not None:
            from inventory.services import sync_deaths_to_inventory

            base = flock.current_quantity if flock.current_quantity is not None else flock.quantity
            flock.current_quantity = min(flock.quantity, max(0, base + qty))
            flock.save()
            sync_deaths_to_inventory(flock, user=actor)
        return result
