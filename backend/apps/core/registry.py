"""
Socle des registres déclaratifs (commentaires, automatisations, validations,
champs personnalisés, rapports).

Chaque capacité garde son propre registre — ce qu'on y déclare diffère, et la
liste explicite reste la garantie de sécurité de chacune. Ce qui était recopié
à l'identique vit ici : le stockage par clé et par modèle, la résolution
paresseuse du modèle, le libellé et le lien d'un objet.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class ModelTarget:
    """Un modèle déclaré dans un registre, désigné par ``'app_label.Model'``."""

    key: str
    label: str
    # Résolu paresseusement pour ne pas importer les modèles métier au
    # chargement du registre.
    model_label: str

    @property
    def model(self):
        from django.apps import apps as django_apps

        return django_apps.get_model(self.model_label)

    def describe_obj(self, obj):
        describe = getattr(self, 'describe', None)
        if describe is not None:
            return str(describe(obj))[:250]
        return f'{self.label} #{obj.pk}'

    def url_for(self, obj):
        url = getattr(self, 'url', None)
        return url(obj) if url else ''


class Registry:
    """Entrées indexées par clé et, pour les ``ModelTarget``, par modèle."""

    def __init__(self):
        self._by_key = {}
        self._by_model = {}

    def add(self, item):
        """Enregistre ``item`` (idempotent : un rechargement remplace)."""
        self._by_key[item.key] = item
        model_label = getattr(item, 'model_label', None)
        if model_label:
            self._by_model[model_label.lower()] = item
        return item

    def get(self, key):
        return self._by_key.get(key)

    def all(self):
        return sorted(self._by_key.values(), key=lambda item: item.label)

    def for_model(self, model_or_instance):
        meta = model_or_instance._meta
        return self._by_model.get(f'{meta.app_label}.{meta.object_name}'.lower())
