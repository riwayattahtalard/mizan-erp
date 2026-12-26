"""Contrats : le cas d'usage type du déclencheur de date (échéance à venir)."""
from apps.automations import registry
from apps.automations.registry import BOOLEAN, CHOICE, DATE, NUMBER, TEXT, Field

registry.register(
    key='contracts.contract',
    label='Contrat',
    model_label='contracts.Contract',
    fields=[
        Field('status', 'Statut', CHOICE, choices=(
            'draft', 'active', 'suspended', 'expired', 'terminated')),
        Field('end_date', 'Date de fin', DATE),
        Field('renewal_date', 'Date de renouvellement', DATE),
        Field('auto_renewal', 'Reconduction tacite', BOOLEAN),
        Field('total_value', 'Valeur totale', NUMBER),
        Field('outstanding_amount', 'Reste dû', NUMBER),
        Field('contract_type', 'Type', TEXT),
        Field('internal_notes', 'Notes internes', TEXT, writable=True),
    ],
    describe=lambda o: f'Contrat {o.contract_number or o.pk} — {o.title}',
    owner=lambda o: o.assigned_user,
    url=lambda o: f'/contacts/{o.contact_id}',
)
