"""Jeux de données du parc automobile."""
from apps.reporting import registry
from apps.reporting.registry import CHOICE, DATE, NUMBER, TEXT, Column


def _evenements(company_id):
    from apps.fleet.models import VehicleEvent

    return VehicleEvent.objects.filter(company_id=company_id).select_related(
        'vehicle', 'supplier')


registry.register(
    key='fleet.events',
    label='Dépenses de véhicules',
    module='fleet',
    queryset=_evenements,
    date_field='date',
    columns=[
        Column('date', 'Date', kind=DATE),
        Column('vehicle_registration', 'Immatriculation', path='vehicle__registration'),
        Column('vehicle_name', 'Véhicule', path='vehicle__name'),
        Column('kind', 'Nature', kind=CHOICE,
               choices=('fuel', 'maintenance', 'repair', 'insurance',
                        'inspection', 'vignette', 'fine', 'other')),
        Column('amount', 'Montant', kind=NUMBER, aggregatable=True),
        Column('liters', 'Litres', kind=NUMBER, aggregatable=True),
        Column('odometer', 'Kilométrage', kind=NUMBER),
        Column('supplier_name', 'Fournisseur', path='supplier__name'),
        Column('note', 'Note', kind=TEXT),
    ],
    default_columns=('date', 'vehicle_registration', 'kind', 'amount'),
)
