# backend/apps/odoo_import/models.py
from django.db import models


class OdooRef(models.Model):
    """
    Maps an Odoo record to the local record it was imported into, so the import
    is idempotent: re-running it updates instead of duplicating.
    """
    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE, related_name='odoo_refs')
    odoo_model = models.CharField(max_length=80)       # e.g. 'account.invoice'
    odoo_id = models.IntegerField()
    target_model = models.CharField(max_length=80)     # e.g. 'billing.Invoice'
    target_id = models.BigIntegerField()
    imported_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'odoo_refs'
        constraints = [
            models.UniqueConstraint(
                fields=['company', 'odoo_model', 'odoo_id'],
                name='unique_odoo_ref_per_company',
            ),
        ]
        indexes = [
            models.Index(fields=['company', 'odoo_model', 'odoo_id']),
        ]

    def __str__(self):
        return f"{self.odoo_model}#{self.odoo_id} -> {self.target_model}#{self.target_id}"
