# backend/apps/billing/portal.py
"""
Portail client : accès public en LECTURE SEULE aux factures d'un contact via un
jeton secret (lien partageable, sans compte).

- Le jeton (48+ caractères aléatoires) est généré/révoqué par l'équipe depuis
  la fiche du contact ; il n'expose QUE les factures de ce contact.
- Aucune donnée d'autres clients, aucune écriture possible.
"""
import secrets

from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.response import Response

from django.utils import timezone

from apps.contacts.models import Contact
from apps.billing.models import Invoice, SalesOrder
from apps.billing.services import InvoiceService, SalesOrderService
from apps.billing.signing import (
    esign_enabled, record_event, refuse_quote, register_view, sign_quote,
)
from apps.core.fields import lookup
from apps.core.permissions import BASE_PERMISSIONS
from apps.core.tenant import get_request_company_id


@api_view(['POST'])
@permission_classes(BASE_PERMISSIONS)
def generate_portal_link(request, contact_id):
    """Génère (ou régénère : révoque l'ancien) le jeton portail d'un contact."""
    company_id = get_request_company_id(request)
    contact = get_object_or_404(Contact, pk=contact_id, company_id=company_id)
    contact.portal_token = secrets.token_urlsafe(36)
    # Le blind index se recalcule dans pre_save : il doit figurer dans
    # update_fields, sinon le nouveau lien ne serait retrouvable par personne.
    contact.save(update_fields=['portal_token', 'portal_token_bidx'])
    return Response({'token': contact.portal_token, 'path': f'/portal/{contact.portal_token}'})


@api_view(['POST'])
@permission_classes(BASE_PERMISSIONS)
def revoke_portal_link(request, contact_id):
    """Désactive le portail du contact (l'ancien lien cesse de fonctionner)."""
    company_id = get_request_company_id(request)
    contact = get_object_or_404(Contact, pk=contact_id, company_id=company_id)
    contact.portal_token = None
    contact.save(update_fields=['portal_token', 'portal_token_bidx'])
    return Response({'message': 'Portail désactivé.'})


# La résolution du jeton est centralisée depuis que le portail écrit : deux
# vérifications divergentes deviendraient une porte d'entrée.
from apps.portal.access import contact_from_token as _contact_from_token   # noqa: E402


@api_view(['GET'])
@permission_classes([AllowAny])
def portal_summary(request, token):
    """Résumé public : société émettrice, encours, liste des factures du contact."""
    contact = _contact_from_token(token)
    if contact is None:
        return Response({'error': 'Lien invalide ou révoqué.'}, status=status.HTTP_404_NOT_FOUND)

    invoices = (Invoice.objects
                .filter(contact=contact, document_type='invoice')
                .exclude(status='draft')          # les brouillons restent internes
                .order_by('-invoice_date', '-id'))

    total_due = sum((i.remaining_amount or 0) for i in invoices if i.status not in ('cancelled',))
    company = contact.company
    from .online_payments import is_enabled as online_payment_enabled
    return Response({
        'client': contact.name,
        # Le bouton « Payer en ligne » n'apparaît que si la passerelle est prête.
        'online_payment': online_payment_enabled(company),
        'company': {
            'name': company.legal_name or company.name,
            'email': company.email, 'phone': company.phone,
            # Coordonnées de virement : cible du QR de la facture PDF.
            'bank_name': company.bank_name or '',
            'bank_rib': company.bank_rib or '',
        },
        'total_due': str(total_due),
        'invoices': [{
            'id': i.id,
            'number': i.invoice_number,
            'date': i.invoice_date,
            'due_date': i.due_date,
            'status': i.status,
            'total': str(i.total_amount),
            'paid': str(i.paid_amount),
            'remaining': str(i.remaining_amount),
        } for i in invoices],
    })


