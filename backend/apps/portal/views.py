"""
Portail client — au-delà de la facture.

Le portail lisait les factures et signait les devis. Il lui manquait ce qui fait
qu'un client y revient : savoir où en est sa demande, ce que couvre son contrat,
quand quelqu'un est passé. Sans cela, le lien s'ouvre une fois puis s'oublie, et
le standard continue de sonner.

**Le portail écrit désormais** — un client peut ouvrir un ticket et y répondre.
Trois précautions en découlent : les écritures sont limitées en débit, ne créent
que des objets rattachés au contact du jeton, et n'exposent que les messages
explicitement rendus publics.
"""
from django.contrib.contenttypes.models import ContentType
from django.db.models import Q
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from apps.comments.models import Comment
from apps.contracts.models import Contract
from apps.core.models import Document
from apps.helpdesk.models import Ticket
from apps.portal.access import contact_from_token, refus
from apps.scheduling.models import Appointment


class PortalWriteThrottle(ScopedRateThrottle):
    """Débit des écritures publiques.

    Le jeton n'est pas un mot de passe : quiconque le détient écrit. Sans
    limite, un lien qui fuite permet de remplir la file d'assistance en quelques
    minutes — le premier dégât n'est pas la fuite de données mais le bruit.
    """
    scope = 'portal_write'


def _serialiser_ticket(ticket, avec_messages=False):
    donnees = {
        'id': ticket.id,
        'number': ticket.number,
        'subject': ticket.subject,
        'description': ticket.description,
        'status': ticket.status,
        'status_display': ticket.get_status_display(),
        'priority_display': ticket.get_priority_display(),
        'created_at': ticket.created_at,
        'resolved_at': ticket.resolved_at,
        'resolution': ticket.resolution if not ticket.is_open else '',
        'site': ticket.site.designation if ticket.site_id else '',
    }
    if avec_messages:
        donnees['messages'] = _messages_publics(ticket)
    return donnees


def _messages_publics(ticket):
    """Fil visible du client : uniquement ce qui a été rendu public.

    Le défaut inverse — publier sauf mention contraire — enverrait un jour au
    client une remarque interne sur son dossier. Ici, l'oubli est silencieux et
    sans conséquence.
    """
    messages = (Comment.objects
                .filter(content_type=ContentType.objects.get_for_model(Ticket),
                        object_id=ticket.pk, is_internal=False, deleted_at__isnull=True)
                .select_related('author', 'author_contact')
                .order_by('created_at'))
    return [{
        'id': m.id,
        'body': m.body,
        'author': m.author_label,
        'from_client': m.is_from_client,
        'created_at': m.created_at,
    } for m in messages]


# --------------------------------------------------------------------------
# Assistance
# --------------------------------------------------------------------------
@api_view(['GET', 'POST'])
@permission_classes([AllowAny])
@throttle_classes([PortalWriteThrottle])
def portal_tickets(request, token):
    """Demandes du client : les consulter, en ouvrir une."""
    contact = contact_from_token(token)
    if contact is None:
        return refus()

    if request.method == 'GET':
        tickets = (Ticket.objects.filter(contact=contact)
                   .select_related('site').order_by('-created_at'))
        return Response([_serialiser_ticket(t) for t in tickets])

    sujet = (request.data.get('subject') or '').strip()
    if not sujet:
        return Response({'error': "Indiquez l'objet de votre demande."},
                        status=status.HTTP_400_BAD_REQUEST)

    ticket = Ticket.objects.create(
        company=contact.company,
        contact=contact,
        subject=sujet[:200],
        description=(request.data.get('description') or '')[:5000],
        # La priorité n'est jamais celle que le client réclame : l'engagement de
        # délai est un engagement de l'entreprise, pas une case à cocher par le
        # demandeur. Elle sera requalifiée à la prise en charge.
        priority='normal',
        source='portal',
    )
    return Response(_serialiser_ticket(ticket, avec_messages=True),
                    status=status.HTTP_201_CREATED)


@api_view(['GET'])
@permission_classes([AllowAny])
def portal_ticket_detail(request, token, ticket_id):
    contact = contact_from_token(token)
    if contact is None:
        return refus()
    ticket = Ticket.objects.filter(pk=ticket_id, contact=contact).first()
    if ticket is None:
        return refus()
    return Response(_serialiser_ticket(ticket, avec_messages=True))


