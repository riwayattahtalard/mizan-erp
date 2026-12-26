"""Fiches du répertoire ouvertes aux champs propres à la société."""
from apps.customfields import registry

registry.register(
    key='contacts.contact', label='Fiche client / fournisseur',
    model_label='contacts.Contact', module='contacts')
