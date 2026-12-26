"""Le ticket porte son fil : c'est là que se dit ce qui n'entre dans aucun champ."""
from apps.comments import registry

registry.register(
    key='helpdesk.ticket', label='Ticket d\'assistance',
    model_label='helpdesk.Ticket', module='helpdesk',
    describe=lambda o: f'{o.number} — {o.subject}',
    url=lambda o: f'/assistance/{o.pk}')
