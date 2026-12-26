# backend/apps/billing/signing.py
"""
Signature électronique à distance des devis, et sa chaîne de preuve.

Ce que cette signature est — et ce qu'elle n'est pas. Ce n'est **pas** une
signature qualifiée au sens d'une autorité de certification (TunTrust) : il n'y
a pas de certificat émis par un tiers de confiance. C'est une signature
*simple* : un tracé manuscrit, associé à une identité déclarée et à un faisceau
d'éléments techniques horodatés. En Tunisie comme ailleurs, sa valeur en cas de
litige tient à la solidité de ce faisceau, pas au tracé lui-même.

D'où les trois choses qu'on enregistre, et qui manquent presque toujours aux
implémentations naïves :

1. **L'empreinte du document signé.** Un SHA-256 du PDF calculé au moment exact
   de la signature. Sans elle, on prouve que quelqu'un a signé « un » devis ;
   avec elle, on prouve qu'il a signé *celui-ci*, dans *cette* version, et
   n'importe qui peut le revérifier.
2. **La chaîne d'événements.** Lien envoyé, devis ouvert, PDF téléchargé, puis
   signé — avec IP et navigateur à chaque étape. Un signataire qui n'a jamais
   ouvert le document est un signal, pas une signature.
3. **Le refus.** Un devis peut être refusé avec un motif. Un pipeline qui ne
   sait pas pourquoi il perd n'apprend rien.
"""
import hashlib
import logging

from django.utils import timezone
from apps.core.request_ip import client_ip

logger = logging.getLogger(__name__)

# Deux ouvertures rapprochées, c'est un rechargement de page, pas une nouvelle
# consultation. On évite de gonfler le compteur pour rien.
VIEW_DEDUP_SECONDS = 120


def user_agent(request):
    return (request.META.get('HTTP_USER_AGENT') or '')[:255]


def record_event(quote, kind, request=None, source='', actor_name='', **meta):
    """Ajoute une ligne au journal du devis. Ne lève jamais.

    Un incident de journalisation ne doit jamais empêcher un client de signer :
    il est devant son écran, sa signature prime sur notre traçabilité.
    """
    from .models import QuoteEvent

    try:
        return QuoteEvent.objects.create(
            company_id=quote.company_id,
            sales_order=quote,
            kind=kind,
            ip=client_ip(request) if request else '',
            user_agent=user_agent(request) if request else '',
            actor_name=actor_name[:200],
            source=source[:20],
            meta=meta or {},
        )
    except Exception:  # pragma: no cover - garde-fou
        logger.exception("Journalisation impossible pour le devis %s", quote.pk)
        return None


def tracking_enabled(company_id):
    from apps.companies.features import company_has_feature
    return company_has_feature(company_id, 'billing.tracking')


def esign_enabled(company_id):
    from apps.companies.features import company_has_feature
    return company_has_feature(company_id, 'billing.esign')


def register_view(quote, request, source='portal'):
    """Enregistre une consultation du devis par le client.

    Le compteur et l'horodatage vivent sur le devis (affichage immédiat dans la
    liste), le détail dans le journal. La notification au commercial n'est
    envoyée qu'à la **première** ouverture : c'est celle qui apprend quelque
    chose, les suivantes ne feraient que du bruit.
    """
    if not tracking_enabled(quote.company_id):
        return None

    now = timezone.now()
    if quote.last_viewed_at and (now - quote.last_viewed_at).total_seconds() < VIEW_DEDUP_SECONDS:
        return None

    first = quote.first_viewed_at is None
    if first:
        quote.first_viewed_at = now
    quote.last_viewed_at = now
    quote.view_count = (quote.view_count or 0) + 1
    quote.save(update_fields=['first_viewed_at', 'last_viewed_at', 'view_count'])

    event = record_event(quote, 'opened', request, source=source, premiere_ouverture=first)
    if first:
        notify_company(
            quote,
            title="Devis consulté",
            message=(f"{quote.contact.name} vient d'ouvrir le devis "
                     f"{quote.order_number} ({quote.total_amount} DT)."),
        )
    return event


def notify_company(quote, title, message):
    """Prévient les administrateurs de la société, et le commercial s'il y en a un."""
    from apps.notifications.services import NotificationService

    recipients = set()
    if quote.vendor_id:
        recipients.add(quote.vendor)
    if not recipients:
        recipients.update(quote.company.get_admin_users())

    for user in recipients:
        try:
            NotificationService.create_notification(
                recipient=user, company=quote.company,
                title=title, message=message,
                related_object=quote,
                action_url=f'/billing/quotes/{quote.id}',
            )
        except Exception:  # pragma: no cover - la notification n'est pas critique
            logger.exception("Notification impossible pour le devis %s", quote.pk)


