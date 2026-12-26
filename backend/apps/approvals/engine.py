"""
Moteur de validation : sélection de la politique, avancement, décisions.

Tout passe par ``submit`` et ``decide``. Les applications métier n'écrivent
jamais directement dans ``ApprovalRequest`` — sinon les règles d'éligibilité,
l'avancement d'étape et les effets de bord finiraient réimplémentés à chaque
point d'appel, chacun avec ses propres oublis.

Contrat de ``submit`` : renvoie ``None`` quand aucune politique ne s'applique.
L'appelant enchaîne alors son traitement normal. C'est ce qui rend le moteur
invisible chez les sociétés qui n'en veulent pas.
"""
import logging

from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.utils import timezone

from apps.approvals import hierarchy, registry
from apps.notifications.push import send_to_users
from apps.approvals.models import (
    ApprovalDecision, ApprovalPolicy, ApprovalRequest, ApprovalStep,
)

logger = logging.getLogger(__name__)


class ApprovalError(Exception):
    """Opération de validation irrecevable."""


# --------------------------------------------------------------------------
# Sélection de la politique
# --------------------------------------------------------------------------

def policy_for(obj, company_id=None):
    """Politique applicable à ce document, ou ``None``.

    La priorité décroissante départage les politiques qui se recouvrent : une
    règle spécifique « au-delà de 50 000 DT » doit passer devant la règle
    générale « tout achat », quel que soit leur ordre de création.
    """
    doc = registry.for_instance(obj)
    if doc is None:
        return None

    company_id = company_id or getattr(obj, 'company_id', None)
    if not company_id:
        return None

    amount = doc.amount_of(obj)
    candidates = (
        ApprovalPolicy.objects
        .filter(company_id=company_id, document_type=doc.key, is_active=True)
        .prefetch_related('steps')
        .order_by('-priority', 'id')
    )
    for policy in candidates:
        if policy.matches(obj, amount) and policy.steps.exists():
            return policy
    return None


def requires_approval(obj, company_id=None):
    """Ce document déclencherait-il un circuit s'il était soumis maintenant ?"""
    return policy_for(obj, company_id) is not None


# --------------------------------------------------------------------------
# Consultation
# --------------------------------------------------------------------------

def request_for(obj, state='pending'):
    """Demande portant sur ce document, filtrée par état si demandé."""
    qs = ApprovalRequest.objects.filter(
        content_type=ContentType.objects.get_for_model(obj), object_id=obj.pk)
    if state:
        qs = qs.filter(state=state)
    return qs.order_by('-id').first()


def is_blocked(obj):
    """Le document attend-il une décision ?

    À interroger avant toute action qui ferait avancer le document malgré un
    circuit en cours — c'est le seul garde-fou entre « soumis à validation » et
    « envoyé quand même ».
    """
    return request_for(obj) is not None


def _active_members(company_id, *, user_ids=None, role=None):
    """Comptes actifs de la société, filtrés par identifiants ou par rôle.

    Le filtre d'activité n'est pas cosmétique : une personne nommée dans un
    circuit puis sortie de la société ne doit plus rien pouvoir approuver.
    """
    from apps.users.models import UserCompanyRole

    if user_ids is not None and not user_ids:
        return set()

    qs = UserCompanyRole.objects.filter(company_id=company_id, is_active=True)
    if user_ids is not None:
        qs = qs.filter(user_id__in=user_ids)
    if role:
        qs = qs.filter(role=role)
    return set(qs.values_list('user_id', flat=True))


def eligible_approver_ids(approval, step=None):
    """Utilisateurs habilités à se prononcer sur l'étape en cours.

    Un rôle désigne tous ses titulaires actifs : partir en congé ne doit pas
    bloquer une commande. Le mode hiérarchique désigne une seule personne et
    retombe sur l'approbateur de secours si l'organigramme ne permet pas de la
    trouver. Le demandeur est écarté sauf autorisation explicite de l'étape.
    """
    step = step or approval.current_step
    if step is None:
        return set()

    if step.approver_type == 'user':
        ids = _active_members(
            approval.company_id,
            user_ids={step.approver_user_id} if step.approver_user_id else set())
    elif step.approver_type == 'manager':
        ids = _active_members(
            approval.company_id,
            user_ids=hierarchy.manager_user_ids(
                approval.company_id, approval.requested_by_id, step.manager_level))
        if not ids and step.fallback_role:
            ids = _active_members(approval.company_id, role=step.fallback_role)
    else:
        ids = _active_members(approval.company_id, role=step.approver_role)

    if not step.allow_self_approval and approval.requested_by_id:
        ids.discard(approval.requested_by_id)
    return ids


