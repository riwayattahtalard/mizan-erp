"""Jeux de données du terrain."""
from apps.reporting import registry
from apps.reporting.registry import BOOLEAN, CHOICE, DATE, TEXT, Column


def _passages(company_id):
    from apps.scheduling.models import Appointment

    return Appointment.objects.filter(company_id=company_id).select_related(
        'client', 'site', 'agent')


registry.register(
    key='scheduling.appointments',
    label='Passages et interventions',
    module='passages',
    queryset=_passages,
    date_field='date',
    columns=[
        Column('date', 'Date', kind=DATE),
        Column('client_name', 'Client', path='client__name'),
        Column('site_name', 'Site', path='site__designation'),
        Column('agent_name', 'Intervenant', path='agent__first_name'),
        Column('status', 'Statut', kind=CHOICE),
        Column('start_time', 'Début', kind=TEXT),
        Column('end_time', 'Fin', kind=TEXT),
        Column('notes', 'Notes', kind=TEXT),
    ],
    default_columns=('date', 'client_name', 'site_name', 'agent_name', 'status'),
)