def compute_document_hash(quote):
    """SHA-256 du PDF du devis, tel qu'il est à cet instant.

    Renvoie une chaîne vide si le PDF ne peut pas être produit : mieux vaut une
    signature sans empreinte qu'un client bloqué au moment de signer. L'absence
    d'empreinte est visible dans l'attestation, elle ne se cache pas.
    """
    from .services import SalesOrderService

    try:
        pdf_content, _ = SalesOrderService.generate_pdf(quote)
    except Exception:
        logger.exception("PDF indisponible pour l'empreinte du devis %s", quote.pk)
        return ''
    if not pdf_content:
        return ''
    return hashlib.sha256(pdf_content).hexdigest()


def sign_quote(quote, signer_name, signature_data, request, source='portal'):
    """Appose la signature du client et scelle le document.

    Retourne la facture générée par la conversion. Lève ``ValueError`` avec un
    message destiné au client si la signature ne peut pas être acceptée.
    """
    if quote.status != 'sent':
        raise ValueError("Ce devis n'est plus signable.")
    if not signer_name or not signer_name.strip():
        raise ValueError("Nom du signataire requis.")
    if not str(signature_data or '').startswith('data:image'):
        raise ValueError("Signature manquante.")

    now = timezone.now()
    # L'empreinte se calcule AVANT d'écrire quoi que ce soit : elle doit porter
    # sur le document que le client vient de lire, pas sur une version où la
    # signature figure déjà.
    document_hash = compute_document_hash(quote)

    quote.signature_data = str(signature_data)[:2_000_000]
    quote.signer_name = signer_name.strip()[:200]
    quote.signed_at = now
    quote.signer_ip = client_ip(request)
    quote.signer_user_agent = user_agent(request)
    quote.document_hash = document_hash
    quote.status = 'confirmed'
    quote.confirmed_at = now
    quote.save(update_fields=[
        'signature_data', 'signer_name', 'signed_at', 'signer_ip',
        'signer_user_agent', 'document_hash', 'status', 'confirmed_at',
    ])

    record_event(quote, 'signed', request, source=source, actor_name=quote.signer_name,
                 empreinte=document_hash)
    notify_company(
        quote,
        title="Devis signé",
        message=(f"{quote.signer_name} a signé le devis {quote.order_number} "
                 f"({quote.total_amount} DT)."),
    )
    return quote.convert_to_invoice()


def refuse_quote(quote, reason, request, source='portal'):
    """Enregistre le refus motivé d'un devis par le client."""
    if quote.status != 'sent':
        raise ValueError("Ce devis n'est plus en attente de réponse.")
    reason = (reason or '').strip()
    if not reason:
        raise ValueError("Merci d'indiquer le motif du refus.")

    quote.refused_at = timezone.now()
    quote.refusal_reason = reason[:500]
    quote.status = 'cancelled'
    quote.save(update_fields=['refused_at', 'refusal_reason', 'status'])

    record_event(quote, 'refused', request, source=source, motif=quote.refusal_reason)
    notify_company(
        quote,
        title="Devis refusé",
        message=(f"{quote.contact.name} a refusé le devis {quote.order_number}. "
                 f"Motif : {quote.refusal_reason}"),
    )
    return quote


def signature_proof(quote):
    """Attestation de signature : tout ce qui rend la signature opposable.

    Structure stable, consommée par l'API, l'écran de preuve et le PDF
    d'attestation. Le journal est renvoyé en entier, dans l'ordre : c'est lui
    qui raconte l'histoire.
    """
    events = list(quote.events.all().order_by('created_at'))
    return {
        'devis': {
            'numero': quote.order_number,
            'date': quote.order_date,
            'client': quote.contact.name,
            'total': str(quote.total_amount),
        },
        'signature': {
            'signataire': quote.signer_name,
            'signe_le': quote.signed_at,
            'adresse_ip': quote.signer_ip,
            'navigateur': quote.signer_user_agent,
            'empreinte_sha256': quote.document_hash,
            'type': 'signature électronique simple',
        } if quote.signed_at else None,
        'refus': {
            'refuse_le': quote.refused_at,
            'motif': quote.refusal_reason,
        } if quote.refused_at else None,
        'consultation': {
            'premiere_ouverture': quote.first_viewed_at,
            'derniere_ouverture': quote.last_viewed_at,
            'nombre_ouvertures': quote.view_count,
        },
        'journal': [{
            'quand': event.created_at,
            'evenement': event.get_kind_display(),
            'code': event.kind,
            'ip': event.ip,
            'navigateur': event.user_agent,
            'canal': event.source,
            'par': event.actor_name,
        } for event in events],
        'avertissement': (
            "Signature électronique simple : tracé manuscrit associé à une identité "
            "déclarée et à des éléments techniques horodatés. Elle ne constitue pas "
            "une signature qualifiée au sens d'un certificat délivré par une autorité "
            "de certification."
        ),
    }
