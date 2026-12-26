# backend/apps/billing/migrations/0016_backfill_credited_amount.py
"""
Renseigne ``credited_amount`` sur les factures déjà corrigées par un avoir.

Jusqu'ici l'avoir vivait sa vie de son côté : la facture d'origine gardait son
``remaining_amount`` complet et continuait d'apparaître dans les impayés et les
relances. Ce rattrapage déduit les avoirs existants et solde les factures
intégralement avoirées.
"""
from decimal import Decimal

from django.db import migrations
from django.db.models import Sum


def backfill(apps, schema_editor):
    Invoice = apps.get_model('billing', 'Invoice')

    credited = (Invoice.objects
                .filter(document_type='credit_note', reversed_invoice__isnull=False)
                .exclude(status__in=('draft', 'cancelled'))
                .values('reversed_invoice_id')
                .annotate(total=Sum('total_amount')))

    for row in credited:
        invoice = Invoice.objects.filter(pk=row['reversed_invoice_id']).first()
        if not invoice:
            continue
        amount = row['total'] or Decimal('0.000')
        # Le timbre n'est pas restituable : il ne figure pas sur l'avoir et ne
        # doit pas maintenir la facture en impayé pour son seul montant.
        creditable = (invoice.total_amount or Decimal('0')) - (invoice.stamp_duty or Decimal('0'))
        fully_credited = amount > 0 and amount >= creditable

        invoice.credited_amount = amount
        invoice.remaining_amount = Decimal('0.000') if fully_credited else (
            (invoice.total_amount or Decimal('0')) - (invoice.paid_amount or Decimal('0')) - amount
        )
        if fully_credited and (invoice.paid_amount or Decimal('0')) <= 0 and invoice.status != 'cancelled':
            invoice.status = 'cancelled'
        invoice.save(update_fields=['credited_amount', 'remaining_amount', 'status'])


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('billing', '0015_invoice_credited_amount'),
    ]

    operations = [
        migrations.RunPython(backfill, noop),
    ]
