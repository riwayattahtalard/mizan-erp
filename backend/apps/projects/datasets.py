"""Jeux de données des projets et du temps."""
from apps.reporting import registry
from apps.reporting.registry import BOOLEAN, DATE, NUMBER, TEXT, Column


def _temps(company_id):
    from apps.projects.models import TimeEntry

    return TimeEntry.objects.filter(company_id=company_id).select_related(
        'project', 'project__client', 'user', 'task')


registry.register(
    key='projects.time',
    label='Temps passé',
    module='projects',
    queryset=_temps,
    date_field='date',
    columns=[
        Column('date', 'Date', kind=DATE),
        Column('user_name', 'Collaborateur', path='user__first_name'),
        Column('project_name', 'Projet', path='project__name'),
        Column('client_name', 'Client', path='project__client__name'),
        Column('minutes', 'Minutes', kind=NUMBER, aggregatable=True),
        Column('is_billable', 'Facturable', kind=BOOLEAN),
        Column('note', 'Note', kind=TEXT),
    ],
    default_columns=('date', 'user_name', 'project_name', 'minutes', 'is_billable'),
)
