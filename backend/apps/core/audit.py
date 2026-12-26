"""
Traçabilité automatique des écritures métier.

``ActivityLog`` existait déjà et était bien conçu — société, utilisateur, objet
générique, adresse IP, agent. Mais il était alimenté **à la main**, vue par
vue : présent sur les contacts et les factures, absent de la paie, des projets,
du CRM, du fiscal et du stock. Autrement dit, modifier un bulletin de paie ou
un barème d'IRPP ne laissait aucune trace, là où créer un contact en laissait
une.

Pour un produit qui tient la comptabilité et la paie d'un tiers, la
traçabilité ne peut pas dépendre de la discipline de celui qui écrit la vue.
Ce module la rend **structurelle** : un signal sur les modèles suivis, et
l'auteur de la requête retrouvé par un middleware.

Deux limites assumées :

- **On ne trace pas tout.** Un journal qui enregistre chaque lecture et chaque
  ligne de facture devient illisible et coûteux, et le vrai signal s'y noie.
  Seuls sont suivis les objets dont la modification engage la société : paie,
  écritures, barèmes, droits, contrats, documents.
- **On ne trace pas les imports.** Un import Odoo de 25 000 factures n'a pas à
  produire 25 000 lignes de journal ; il se trace une fois, en tant qu'import.
"""
import logging
import threading

from django.apps import apps as django_apps
from django.db.models.signals import post_save, post_delete
from django.dispatch import receiver

logger = logging.getLogger(__name__)

# Requête courante, posée par le middleware et lue par les signaux. Un
# thread-local est le seul moyen de relier une écriture ORM à son auteur sans
# faire passer la requête à travers toute la pile métier.
_local = threading.local()

# Modèles suivis : « app.Modele » -> libellé lisible dans le journal.
#
# Le critère est simple : une modification de cet objet engage-t-elle la
# société vis-à-vis d'un tiers — salarié, client, administration ? Si oui, elle
# doit pouvoir être justifiée des mois plus tard.
MODELES_SUIVIS = {
    # Paie et RH : ce qui détermine ce que touche un salarié.
    'hr.Payslip': 'bulletin de paie',
    'hr.PayrollPeriod': 'période de paie',
    'hr.IncomeTaxBracket': "barème d'IRPP",
    'hr.SocialContribution': 'cotisation sociale',
    'hr.PayrollSettings': 'paramètres de paie',
    'hr.Employee': 'fiche employé',
    'hr.LeaveRequest': 'demande de congé',
    'hr.AttendanceDay': 'journée de pointage',
    # Comptabilité : ce qui compose les états financiers.
    'accounting.JournalEntry': 'écriture comptable',
    'accounting.LedgerAccount': 'compte du plan comptable',
    'accounting.FixedAsset': 'immobilisation',
    # Fiscal : ce qui part à l'administration.
    'fiscal.TaxRate': 'taux de taxe',
    'fiscal.FiscalYear': 'exercice fiscal',
    # Droits : qui peut faire quoi.
    'users.UserCompanyRole': "rôle d'utilisateur",
    # Engagements et pièces.
    'contracts.Contract': 'contrat',
    'core.Document': 'document',
    'contacts.Convention': 'convention client',
}

ACTIONS = {'created': 'Création', 'updated': 'Modification', 'deleted': 'Suppression'}


def set_request(request):
    _local.request = request


def clear_request():
    _local.request = None


def current_request():
    return getattr(_local, 'request', None)


class AuditRequestMiddleware:
    """Retient la requête en cours pour que les signaux sachent qui écrit."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        set_request(request)
        try:
            return self.get_response(request)
        finally:
            # Les threads sont réutilisés d'une requête à l'autre : ne pas
            # nettoyer ferait attribuer une écriture à l'utilisateur précédent.
            clear_request()


def _libelle(instance):
    return MODELES_SUIVIS.get(
        f'{instance._meta.app_label}.{instance._meta.object_name}')


def _tracer(instance, action):
    from apps.core.models import ActivityLog
    from apps.core.tenant import get_request_company_id

    libelle = _libelle(instance)
    if libelle is None:
        return

    request = current_request()
    user = getattr(request, 'user', None) if request else None
    if user is not None and not getattr(user, 'is_authenticated', False):
        user = None

    company_id = getattr(instance, 'company_id', None)
    if company_id is None and request is not None:
        company_id = get_request_company_id(request)
    if company_id is None or user is None:
        # Écriture hors requête (import, tâche de fond, migration) : ces
        # traitements se journalisent eux-mêmes, à leur maille.
        return

    ActivityLog.objects.create(
        company_id=company_id,
        user=user,
        activity_type='record_changed',
        description=f'{ACTIONS[action]} — {libelle} : {instance}'[:500],
        content_type=None if action == 'deleted' else _content_type(instance),
        object_id=None if action == 'deleted' else instance.pk,
        ip_address=_ip(request),
        user_agent=(request.META.get('HTTP_USER_AGENT', '') if request else '')[:400],
    )


def _content_type(instance):
    from django.contrib.contenttypes.models import ContentType
    return ContentType.objects.get_for_model(instance)


def _ip(request):
    from apps.core.request_ip import client_ip
    return client_ip(request) or None


@receiver(post_save)
def _sur_enregistrement(sender, instance, created, **kwargs):
    if not _libelle(instance):
        return
    try:
        _tracer(instance, 'created' if created else 'updated')
    except Exception:
        # La traçabilité ne doit jamais empêcher l'opération métier : on perd
        # une ligne de journal, pas un bulletin de paie. Mais on le dit.
        logger.exception("Journal d'audit : écriture impossible pour %s", sender)


@receiver(post_delete)
def _sur_suppression(sender, instance, **kwargs):
    if not _libelle(instance):
        return
    try:
        _tracer(instance, 'deleted')
    except Exception:
        logger.exception("Journal d'audit : suppression non tracée pour %s", sender)


def modeles_suivis_manquants():
    """Modèles déclarés dans MODELES_SUIVIS mais absents du projet.

    Sert au contrôle de démarrage : une faute de frappe dans la liste rendrait
    un modèle silencieusement non tracé, ce qui est exactement le défaut que ce
    module corrige.
    """
    manquants = []
    for chemin in MODELES_SUIVIS:
        app_label, nom = chemin.split('.')
        try:
            django_apps.get_model(app_label, nom)
        except LookupError:
            manquants.append(chemin)
    return manquants
