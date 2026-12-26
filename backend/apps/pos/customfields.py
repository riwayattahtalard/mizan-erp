"""Tickets ouverts aux champs propres à l'enseigne (n° de carte fidélité…)."""
from apps.customfields import registry

registry.register(
    key='pos.order', label='Ticket de caisse',
    model_label='pos.Order', module='pos')
