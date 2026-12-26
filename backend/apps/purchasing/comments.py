"""Achats : le fil sert surtout aux litiges de réception."""
from apps.comments import registry

registry.register(
    key='purchasing.purchase_order', label='Bon de commande fournisseur',
    model_label='purchasing.PurchaseOrder', module='purchasing',
    describe=lambda o: f'BC {o.order_number or o.pk}',
    url=lambda o: f'/purchasing/orders/{o.pk}')

registry.register(
    key='purchasing.purchase_invoice', label="Facture fournisseur",
    model_label='purchasing.PurchaseInvoice', module='purchasing',
    describe=lambda o: f'Facture {o.invoice_number or o.pk}',
    url=lambda o: f'/purchasing/invoices/{o.pk}')