def is_stalled(approval):
    """L'étape en cours n'a aucun approbateur atteignable.

    À exposer dans l'interface : une demande sans approbateur possible reste en
    attente pour toujours, et personne ne la réclame — c'est exactement le genre
    d'impasse qu'on ne découvre qu'au moment où quelqu'un s'étonne du retard.
    """
    return approval.is_open and not eligible_approver_ids(approval)


def can_decide(approval, user):
    """``user`` peut-il trancher l'étape en cours ?

    Les administrateurs de la société ne sont volontairement pas court-circuités
    ici : un circuit qu'un administrateur peut contourner à volonté ne prouve
    rien lors d'un contrôle. Pour débloquer une demande, on l'annule — et
    l'annulation, elle, se voit.
    """
    if not approval.is_open or not user or not user.is_authenticated:
        return False
    return user.id in eligible_approver_ids(approval)


def pending_for(user, company_id):
    """Demandes en attente sur lesquelles ``user`` doit se prononcer.

    Filtrées en Python plutôt qu'en SQL : l'éligibilité dépend du rôle courant
    et de l'auto-validation, deux règles qui ne se traduisent pas en une seule
    requête lisible. Le volume — les demandes ouvertes d'une société — reste
    petit par nature.
    """
    ouvertes = (
        ApprovalRequest.objects
        .filter(company_id=company_id, state='pending')
        .select_related('policy', 'requested_by', 'content_type')
        .prefetch_related('policy__steps')
    )
    return [a for a in ouvertes if can_decide(a, user)]


# --------------------------------------------------------------------------
# Cycle de vie
# --------------------------------------------------------------------------

@transaction.atomic
def submit(obj, user=None, company_id=None):
    """Ouvre un circuit sur ce document, s'il en faut un.

    Renvoie la demande créée, la demande déjà en cours si le document en a une,
    ou ``None`` quand aucune politique ne s'applique — auquel cas l'appelant
    poursuit son traitement normal.
    """
    en_cours = request_for(obj)
    if en_cours is not None:
        return en_cours

    policy = policy_for(obj, company_id)
    if policy is None:
        return None

    doc = registry.for_instance(obj)
    premiere = policy.steps.order_by('order').first()

    approval = ApprovalRequest.objects.create(
        company_id=company_id or obj.company_id,
        content_type=ContentType.objects.get_for_model(obj),
        object_id=obj.pk,
        document_type=doc.key,
        policy=policy,
        state='pending',
        current_order=premiere.order,
        amount=doc.amount_of(obj),
        label=doc.describe_obj(obj),
        requested_by=user,
    )
    _notify_step(approval, obj)
    return approval


@transaction.atomic
def decide(approval, user, decision, comment=''):
    """Enregistre une décision et fait avancer — ou terminer — le circuit.

    Un refus est définitif à n'importe quel rang : faire poursuivre le circuit
    après un refus reviendrait à demander aux étapes suivantes de se prononcer
    sur un document déjà écarté.
    """
    if decision not in ('approved', 'rejected'):
        raise ApprovalError('Décision inconnue.')

    # Verrou de ligne : deux approbateurs du même rôle peuvent cliquer en même
    # temps, et la seconde décision ne doit pas rejouer les effets de bord.
    approval = ApprovalRequest.objects.select_for_update().get(pk=approval.pk)
    if not approval.is_open:
        raise ApprovalError('Cette demande a déjà été tranchée.')

    step = approval.current_step
    if step is None:
        raise ApprovalError("La politique de cette demande n'a plus d'étape à ce rang.")
    if not can_decide(approval, user):
        raise ApprovalError("Vous n'êtes pas habilité à trancher cette étape.")

    ApprovalDecision.objects.create(
        request=approval, step=step, step_order=step.order,
        approver=user, decision=decision, comment=(comment or '')[:500],
    )

    if decision == 'rejected':
        _close(approval, 'rejected')
        return approval

    suivante = (
        ApprovalStep.objects
        .filter(policy_id=approval.policy_id, order__gt=step.order)
        .order_by('order').first()
    )
    if suivante is not None:
        approval.current_order = suivante.order
        approval.save(update_fields=['current_order', 'updated_at'])
        _notify_step(approval, approval.target)
        return approval

    _close(approval, 'approved')
    return approval


