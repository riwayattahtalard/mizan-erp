"""
Registre des documents soumis à validation.

Chaque application déclare ses documents dans un fichier ``approvals.py`` chargé
au démarrage (voir ``ApprovalsConfig.ready``). Un document déclare *ce qu'il
vaut* et *ce qui doit se produire* une fois la décision prise ; le moteur, lui,
ne sait rien d'autre.

    register(
        key='purchasing.purchase_order',
        label="Bon de commande fournisseur",
        model_label='purchasing.PurchaseOrder',
        amount=lambda o: o.total_amount,
        describe=lambda o: f"BC {o.order_number} — {o.supplier.name}",
        on_approved=_envoyer,
    )

Cette indirection est ce qui rend le moteur réutilisable : le jour où les notes
de frais, les avoirs ou les écritures d'OD passent en validation, il n'y a rien
à modifier ici.
"""
from dataclasses import dataclass
from decimal import Decimal
from typing import Callable, Optional

from apps.core.registry import ModelTarget, Registry


@dataclass(frozen=True)
class DocumentType(ModelTarget):
    """Un type de document validable."""

    # Montant engagé, qui sert à choisir la politique applicable. ``None`` pour
    # un document sans montant (un congé, une habilitation) : les politiques à
    # seuil ne s'y appliquent alors jamais.
    amount: Optional[Callable] = None
    # Libellé figé au moment de la demande, pour qu'une décision reste lisible
    # même si le document change ensuite.
    describe: Optional[Callable] = None
    # Effets de la décision finale. Le moteur les appelle dans la transaction
    # de la décision : une exception annule la décision.
    on_approved: Optional[Callable] = None
    on_rejected: Optional[Callable] = None
    # Lien profond pour la notification envoyée aux approbateurs.
    action_url: Optional[Callable] = None

    def amount_of(self, obj):
        if self.amount is None:
            return None
        value = self.amount(obj)
        return None if value is None else Decimal(value)

    def url_for(self, obj):
        return self.action_url(obj) if self.action_url else ''


_registry = Registry()


def register(key, label, model_label, **kwargs):
    """Déclare un type de document validable. Idempotent au rechargement."""
    return _registry.add(DocumentType(key=key, label=label, model_label=model_label, **kwargs))


def get(key):
    """Type déclaré sous cette clé, ou ``None`` si l'application est absente."""
    return _registry.get(key)


def all_types():
    return _registry.all()


def choices():
    return [(d.key, d.label) for d in all_types()]


def for_instance(obj):
    """Type déclaré pour ce modèle, ou ``None`` s'il n'est pas validable."""
    return _registry.for_model(obj)