@api_view(['GET'])
@permission_classes([AllowAny])
def portal_invoice_pdf(request, token, invoice_id):
    """PDF d'une facture — uniquement si elle appartient au contact du jeton."""
    contact = _contact_from_token(token)
    if contact is None:
        return Response({'error': 'Lien invalide ou révoqué.'}, status=status.HTTP_404_NOT_FOUND)
    invoice = Invoice.objects.filter(pk=invoice_id, contact=contact).exclude(status='draft').first()
    if invoice is None:
        return Response({'error': 'Facture introuvable.'}, status=status.HTTP_404_NOT_FOUND)

    pdf_content, filename = InvoiceService.generate_pdf(invoice)
    if not pdf_content:
        return Response({'error': 'Génération du PDF impossible.'},
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    response = HttpResponse(pdf_content, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


@api_view(['GET'])
@permission_classes([AllowAny])
def portal_quotes(request, token):
    """Devis du contact visibles côté client (à accepter/signer ou déjà signés)."""
    contact = _contact_from_token(token)
    if contact is None:
        return Response({'error': 'Lien invalide ou révoqué.'}, status=status.HTTP_404_NOT_FOUND)

    quotes = (SalesOrder.objects
              .filter(contact=contact, status__in=('sent', 'confirmed', 'converted'))
              .order_by('-order_date', '-id'))
    return Response([{
        'id': q.id,
        'number': q.order_number,
        'date': q.order_date,
        'validity_date': q.validity_date,
        'status': q.status,
        'total': str(q.total_amount),
        'signable': q.status == 'sent',
        'signed': bool(q.signed_at),
        'signer_name': q.signer_name,
        'signed_at': q.signed_at,
    } for q in quotes])


@api_view(['GET'])
@permission_classes([AllowAny])
def portal_quote_pdf(request, token, quote_id):
    """PDF d'un devis — uniquement s'il appartient au contact du jeton."""
    contact = _contact_from_token(token)
    if contact is None:
        return Response({'error': 'Lien invalide ou révoqué.'}, status=status.HTTP_404_NOT_FOUND)
    quote = SalesOrder.objects.filter(pk=quote_id, contact=contact).first()
    if quote is None:
        return Response({'error': 'Devis introuvable.'}, status=status.HTTP_404_NOT_FOUND)

    register_view(quote, request, source='portal')
    record_event(quote, 'downloaded', request, source='portal')

    pdf_content, filename = SalesOrderService.generate_pdf(quote)
    if not pdf_content:
        return Response({'error': 'Génération du PDF impossible.'},
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    response = HttpResponse(pdf_content, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


@api_view(['POST'])
@permission_classes([AllowAny])
def portal_quote_accept(request, token, quote_id):
    """Le client accepte et signe un devis en ligne → conversion en facture.

    Body : {signer_name, signature_data (PNG base64)}. Enregistre la signature,
    l'horodatage et l'IP, passe le devis à « confirmé » puis le convertit.
    """
    contact = _contact_from_token(token)
    if contact is None:
        return Response({'error': 'Lien invalide ou révoqué.'}, status=status.HTTP_404_NOT_FOUND)
    quote = SalesOrder.objects.filter(pk=quote_id, contact=contact).first()
    if quote is None:
        return Response({'error': 'Devis introuvable.'}, status=status.HTTP_404_NOT_FOUND)
    try:
        invoice = sign_quote(
            quote,
            request.data.get('signer_name'),
            request.data.get('signature_data'),
            request,
            source='portal',
        )
    except ValueError as exc:
        return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

    return Response({
        'message': 'Devis accepté et signé. Une facture a été générée.',
        'invoice_number': invoice.invoice_number,
    })


# --------------------------------------------------------------------------- #
# Lien de signature propre à un devis
# --------------------------------------------------------------------------- #
# Le portail client donne accès à TOUT le dossier d'un contact. Un lien de
# signature ne donne accès qu'à UN devis : c'est ce qu'on envoie à un
# interlocuteur ponctuel (un acheteur, un gérant de site) sans lui ouvrir la
# comptabilité de son entreprise.

def _quote_from_signature_token(token):
    if not token or len(token) < 20:
        return None
    quote = lookup(SalesOrder.objects, 'signature_token', token).select_related(
        'contact', 'company').first()
    if quote is None or not esign_enabled(quote.company_id):
        return None
    return quote


@api_view(['GET'])
@permission_classes([AllowAny])
def signature_view(request, token):
    """Devis consultable par son lien de signature. Journalise l'ouverture."""
    quote = _quote_from_signature_token(token)
    if quote is None:
        return Response({'error': 'Lien invalide ou expiré.'},
                        status=status.HTTP_404_NOT_FOUND)

    register_view(quote, request, source='signature_link')
    expired = quote.validity_date and quote.validity_date < timezone.now().date()
    return Response({
        'numero': quote.order_number,
        'date': quote.order_date,
        'validite': quote.validity_date,
        'societe': quote.company.name,
        'client': quote.contact.name,
        'total': str(quote.total_amount),
        'total_ht': str(quote.subtotal_ht),
        'lignes': [{
            'description': item.description,
            'quantite': str(item.quantity),
            'prix_unitaire': str(item.unit_price),
            'total': str(item.line_total),
        } for item in quote.line_items.all().order_by('sequence')],
        'statut': quote.status,
        'signable': quote.status == 'sent' and not expired,
        'expire': bool(expired),
        'signe': bool(quote.signed_at),
        'signataire': quote.signer_name,
        'signe_le': quote.signed_at,
        'refuse_le': quote.refused_at,
    })


@api_view(['GET'])
@permission_classes([AllowAny])
def signature_pdf(request, token):
    """PDF du devis via son lien de signature."""
    quote = _quote_from_signature_token(token)
    if quote is None:
        return Response({'error': 'Lien invalide ou expiré.'},
                        status=status.HTTP_404_NOT_FOUND)

    record_event(quote, 'downloaded', request, source='signature_link')
    pdf_content, filename = SalesOrderService.generate_pdf(quote)
    if not pdf_content:
        return Response({'error': 'Génération du PDF impossible.'},
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    response = HttpResponse(pdf_content, content_type='application/pdf')
    response['Content-Disposition'] = f'inline; filename="{filename}"'
    return response


@api_view(['POST'])
@permission_classes([AllowAny])
def signature_sign(request, token):
    """Signature du devis depuis son lien dédié."""
    quote = _quote_from_signature_token(token)
    if quote is None:
        return Response({'error': 'Lien invalide ou expiré.'},
                        status=status.HTTP_404_NOT_FOUND)
    if quote.validity_date and quote.validity_date < timezone.now().date():
        return Response({'error': 'Ce devis a dépassé sa date de validité.'},
                        status=status.HTTP_400_BAD_REQUEST)

    try:
        invoice = sign_quote(
            quote,
            request.data.get('signer_name'),
            request.data.get('signature_data'),
            request,
            source='signature_link',
        )
    except ValueError as exc:
        return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

    return Response({
        'message': 'Devis signé. Merci.',
        'invoice_number': invoice.invoice_number,
    })


@api_view(['POST'])
@permission_classes([AllowAny])
def signature_refuse(request, token):
    """Refus motivé du devis depuis son lien dédié."""
    quote = _quote_from_signature_token(token)
    if quote is None:
        return Response({'error': 'Lien invalide ou expiré.'},
                        status=status.HTTP_404_NOT_FOUND)
    try:
        refuse_quote(quote, request.data.get('motif'), request, source='signature_link')
    except ValueError as exc:
        return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    return Response({'message': 'Votre réponse a bien été enregistrée.'})


# --------------------------------------------------------------------------- #
# Paiement en ligne (Phase 2) : bouton « Payer » du portail + webhooks passerelle
# --------------------------------------------------------------------------- #

@api_view(['POST'])
@permission_classes([AllowAny])
def portal_pay_invoice(request, token, invoice_id):
    """Crée une session de paiement chez la passerelle configurée de la société
    et renvoie l'URL de paiement (le client est redirigé chez Konnect/Paymee)."""
    from .models import OnlinePaymentAttempt
    from .online_payments import PaymentGatewayError, create_payment_link, is_enabled

    contact = _contact_from_token(token)
    if contact is None:
        return Response({'error': 'Lien invalide ou révoqué.'}, status=status.HTTP_404_NOT_FOUND)
    invoice = Invoice.objects.filter(pk=invoice_id, contact=contact,
                                     document_type='invoice').first()
    if invoice is None:
        return Response({'error': 'Facture introuvable.'}, status=status.HTTP_404_NOT_FOUND)
    company = contact.company
    if not is_enabled(company):
        return Response({'error': "Le paiement en ligne n'est pas activé."},
                        status=status.HTTP_400_BAD_REQUEST)
    if (invoice.remaining_amount or 0) <= 0 or invoice.status in ('draft', 'cancelled'):
        return Response({'error': 'Cette facture ne peut pas être payée en ligne.'},
                        status=status.HTTP_400_BAD_REQUEST)

    return_url = (request.data.get('return_url') or '').strip()[:300] or 'https://google.com'
    try:
        pay_url, reference = create_payment_link(company, invoice, return_url)
    except PaymentGatewayError as e:
        return Response({'error': str(e)}, status=status.HTTP_502_BAD_GATEWAY)

    from .online_payments import get_payment_settings
    OnlinePaymentAttempt.objects.create(
        company=company, invoice=invoice, amount=invoice.remaining_amount,
        gateway=get_payment_settings(company)['gateway'], reference=reference,
    )
    return Response({'pay_url': pay_url, 'reference': reference})


@api_view(['GET', 'POST'])
@permission_classes([AllowAny])
def konnect_webhook(request):
    """Webhook Konnect : ?payment_ref=… — le statut est TOUJOURS revérifié
    côté serveur auprès de l'API Konnect (le webhook seul ne fait pas foi)."""
    from .models import OnlinePaymentAttempt
    from .online_payments import konnect_verify, record_online_payment

    ref = request.query_params.get('payment_ref') or request.data.get('payment_ref')
    if not ref:
        return Response({'error': 'payment_ref manquant.'}, status=status.HTTP_400_BAD_REQUEST)
    attempt = OnlinePaymentAttempt.objects.filter(gateway='konnect', reference=ref).first()
    if attempt is None:
        return Response({'error': 'Référence inconnue.'}, status=status.HTTP_404_NOT_FOUND)
    ok, payment = konnect_verify(attempt.company, ref)
    if ok:
        record_online_payment(attempt, raw=payment)
        return Response({'status': 'completed'})
    return Response({'status': attempt.status})


@api_view(['POST'])
@permission_classes([AllowAny])
def paymee_webhook(request):
    """Webhook Paymee : l'authenticité est contrôlée par le checksum
    md5(token + status + api_key) avant tout enregistrement."""
    from .models import OnlinePaymentAttempt
    from .online_payments import get_payment_settings, paymee_checksum_valid, record_online_payment

    token_ref = request.data.get('token')
    payment_status = bool(request.data.get('payment_status'))
    check_sum = request.data.get('check_sum')
    if not token_ref:
        return Response({'error': 'token manquant.'}, status=status.HTTP_400_BAD_REQUEST)
    attempt = OnlinePaymentAttempt.objects.filter(gateway='paymee', reference=token_ref).first()
    if attempt is None:
        return Response({'error': 'Référence inconnue.'}, status=status.HTTP_404_NOT_FOUND)
    cfg = get_payment_settings(attempt.company)
    if not paymee_checksum_valid(cfg, token_ref, payment_status, check_sum):
        return Response({'error': 'Checksum invalide.'}, status=status.HTTP_403_FORBIDDEN)
    if payment_status:
        record_online_payment(attempt, raw=dict(request.data))
        return Response({'status': 'completed'})
    attempt.status = 'failed'
    attempt.save(update_fields=['status', 'updated_at'])
    return Response({'status': 'failed'})
