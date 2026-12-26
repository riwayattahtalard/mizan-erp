"""
Registre des jeux de données interrogeables.

Chaque application déclare, dans son fichier ``datasets.py``, ce sur quoi un
utilisateur peut construire un rapport : quels champs, de quelle nature, et à
travers quel filtre de société.

**Rien n'est déduit par introspection**, et c'est la même raison que pour les
champs personnalisés et les automatisations : une découverte automatique
exposerait le RIB d'un employé, le jeton d'un portail ou le mot de passe hashé
d'un compte dans un sélecteur de colonnes, et personne ne s'en apercevrait avant
qu'un rapport ne parte par e-mail.

Le champ déclare aussi **son chemin ORM**, qui peut traverser des relations
(``contact__name``). C'est ce qui permet de proposer « nom du client » sur un
rapport de factures sans dupliquer la donnée.
"""
from dataclasses import dataclass, field as dc_field
from typing import Callable, Optional

from apps.core.registry import Registry

TEXT = 'text'
NUMBER = 'number'
DATE = 'date'
BOOLEAN = 'boolean'
CHOICE = 'choice'


@dataclass(frozen=True)
class Column:
    """Une colonne proposable."""

    key: str
    label: str
    # Chemin ORM. Vide = identique à ``key``.
    path: str = ''
    kind: str = TEXT
    choices: tuple = ()
    # Une colonne agrégeable peut être sommée ou moyennée dans un regroupement.
    # Toutes les colonnes numériques ne le sont pas : additionner des taux de
    # TVA ou des probabilités produit un nombre qui ne veut rien dire.
    aggregatable: bool = False

    @property
    def orm_path(self):
        return self.path or self.key


@dataclass(frozen=True)
class Dataset:
    key: str
    label: str
    # Section dont dépend l'accès : un utilisateur cantonné aux passages ne doit
    # pas pouvoir bâtir un rapport sur la paie.
    module: str
    queryset: Optional[Callable] = None
    columns: tuple = dc_field(default_factory=tuple)
    # Colonnes proposées quand l'utilisateur n'en choisit aucune.
    default_columns: tuple = dc_field(default_factory=tuple)
    # Champ de date par défaut, pour borner une période sans le demander.
    date_field: str = ''

    def column(self, key):
        for colonne in self.columns:
            if colonne.key == key:
                return colonne
        return None

    def base_queryset(self, company_id):
        return self.queryset(company_id)


_registry = Registry()


def register(key, label, module, queryset, columns, default_columns=(), date_field=''):
    return _registry.add(Dataset(
        key=key, label=label, module=module, queryset=queryset,
        columns=tuple(columns), default_columns=tuple(default_columns),
        date_field=date_field))


def get(key):
    return _registry.get(key)


def all_datasets():
    return _registry.all()
