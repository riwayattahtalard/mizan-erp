"""Véhicules ouverts à la discussion : incidents, consignes, sinistres."""
from apps.comments import registry

registry.register(
    key='fleet.vehicle', label='Véhicule',
    model_label='fleet.Vehicle', module='fleet',
    describe=lambda o: o.label,
    url=lambda o: f'/parc/{o.pk}')
