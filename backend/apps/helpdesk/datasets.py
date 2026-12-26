"""Jeux de données de l'assistance."""
from apps.reporting import registry
from apps.reporting.registry import BOOLEAN, CHOICE, DATE, NUMBER, TEXT, Column


def _tickets(company_id):
    from apps.helpdesk.models import Ticket

    return Ticket.objects.filter(company_id=company_id).select_related(
        'contact', 'site', 'assigned_to', 'contract')


registry.register(
    key='helpdesk.tickets',
    label="Tickets d'assistance",
    module='helpdesk',
    queryset=_tickets,
    date_field='created_at',
    columns=[
        Column('number', 'N°'),
        Column('created_at', 'Ouvert le', kind=DATE),
        Column('subject', 'Objet', kind=TEXT),
        Column('contact_name', 'Client', path='contact__name'),
        Column('site_name', 'Site', path='site__designation'),
        Column('contract_number', 'Contrat', path='contract__contract_number'),
        Column('priority', 'Priorité', kind=CHOICE,
               choices=('low', 'normal', 'high', 'urgent')),
        Column('status', 'Statut', kind=CHOICE,
               choices=('new', 'open', 'pending', 'resolved', 'closed')),
        Column('source', 'Origine', kind=CHOICE),
        Column('category', 'Catégorie', kind=TEXT),
        Column('assigned_name', 'Affecté à', path='assigned_to__first_name'),
        Column('is_billable', 'Facturable', kind=BOOLEAN),
        Column('resolved_at', 'Résolu le', kind=DATE),
    ],
    default_columns=('number', 'created_at', 'contact_name', 'priority',
                     'status', 'assigned_name'),
)
