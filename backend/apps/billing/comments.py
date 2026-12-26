"""Fiches de facturation ouvertes à la discussion."""
from apps.comments import registry

registry.register(
    key='billing.invoice', label='Facture client',
    model_label='billing.Invoice', module='billing',
    describe=lambda o: f'Facture {o.invoice_number or o.pk}',
    url=lambda o: f'/billing/invoices/{o.pk}')

registry.register(
    key='billing.sales_order', label='Devis / commande',
    model_label='billing.SalesOrder', module='billing',
    describe=lambda o: f'Devis {o.order_number or o.pk}',
    url=lambda o: f'/billing/quotes/{o.pk}')
