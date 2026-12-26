"""Tickets automatisables : c'est ici que se règle l'escalade.

Un engagement de délai qui n'alerte personne ne sert qu'à constater l'échec
après coup. Le déclencheur de date sur ``resolution_due_at`` permet de
prévenir *avant* — « deux heures avant l'échéance, prévenir le responsable ».
"""
from apps.automations import registry
from apps.automations.registry import BOOLEAN, CHOICE, DATE, NUMBER, TEXT, Field

registry.register(
    key='helpdesk.ticket',
    label="Ticket d'assistance",
    model_label='helpdesk.Ticket',
    fields=[
        Field('status', 'Statut', CHOICE, choices=(
            'new', 'open', 'pending', 'resolved', 'closed')),
        Field('priority', 'Priorité', CHOICE, choices=(
            'low', 'normal', 'high', 'urgent'), writable=True),
        Field('source', 'Origine', TEXT),
        Field('category', 'Catégorie', TEXT, writable=True),
        Field('contact_id', 'Client', NUMBER),
        Field('contract_id', 'Contrat', NUMBER),
        Field('is_billable', 'Facturable', BOOLEAN, writable=True),
        Field('resolution_due_at', 'Échéance de résolution', DATE),
        Field('response_due_at', 'Échéance de réponse', DATE),
    ],
    describe=lambda o: f'{o.number} — {o.subject}',
    owner=lambda o: o.assigned_to,
    url=lambda o: f'/assistance/{o.pk}',
)
