"""
Registre des objets automatisables.

Chaque application déclare, dans son fichier ``automations.py``, ce qu'une règle
a le droit de regarder et de modifier. Les champs sont énumérés explicitement
plutôt que déduits du modèle : une introspection automatique exposerait le RIB
d'un employé ou le jeton d'un portail dans le sélecteur de conditions, et
personne ne s'en apercevrait avant qu'une règle ne les envoie par e-mail.
"""
from dataclasses import dataclass, field as dc_field
from typing import Callable, Optional

from apps.core.registry import ModelTarget, Registry

# Natures de champ, qui déterminent les opérateurs proposés et la saisie de la
# valeur dans l'interface.
TEXT = 'text'
NUMBER = 'number'
DATE = 'date'
BOOLEAN = 'boolean'
CHOICE = 'choice'


@dataclass(frozen=True)
class Field:
    name: str
    label: str
    kind: str = TEXT
    # Valeurs possibles pour un champ à choix : c'est ce qui permet à
    # l'interface de proposer « Payée » plutôt que d'exiger de taper « paid ».
    choices: tuple = ()
    # Un champ non modifiable ne peut servir qu'en condition. Tout ce qui
    # engage la société — un montant, un numéro légal, un statut comptable —
    # doit le rester : une règle mal réglée ne doit pas pouvoir réécrire une
    # facture validée.
    writable: bool = False


@dataclass(frozen=True)
class Automatable(ModelTarget):
    fields: tuple = dc_field(default_factory=tuple)
    # Libellé lisible de l'objet, pour les notifications et le journal.
    describe: Optional[Callable] = None
    # Personne concernée en premier lieu (commercial, responsable de dossier) :
    # cible de l'action « prévenir le responsable ».
    owner: Optional[Callable] = None
    url: Optional[Callable] = None

    def field(self, name):
        for f in self.fields:
            if f.name == name:
                return f
        return None

    def owner_of(self, obj):
        return self.owner(obj) if self.owner else None


_registry = Registry()


def register(key, label, model_label, fields=(), **kwargs):
    return _registry.add(Automatable(
        key=key, label=label, model_label=model_label,
        fields=tuple(fields), **kwargs))


def get(key):
    return _registry.get(key)


def all_targets():
    return _registry.all()


def for_instance(obj):
    return _registry.for_model(obj)