@transaction.atomic
def cancel(approval, user=None, comment=''):
    """Retire une demande du circuit sans la trancher.

    Sert quand le document lui-même est abandonné, ou quand une demande reste
    bloquée faute d'approbateur disponible. L'annulation n'exécute aucun effet
    de bord : le document reste où il était.
    """
    approval = ApprovalRequest.objects.select_for_update().get(pk=approval.pk)
    if not approval.is_open:
        raise ApprovalError('Cette demande a déjà été tranchée.')

    approval.state = 'cancelled'
    approval.decided_at = timezone.now()
    approval.save(update_fields=['state', 'decided_at', 'updated_at'])
    _notify_requester(approval, 'cancelled', user, comment)
    return approval


def cancel_for(obj, user=None):
    """Annule la demande en cours d'un document, s'il y en a une."""
    en_cours = request_for(obj)
    return cancel(en_cours, user) if en_cours is not None else None


# --------------------------------------------------------------------------
# Interne
# --------------------------------------------------------------------------

def _close(approval, state):
    approval.state = state
    approval.decided_at = timezone.now()
    approval.save(update_fields=['state', 'decided_at', 'updated_at'])

    doc = registry.get(approval.document_type)
    cible = approval.target
    if doc is not None and cible is not None:
        hook = doc.on_approved if state == 'approved' else doc.on_rejected
        if hook is not None:
            # Volontairement dans la transaction de la décision : si l'effet
            # échoue, la décision n'est pas enregistrée non plus. Une commande
            # « approuvée mais jamais envoyée » serait pire que le refus.
            hook(cible, approval)

    _notify_requester(approval, state)


def _notify_step(approval, obj):
    """Prévient les approbateurs du rang courant."""
    from apps.notifications.models import NotificationPriority, NotificationType
    from apps.notifications.services import NotificationService
    from apps.users.models import User

    ids = eligible_approver_ids(approval)
    if not ids:
        # Une étape sans approbateur laisserait la demande en attente
        # indéfiniment, sans que personne ne sache pourquoi.
        logger.warning(
            "Validation %s : aucun approbateur éligible au rang %s",
            approval.pk, approval.current_order)
        return

    doc = registry.get(approval.document_type)
    montant = f' — {approval.amount:.3f} DT' if approval.amount is not None else ''
    titre = 'Validation demandée'
    message = f'{approval.label}{montant}'
    approbateurs = list(User.objects.filter(id__in=ids))
    NotificationService.create_for_users(
        recipients=approbateurs,
        company=approval.company,
        title=titre,
        message=message,
        notification_type=NotificationType.APPROVAL_REQUESTED,
        priority=NotificationPriority.HIGH,
        related_object=approval,
        action_url=doc.url_for(obj) if (doc and obj) else '',
        created_by=approval.requested_by,
    )
    # La cloche du web ne suffit pas : un approbateur en déplacement ne la voit
    # pas, et la demande attend. L'envoi push est explicite parce que le canal
    # interne de NotificationService ne pousse rien (gabarit inachevé).
    send_to_users(approbateurs, titre, message,
                  data={'type': 'approval_request', 'approval_id': approval.pk,
                        'document_type': approval.document_type})


def _notify_requester(approval, state, user=None, comment=''):
    """Informe le demandeur de l'issue."""
    if not approval.requested_by_id:
        return

    from apps.notifications.models import NotificationPriority, NotificationType
    from apps.notifications.services import NotificationService

    libelles = {
        'approved': 'approuvée', 'rejected': 'refusée', 'cancelled': 'annulée',
    }
    titre = f'Demande {libelles.get(state, state)}'
    message = f'{approval.label} — {libelles.get(state, state)}. {comment}'.strip()
    NotificationService.create_notification(
        recipient=approval.requested_by,
        company=approval.company,
        title=titre,
        message=message,
        notification_type=NotificationType.APPROVAL_DECIDED,
        priority=(NotificationPriority.HIGH if state == 'rejected'
                  else NotificationPriority.MEDIUM),
        related_object=approval,
        created_by=user,
    )
    # Même raison que pour les approbateurs : le demandeur est le plus souvent
    # sur le terrain, avec son téléphone et sans la cloche du web sous les yeux.
    send_to_users([approval.requested_by], titre, message,
                  data={'type': 'approval_decided', 'approval_id': approval.pk,
                        'state': state})
