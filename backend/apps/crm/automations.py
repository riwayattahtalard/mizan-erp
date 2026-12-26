"""Opportunités : relance du commercial sur une affaire qui stagne."""
from apps.automations import registry
from apps.automations.registry import DATE, NUMBER, TEXT, Field

registry.register(
    key='crm.opportunity',
    label='Opportunité commerciale',
    model_label='crm.Opportunity',
    fields=[
        Field('stage', 'Étape', TEXT),
        Field('amount', 'Montant', NUMBER),
        Field('probability', 'Probabilité', NUMBER, writable=True),
        Field('expected_close', 'Clôture prévue', DATE),
        Field('lost_reason', 'Motif de perte', TEXT),
        Field('notes', 'Notes', TEXT, writable=True),
    ],
    describe=lambda o: f'{o.title} — {o.amount} DT',
    owner=lambda o: o.assigned_to,
    url=lambda o: '/crm',
)
