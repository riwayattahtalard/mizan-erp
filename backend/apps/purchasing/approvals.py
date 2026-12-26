"""Bons de commande soumis à validation.

Le point de contrôle est l'envoi au fournisseur : c'est lui qui engage la
société. Contrôler la création du brouillon ferait passer chaque saisie devant
un directeur, y compris celles qui ne partiront jamais.
"""
from apps.approvals import registry


def _mark_sent(order, approval):
    """Effet de l'approbation finale : la commande part au fournisseur."""
    if order.status == 'draft':
        order.status = 'sent'
        order.save(update_fields=['status', 'updated_at'])


registry.register(
    key='purchasing.purchase_order',
    label='Bon de commande fournisseur',
    model_label='purchasing.PurchaseOrder',
    amount=lambda o: o.total_amount,
    describe=lambda o: f'BC {o.order_number} — {o.supplier.name}',
    on_approved=_mark_sent,
    # Un refus laisse la commande en brouillon : elle reste modifiable et
    # peut repartir en validation après correction, ce qu'une annulation
    # automatique interdirait.
    action_url=lambda o: f'/purchasing/orders/{o.pk}',
)
