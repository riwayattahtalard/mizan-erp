"""
Inaltérabilité des pièces que la loi oblige à conserver.

Une facture émise, une écriture comptabilisée, un bulletin de paie d'une
période close ne s'effacent pas : ils font partie d'un historique qu'un
contrôle fiscal ou une inspection du travail peut réclamer des années plus
tard. Supprimer la pièce ne corrige rien — elle laisse un trou dans une série
numérotée, ce qui est précisément le signe qu'un contrôleur cherche.

Le produit protégeait déjà les **champs** d'une facture émise
(``Invoice._enforce_immutability``) mais pas son **existence** : rien
n'empêchait un ``DELETE``. Et la paie comme le fiscal n'avaient aucune
protection.

Le principe est le même partout : on ne supprime pas, on **annule** — un avoir
pour une facture, une écriture inverse pour le grand livre, une période
rouverte pour la paie. Ce module refuse la suppression et dit quel geste la
remplace, parce qu'un refus sans issue pousse à contourner.

Ce qui reste supprimable : les brouillons. Un document qui n'a jamais existé
fiscalement n'a rien à conserver, et l'interdire ferait s'accumuler les essais.

**Ce qui produit une écriture comptable n'est volontairement pas dans cette
liste** — grand livre, factures d'achat. Ces objets ont déjà leur protection,
plus fine et mieux placée : le verrou de période
(``Company.accounting_lock_date``). Une écriture d'une période ouverte doit
pouvoir être supprimée et recomptabilisée — c'est ainsi qu'une facture
modifiée met son écriture à jour, et qu'une réouverture d'exercice défait sa
clôture. Interdire toute suppression casserait ce mécanisme sans rien
protéger de plus.

Ce module ne couvre donc que ce qui n'avait **aucune** protection : la paie,
les déclarations fiscales, et l'existence des factures de vente — dont la
série numérotée ne doit pas être trouée, là où seuls les champs étaient
jusqu'ici figés.
"""
import logging

from django.db.models.signals import pre_delete
from django.dispatch import receiver

logger = logging.getLogger(__name__)


class ProtectedRecord(Exception):
    """Suppression refusée : la pièce doit être conservée."""


def _facture_verrouillee(invoice):
    # Un numéro légal a été attribué : la pièce existe fiscalement, elle entre
    # dans une série continue que la suppression trouerait.
    return bool(invoice.invoice_number) and invoice.status != 'draft'


def _reglement_verrouille(payment):
    facture = getattr(payment, 'invoice', None)
    return bool(facture) and _facture_verrouillee(facture)


def _bulletin_verrouille(payslip):
    periode = getattr(payslip, 'period', None)
    return bool(periode) and getattr(periode, 'status', 'open') == 'closed'


def _periode_paie_verrouillee(period):
    return getattr(period, 'status', 'open') == 'closed'


# Modèle -> (prédicat de verrouillage, message expliquant le geste de remplacement)
def _document_conserve(document):
    """Pièce sous obligation de conservation.

    Deux motifs distincts. La **durée de conservation** court jusqu'à une date
    connue d'avance — dix ans pour une pièce comptable. Le **gel probatoire**
    n'a pas d'échéance : il se pose quand un litige ou un contrôle démarre, et
    se lève à la main. Confondre les deux ferait disparaître une pièce au beau
    milieu d'une procédure, parce que sa durée légale était échue.
    """
    return bool(document.is_retained)


PIECES_INALTERABLES = {
    'billing.Invoice': (
        _facture_verrouillee,
        "Cette facture porte un numéro légal : la supprimer ouvrirait un trou "
        "dans la série. Émettez un avoir pour l'annuler.",
    ),
    'billing.Payment': (
        _reglement_verrouille,
        "Ce règlement est rattaché à une facture émise. Enregistrez un "
        "remboursement plutôt que de l'effacer.",
    ),
    'hr.Payslip': (
        _bulletin_verrouille,
        "Ce bulletin appartient à une période de paie close. Rouvrez la "
        "période pour le corriger.",
    ),
    'hr.PayrollPeriod': (
        _periode_paie_verrouillee,
        "Une période de paie close conserve les bulletins remis aux salariés. "
        "Rouvrez-la si une correction est nécessaire.",
    ),
    'core.Document': (
        _document_conserve,
        "Cette pièce est sous obligation de conservation (durée légale ou gel "
        "probatoire). Levez le gel ou attendez l'échéance avant de la supprimer.",
    ),
}


def verrou_de(instance):
    """Prédicat et message pour ce modèle, ou (None, None) s'il est libre."""
    cle = f'{instance._meta.app_label}.{instance._meta.object_name}'
    return PIECES_INALTERABLES.get(cle, (None, None))


def est_protege(instance):
    predicat, _ = verrou_de(instance)
    return bool(predicat and predicat(instance))


@receiver(pre_delete)
def _refuser_suppression(sender, instance, **kwargs):
    predicat, message = verrou_de(instance)
    if predicat is None:
        return
    try:
        verrouille = predicat(instance)
    except Exception:
        # Un prédicat qui échoue (relation manquante, objet à moitié construit)
        # ne doit pas autoriser la suppression par défaut : sur des pièces
        # légales, l'erreur sûre est le refus.
        logger.exception(
            "Contrôle d'inaltérabilité impossible pour %s #%s : suppression refusée",
            sender.__name__, getattr(instance, 'pk', '?'))
        verrouille = True
    if verrouille:
        raise ProtectedRecord(message)


def modeles_proteges_manquants():
    """Entrées de PIECES_INALTERABLES qui ne correspondent à aucun modèle."""
    from django.apps import apps as django_apps

    manquants = []
    for chemin in PIECES_INALTERABLES:
        app_label, nom = chemin.split('.')
        try:
            django_apps.get_model(app_label, nom)
        except LookupError:
            manquants.append(chemin)
    return manquants
