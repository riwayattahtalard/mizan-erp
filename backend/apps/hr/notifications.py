"""Qui prévenir quand une demande de congé bouge.

Séparé de ``leave.py`` à dessein : le service de congés calcule des droits, des
soldes et des journées de présence ; savoir qui prévenir relève de
l'organisation, pas du décompte. La séparation sert aussi de garde-fou —
l'échec d'un envoi ne doit jamais faire échouer une décision déjà écrite.

**Deux envois, pas un.** ``NotificationService`` alimente la cloche du web et le
temps réel WebSocket, mais son ``send_push`` interne est un gabarit inachevé qui
se contente de journaliser : le téléphone ne sonnerait jamais. Le vrai envoi FCM
est donc appelé explicitement ici, comme le fait déjà le planning dans
``apps/scheduling/views.py``. C'est le seul chemin qui fait vibrer un appareil.

**Uniquement le circuit court.** Dès qu'une politique de validation s'applique,
c'est ``apps.approvals.engine`` qui prévient les approbateurs puis le demandeur ;
envoyer aussi d'ici ferait sonner deux fois pour la même demande.
"""
import logging

from apps.notifications.models import NotificationPriority, NotificationType
from apps.notifications.push import send_to_users
from apps.notifications.services import NotificationService

logger = logging.getLogger(__name__)

# À défaut de responsable hiérarchique identifiable, la demande remonte à ceux
# qui peuvent la trancher. Ne prévenir personne serait le pire des cas : la
# demande resterait en attente sans que quiconque sache qu'elle existe.
ROLES_DE_REPLI = ['super_admin', 'company_admin', 'manager']


def _resume(demande):
    return (f'{demande.leave_type.name} — {demande.days_count:g} j du '
            f'{demande.start_date:%d/%m/%Y} au {demande.end_date:%d/%m/%Y}')


def _charge_utile(demande):
    """Données jointes au message, pour que l'application sache où aller."""
    return {
        'type': 'leave_request',
        'leave_request_id': demande.pk,
        'employee_id': demande.employee_id,
        'status': demande.status,
        'start_date': str(demande.start_date),
        'end_date': str(demande.end_date),
    }


def _compte_du_responsable(demande):
    """Compte applicatif du responsable direct, s'il est encore actif ici.

    Un responsable sorti de la société — ou sans compte — ne doit pas absorber
    la notification : renvoyer ``None`` fait retomber l'appelant sur les rôles
    de repli plutôt que d'envoyer dans le vide.
    """
    from apps.users.models import UserCompanyRole

    responsable = demande.employee.manager
    if responsable is None or not responsable.user_id:
        return None

    actif = UserCompanyRole.objects.filter(
        company_id=demande.company_id, user_id=responsable.user_id, is_active=True,
    ).exists()
    return responsable.user if actif else None


def _comptes_de_repli(demande, exclure=None):
    from apps.users.models import UserCompanyRole

    roles = UserCompanyRole.objects.filter(
        company_id=demande.company_id, role__in=ROLES_DE_REPLI, is_active=True,
    ).select_related('user')
    # Dédoublonné par identifiant : une même personne peut porter deux rôles.
    comptes = {r.user_id: r.user for r in roles}
    if exclure is not None:
        comptes.pop(exclure.id, None)
    return list(comptes.values())


def _destinataires_responsables(demande, exclure=None):
    responsable = _compte_du_responsable(demande)
    return [responsable] if responsable else _comptes_de_repli(demande, exclure)


def _diffuser(destinataires, *, demande, titre, message, type_notification,
              priorite, action_url, created_by=None):
    if not destinataires:
        logger.warning(
            'Congé %s : aucun destinataire à prévenir dans la société %s',
            demande.pk, demande.company_id)
        return

    donnees = _charge_utile(demande)
    NotificationService.create_for_users(
        recipients=destinataires,
        company=demande.company,
        title=titre,
        message=message,
        notification_type=type_notification,
        priority=priorite,
        related_object=demande,
        action_url=action_url,
        data=donnees,
        created_by=created_by,
        # Le canal interne n'a pas de gabarit pour ces types et se contenterait
        # de journaliser un envoi qui n'a pas lieu. Le push part juste après.
        auto_send=False,
    )
    send_to_users(destinataires, titre, message, data=donnees)


def notify_submitted(demande):
    """Prévient le responsable qu'une demande attend sa décision."""
    try:
        _diffuser(
            _destinataires_responsables(demande, exclure=demande.requested_by),
            demande=demande,
            titre='Demande de congé',
            message=f'{demande.employee.full_name} — {_resume(demande)}',
            type_notification=NotificationType.LEAVE_REQUESTED,
            priorite=NotificationPriority.HIGH,
            action_url=f'/hr/leaves/{demande.pk}',
            created_by=demande.requested_by,
        )
    except Exception:
        # Une demande enregistrée puis perdue parce que le push a échoué serait
        # bien pire qu'une notification manquante : on trace et on continue.
        logger.exception('Congé %s : notification de dépôt non envoyée', demande.pk)


def notify_decided(demande):
    """Informe le salarié de la décision prise sur sa demande.

    Sans compte applicatif, il n'y a personne à prévenir — un gardien peut être
    payé sans jamais ouvrir l'application. Ce n'est pas une erreur.
    """
    destinataire = demande.employee.user
    if destinataire is None:
        return

    libelles = {'approved': 'approuvée', 'rejected': 'refusée', 'cancelled': 'annulée'}
    etat = libelles.get(demande.status, demande.status)
    message = f'{_resume(demande)} — {etat}.'
    if demande.decision_note:
        message = f'{message} « {demande.decision_note} »'

    try:
        _diffuser(
            [destinataire],
            demande=demande,
            titre=f'Demande de congé {etat}',
            message=message,
            type_notification=NotificationType.LEAVE_DECIDED,
            priorite=NotificationPriority.HIGH,
            action_url='/hr/me/leave',
            created_by=demande.decided_by,
        )
    except Exception:
        logger.exception('Congé %s : notification de décision non envoyée', demande.pk)


def notify_withdrawn(demande, user=None):
    """Prévient le responsable qu'une demande a été retirée par le salarié.

    Sans ce message, il tranche une demande qui n'existe plus : le serveur la
    refuse, et il ne comprend pas pourquoi.
    """
    try:
        _diffuser(
            _destinataires_responsables(demande, exclure=user),
            demande=demande,
            titre='Demande de congé retirée',
            message=f'{demande.employee.full_name} — {_resume(demande)}',
            type_notification=NotificationType.LEAVE_CANCELLED,
            priorite=NotificationPriority.MEDIUM,
            action_url='/hr/leaves',
            created_by=user,
        )
    except Exception:
        logger.exception('Congé %s : notification de retrait non envoyée', demande.pk)
