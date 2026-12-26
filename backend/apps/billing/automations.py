"""Factures : ce qu'une règle a le droit de regarder et de modifier."""
from apps.automations import registry
from apps.automations.registry import BOOLEAN, CHOICE, DATE, NUMBER, TEXT, Field

registry.register(
    key='billing.invoice',
    label='Facture client',
    model_label='billing.Invoice',
    fields=[
        Field('status', 'Statut', CHOICE, choices=(
            'draft', 'sent', 'partial', 'paid', 'overdue', 'cancelled')),
        Field('due_date', "Date d'échéance", DATE),
        Field('invoice_date', "Date de facture", DATE),
        Field('total_amount', 'Montant TTC', NUMBER),
        Field('remaining_amount', 'Reste à payer', NUMBER),
        Field('contact_id', 'Client', NUMBER),
        # Seules les notes sont modifiables : montants, numéro légal et statut
        # comptable engagent la société et ne doivent jamais être réécrits par
        # une règle mal réglée.
        Field('notes', 'Notes', TEXT, writable=True),
        Field('is_archived', 'Archivée', BOOLEAN, writable=True),
    ],
    describe=lambda o: f'Facture {o.invoice_number or o.pk} — {o.total_amount} DT',
    url=lambda o: f'/billing/invoices/{o.pk}',
)
