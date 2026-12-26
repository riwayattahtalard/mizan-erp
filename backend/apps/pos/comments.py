"""Tickets ouverts à la discussion : litige, geste commercial, écart constaté."""
from apps.comments import registry

registry.register(
    key='pos.order', label='Ticket de caisse',
    model_label='pos.Order', module='pos',
    describe=lambda o: f"Ticket {o.number}",
    url=lambda o: f'/caisse/tickets/{o.pk}')
