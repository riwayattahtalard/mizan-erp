"""Véhicules automatisables : c'est ici que se règlent les rappels d'échéance.

Le déclencheur de date sur l'assurance ou la visite technique remplace le
post-it sur le tableau de bord — « trente jours avant, prévenir le responsable ».
"""
from apps.automations import registry
from apps.automations.registry import BOOLEAN, CHOICE, DATE, NUMBER, TEXT, Field

registry.register(
    key='fleet.vehicle',
    label='Véhicule',
    model_label='fleet.Vehicle',
    fields=[
        Field('status', 'Statut', CHOICE, choices=(
            'active', 'maintenance', 'sold', 'scrapped'), writable=True),
        Field('kind', 'Type', TEXT),
        Field('registration', 'Immatriculation', TEXT),
        Field('odometer', 'Kilométrage', NUMBER),
        Field('insurance_expiry', "Fin d'assurance", DATE),
        Field('inspection_expiry', 'Fin de visite technique', DATE),
        Field('vignette_expiry', 'Fin de vignette', DATE),
        Field('assigned_to_id', 'Conducteur', NUMBER),
        Field('notes', 'Notes', TEXT, writable=True),
    ],
    describe=lambda o: o.label,
    owner=lambda o: o.assigned_to,
    url=lambda o: f'/parc/{o.pk}',
)