@api_view(['POST'])
@permission_classes([AllowAny])
@throttle_classes([PortalWriteThrottle])
def portal_ticket_reply(request, token, ticket_id):
    """Réponse du client sur son ticket.

    Le message rouvre un ticket résolu : un client qui écrit après coup est un
    client dont le problème n'était pas réglé, et laisser le ticket clos ferait
    disparaître sa relance de la file.
    """
    contact = contact_from_token(token)
    if contact is None:
        return refus()

    ticket = Ticket.objects.filter(pk=ticket_id, contact=contact).first()
    if ticket is None:
        return refus()

    texte = (request.data.get('body') or '').strip()
    if not texte:
        return Response({'error': 'Message vide.'}, status=status.HTTP_400_BAD_REQUEST)

    Comment.objects.create(
        company=ticket.company,
        content_type=ContentType.objects.get_for_model(Ticket),
        object_id=ticket.pk,
        target_key='helpdesk.ticket',
        author_contact=contact,
        body=texte[:5000],
        is_internal=False,
    )

    if ticket.status in ('resolved', 'closed'):
        from apps.helpdesk import services

        services.reopen(ticket)
    elif ticket.status == 'pending':
        ticket.status = 'open'
        ticket.save(update_fields=['status', 'updated_at'])

    ticket.refresh_from_db()
    return Response(_serialiser_ticket(ticket, avec_messages=True))


# --------------------------------------------------------------------------
# Contrats, interventions, pièces
# --------------------------------------------------------------------------
@api_view(['GET'])
@permission_classes([AllowAny])
def portal_contracts(request, token):
    """Ce que couvre l'engagement — la question qui revient le plus souvent."""
    contact = contact_from_token(token)
    if contact is None:
        return refus()

    contrats = (Contract.objects.filter(contact=contact)
                .exclude(status='draft').order_by('-start_date'))
    return Response([{
        'id': c.id,
        'number': c.contract_number,
        'title': c.title,
        'type': c.get_contract_type_display() if c.contract_type else '',
        'start_date': c.start_date,
        'end_date': c.end_date,
        'status': c.status,
        'status_display': c.get_status_display(),
        'auto_renewal': c.auto_renewal,
        # Les montants ne sortent que sur un contrat actif : un contrat résilié
        # dont on afficherait encore la valeur invite à des discussions inutiles.
        'total_value': str(c.total_value) if c.status == 'active' else None,
    } for c in contrats])


@api_view(['GET'])
@permission_classes([AllowAny])
def portal_interventions(request, token):
    """Passages effectués et prévus, la preuve du service rendu."""
    contact = contact_from_token(token)
    if contact is None:
        return refus()

    aujourdhui = timezone.localdate()
    passages = (Appointment.objects
                .filter(client=contact)
                .select_related('site', 'agent')
                .filter(Q(date__gte=aujourdhui - timezone.timedelta(days=180)))
                .order_by('-date', '-start_time')[:200])

    return Response([{
        'id': p.id,
        'date': p.date,
        'start_time': p.start_time,
        'end_time': p.end_time,
        'site': p.site.designation if p.site_id else '',
        'status': p.status,
        'checked_in': p.check_in_at is not None,
        # Le nom de l'intervenant, pas ses coordonnées : le client doit savoir
        # qui est venu, sans obtenir un annuaire du personnel.
        'agent': (p.agent.get_full_name() or p.agent.username) if p.agent_id else '',
        'upcoming': p.date >= aujourdhui,
    } for p in passages])


@api_view(['GET'])
@permission_classes([AllowAny])
def portal_documents(request, token):
    """Pièces déposées sur la fiche du client.

    Les documents confidentiels sont exclus sans condition : la GED sert aussi
    à ranger des pièces internes sur un client (notation, litige), et le portail
    est exactement l'endroit où leur publication ne se verrait pas.
    """
    contact = contact_from_token(token)
    if contact is None:
        return refus()

    pieces = (Document.objects
              .filter(company_id=contact.company_id,
                      content_type=ContentType.objects.get_for_model(contact.__class__),
                      object_id=contact.pk,
                      is_confidential=False)
              .order_by('-created_at'))

    return Response([{
        'id': d.id,
        'title': d.title,
        'document_type': d.document_type,
        'file': d.file.url if d.file else '',
        'issue_date': d.issue_date,
        'expiry_date': d.expiry_date,
        'created_at': d.created_at,
    } for d in pieces])
