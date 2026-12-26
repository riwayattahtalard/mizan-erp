"""
Registre des fiches extensibles.

Une application déclare, dans son fichier ``customfields.py``, les fiches sur
lesquelles une société peut ajouter ses propres champs. Sans cette liste
explicite, l'écran de paramétrage proposerait n'importe quel modèle de la base
— y compris les tables techniques — et le premier champ ajouté sur un modèle
inadapté serait impossible à retirer proprement.

Une fiche n'est extensible que si son modèle porte une colonne ``custom_data``
(voir ``CustomDataModel``) : c'est là que les valeurs sont écrites, avec
l'enregistrement lui-même plutôt que dans une table à part.
"""
from dataclasses import dataclass

from apps.core.registry import ModelTarget, Registry


@dataclass(frozen=True)
class Target(ModelTarget):
    """Une fiche que la société peut enrichir (clé 'contacts.contact')."""

    # Section de l'application, pour regrouper l'écran de paramétrage.
    module: str = ''


_registry = Registry()


def register(key, label, model_label, module=''):
    return _registry.add(Target(key=key, label=label, model_label=model_label, module=module))


def get(key):
    return _registry.get(key)


def all_targets():
    return _registry.all()


def for_model(model):
    return _registry.for_model(model)
