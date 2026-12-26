"""Véhicules ouverts aux champs propres à la société (n° de carte carburant…)."""
from apps.customfields import registry

registry.register(
    key='fleet.vehicle', label='Véhicule',
    model_label='fleet.Vehicle', module='fleet')
