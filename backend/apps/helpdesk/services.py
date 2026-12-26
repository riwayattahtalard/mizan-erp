"""
Transitions d'un ticket : répondre, résoudre, clôturer, dépêcher.

Les horodatages ne se posent pas dans un serializer. Un ticket dont le
``resolved_at`` est renseigné par le client de l'API est un ticket dont les
statistiques de délai sont fausses — et personne ne s'en aperçoit, parce que
rien ne contredit un chiffre inventé.
"""
from django.db import transaction
from django.utils import timezone


class TicketError(Exception):
    """Transition impossible."""


def mark_responded(ticket, user=None):
    """Enregistre la première réponse. Sans effet si elle a déjà eu lieu.

    C'est cette date qui décide du respect de l'engagement de réponse : la
    réécrire à chaque message rendrait le délai toujours tenu.
    """
    if ticket.first_response_at is not None:
        return ticket
    ticket.first_response_at = timezone.now()
    if ticket.status == 'new':
        ticket.status = 'open'
    if user is not None and ticket.assigned_to_id is None:
        ticket.assigned_to = user
    ticket.save(update_fields=[
        'first_response_at', 'status', 'assigned_to', 'updated_at'])
    return ticket


def resolve(ticket, user=None, resolution=''):
    if ticket.status == 'closed':
        raise TicketError('Ce ticket est clôturé.')
    ticket.status = 'resolved'
    ticket.resolved_at = timezone.now()
    ticket.resolution = resolution[:2000] or ticket.resolution
    # Résoudre vaut réponse : un ticket traité sans message intermédiaire ne
    # doit pas compter comme une réponse jamais donnée.
    if ticket.first_response_at is None:
        ticket.first_response_at = ticket.resolved_at
    ticket.save(update_fields=[
        'status', 'resolved_at', 'resolution', 'first_response_at', 'updated_at'])
    return ticket


def close(ticket, user=None):
    ticket.status = 'closed'
    ticket.closed_at = timezone.now()
    if ticket.resolved_at is None:
        ticket.resolved_at = ticket.closed_at
    ticket.save(update_fields=['status', 'closed_at', 'resolved_at', 'updated_at'])
    return ticket


def reopen(ticket, user=None):
    """Rouvre un ticket résolu ou clôturé.

    Les dates de résolution et de clôture sont effacées, mais **pas** les
    échéances d'origine : un ticket rouvert reste jugé sur l'engagement pris à
    sa réception. Remettre le compteur à zéro à chaque réouverture rendrait
    n'importe quel délai tenable.
    """
    if ticket.is_open:
        return ticket
    ticket.status = 'open'
    ticket.resolved_at = None
    ticket.closed_at = None
    ticket.save(update_fields=['status', 'resolved_at', 'closed_at', 'updated_at'])
    return ticket


def change_priority(ticket, priority, user=None):
    """Requalifie le ticket et recalcule ses échéances.

    Sans recalcul, passer un ticket en « urgent » ne change que sa couleur.
    """
    if priority == ticket.priority:
        return ticket
    ticket.priority = priority
    ticket.compute_deadlines()
    ticket.save(update_fields=[
        'priority', 'response_due_at', 'resolution_due_at', 'updated_at'])
    return ticket


@transaction.atomic
def dispatch(ticket, *, date, start_time, end_time, agent_id=None, user=None):
    """Crée l'intervention qui répond au ticket.

    C'est le lien qui manquait : sans lui, un déplacement provoqué par un appel
    n'est rattaché à rien, et le coût réel du support d'un client reste invisible
    au moment de renégocier son contrat.
    """
    from apps.scheduling.models import Appointment

    if ticket.appointment_id:
        raise TicketError('Une intervention est déjà rattachée à ce ticket.')
    if not ticket.site_id:
        raise TicketError("Indiquez le site avant de dépêcher une intervention.")
    # Une intervention sans intervenant n'existe pas dans le planning : mieux
    # vaut le dire ici que laisser remonter une erreur de contrainte.
    if not agent_id:
        raise TicketError("Désignez l'intervenant.")

    intervention = Appointment.objects.create(
        company_id=ticket.company_id,
        client_id=ticket.contact_id,
        site_id=ticket.site_id,
        agent_id=agent_id,
        date=date, start_time=start_time, end_time=end_time,
        notes=f'Ticket {ticket.number} — {ticket.subject}',
        created_by=user,
    )
    ticket.appointment = intervention
    if ticket.status == 'new':
        ticket.status = 'open'
    ticket.save(update_fields=['appointment', 'status', 'updated_at'])
    return intervention


def seed_sla_defaults(company):
    """Crée les engagements de délai de référence pour une société.

    Appelé à la première ouverture de l'écran : la société voit des valeurs
    qu'elle peut ajuster, plutôt qu'un tableau vide qui laisse croire qu'aucun
    délai ne s'applique.
    """
    from apps.helpdesk.models import DELAIS_PAR_DEFAUT, SlaPolicy

    crees = []
    for priorite, (reponse, resolution) in DELAIS_PAR_DEFAUT.items():
        politique, cree = SlaPolicy.objects.get_or_create(
            company=company, priority=priorite,
            defaults={'first_response_hours': reponse,
                      'resolution_hours': resolution})
        if cree:
            crees.append(politique)
    return crees
