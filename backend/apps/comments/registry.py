"""
Registre des fiches ouvertes à la discussion.

Une application déclare, dans son fichier ``comments.py``, les objets sur
lesquels on peut ouvrir un fil. La liste est explicite pour une raison de
sécurité : le droit de commenter est le droit de **lire** — un fil de
discussion sur un bulletin de paie exposerait le salaire dans une notification.
Chaque déclaration nomme donc aussi le module dont dépend l'accès.
"""
from dataclasses import dataclass
from typing import Callable, Optional

from apps.core.registry import ModelTarget, Registry


@dataclass(frozen=True)
class Commentable(ModelTarget):
    # Module de l'application dont dépend l'accès (apps.users.modules). Un
    # utilisateur restreint qui n'a pas ce module ne voit pas le fil, même s'il
    # devine l'identifiant de l'objet.
    module: str = ''
    describe: Optional[Callable] = None
    url: Optional[Callable] = None
    # Sections qui ouvrent aussi la fiche, sur une partie seulement des
    # enregistrements : ``extra_scope(queryset)`` restreint à cette partie.
    # Exemple : « Entreprises » voit les contacts personnes morales.
    extra_modules: tuple = ()
    extra_scope: Optional[Callable] = None


_registry = Registry()


def register(key, label, model_label, module, **kwargs):
    return _registry.add(Commentable(
        key=key, label=label, model_label=model_label, module=module, **kwargs))


def get(key):
    return _registry.get(key)


def all_targets():
    return _registry.all()


def for_instance(obj):
    return _registry.for_model(obj)
