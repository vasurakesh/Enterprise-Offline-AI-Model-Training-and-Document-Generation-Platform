from django.db import models


class SystemSample(models.Model):
    """One reading of the machine the worker runs on."""

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    cpu_percent = models.FloatField()
    ram_used = models.BigIntegerField()
    ram_total = models.BigIntegerField()
    disk_used = models.BigIntegerField()
    disk_total = models.BigIntegerField()
    # Totals over all GPUs. Null when the worker sees no GPU.
    gpu_percent = models.FloatField(null=True)
    gpu_memory_used = models.BigIntegerField(null=True)
    gpu_memory_total = models.BigIntegerField(null=True)
    gpus = models.JSONField(default=list)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return str(self.created_at)
