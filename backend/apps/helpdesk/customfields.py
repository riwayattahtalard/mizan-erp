"""Tickets ouverts aux champs propres à la société (n° de série, étage, ligne…)."""
from apps.customfields import registry

registry.register(
    key='helpdesk.ticket', label="Ticket d'assistance",
    model_label='helpdesk.Ticket', module='helpdesk')
