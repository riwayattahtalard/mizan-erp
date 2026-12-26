"""Fiches employé ouvertes aux champs propres à la société.

Attention en usage : les données sensibles (santé, situation personnelle) n'ont
rien à faire ici. Un champ personnalisé ne porte pas de politique de
confidentialité propre — il suit celle de la fiche employé.
"""
from apps.customfields import registry

registry.register(
    key='hr.employee', label='Fiche employé',
    model_label='hr.Employee', module='hr')
