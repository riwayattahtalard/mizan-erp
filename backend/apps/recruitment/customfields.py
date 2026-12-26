"""Candidatures ouvertes aux champs propres à la société (permis, langues…)."""
from apps.customfields import registry

registry.register(
    key='recruitment.application', label='Candidature',
    model_label='recruitment.JobApplication', module='hr')
