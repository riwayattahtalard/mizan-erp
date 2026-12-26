"""Bons de commande : suivi des livraisons en retard."""
from apps.automations import registry
from apps.automations.registry import CHOICE, DATE, NUMBER, TEXT, Field

registry.register(
    key='purchasing.purchase_order',
    label='Bon de commande fournisseur',
    model_label='purchasing.PurchaseOrder',
    fields=[
        Field('status', 'Statut', CHOICE, choices=(
            'draft', 'sent', 'received', 'invoiced', 'cancelled')),
        Field('expected_date', 'Livraison prévue', DATE),
        Field('order_date', 'Date de commande', DATE),
        Field('total_amount', 'Montant TTC', NUMBER),
        Field('notes', 'Notes', TEXT, writable=True),
    ],
    describe=lambda o: f'BC {o.order_number or o.pk} — {o.total_amount} DT',
    owner=lambda o: o.created_by,
    url=lambda o: f'/purchasing/orders/{o.pk}',
)
