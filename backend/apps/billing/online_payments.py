# backend/apps/billing/online_payments.py
"""
Paiement en ligne des factures depuis le portail client, via une passerelle
tunisienne configurée PAR SOCIÉTÉ (Company.payment_settings) :

  - **Konnect**  (konnect.network) : init-payment + vérification par GET.
  - **Paymee**   (paymee.tn)       : create payment + webhook signé (checksum).

Rien n'est prélevé automatiquement : le client clique « Payer en ligne » sur
son portail, règle chez la passerelle, et le webhook (vérifié côté serveur)
enregistre le règlement sur la facture. Tant qu'aucune passerelle n'est
configurée, le bouton n'apparaît pas — zéro dépendance tant qu'on n'a pas de
compte marchand.
"""
import hashlib
import hmac
import logging

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

PAYMENT_DEFAULTS = {
    'gateway': 'none',          # none | konnect | paymee
    'api_key': '',
    'wallet_id': '',            # Konnect : identifiant du wallet receveur
    'base_url': '',             # option : URL sandbox (sinon URL de prod)
}

KONNECT_BASE = 'https://api.konnect.network/api/v2'
PAYMEE_BASE = 'https://app.paymee.tn/api/v2'

TIMEOUT = 20  # secondes


class PaymentGatewayError(Exception):
    """Erreur passerelle (config manquante, refus API, réseau)."""


def get_payment_settings(company):
    stored = getattr(company, 'payment_settings', None)
    stored = stored if isinstance(stored, dict) else {}
    merged = dict(PAYMENT_DEFAULTS)
    merged.update({k: v for k, v in stored.items() if k in PAYMENT_DEFAULTS})
    return merged


def is_enabled(company):
    cfg = get_payment_settings(company)
    if cfg['gateway'] == 'konnect':
        return bool(cfg['api_key'] and cfg['wallet_id'])
    if cfg['gateway'] == 'paymee':
        return bool(cfg['api_key'])
    return False


def _public_backend():
    return (getattr(settings, 'PUBLIC_BACKEND_URL', '') or '').rstrip('/')


def _millimes(amount):
    """TND décimal -> millimes entiers (les passerelles TN travaillent en millimes)."""
    return int(round(float(amount) * 1000))


def create_payment_link(company, invoice, return_url):
    """
    Crée une session de paiement pour le restant dû de la facture.
    Retourne (pay_url, reference). Lève PaymentGatewayError sinon.
    """
    cfg = get_payment_settings(company)
    if not is_enabled(company):
        raise PaymentGatewayError('Aucune passerelle de paiement configurée.')
    amount = invoice.remaining_amount
    if amount <= 0:
        raise PaymentGatewayError('Cette facture est déjà soldée.')

    if cfg['gateway'] == 'konnect':
        return _konnect_init(cfg, company, invoice, amount, return_url)
    return _paymee_init(cfg, company, invoice, amount, return_url)


# --------------------------------------------------------------------------- #
# Konnect
# --------------------------------------------------------------------------- #

def _konnect_init(cfg, company, invoice, amount, return_url):
    base = (cfg['base_url'] or KONNECT_BASE).rstrip('/')
    webhook = f'{_public_backend()}/api/v1/billing/online-payments/konnect/webhook/' \
        if _public_backend() else None
    payload = {
        'receiverWalletId': cfg['wallet_id'],
        'amount': _millimes(amount),
        'token': 'TND',
        'type': 'immediate',
        'orderId': invoice.invoice_number or str(invoice.id),
        'description': f'Facture {invoice.invoice_number or invoice.id} — '
                       f'{company.legal_name or company.name}',
        'acceptedPaymentMethods': ['bank_card', 'e-DINAR', 'wallet'],
        'successUrl': return_url,
        'failUrl': return_url,
    }
    if webhook:
        payload['webhook'] = webhook
    try:
        r = requests.post(f'{base}/payments/init-payment', json=payload,
                          headers={'x-api-key': cfg['api_key']}, timeout=TIMEOUT)
        r.raise_for_status()
        data = r.json()
        return data['payUrl'], data['paymentRef']
    except (requests.RequestException, KeyError, ValueError) as e:
        logger.warning('Konnect init-payment échec (facture %s) : %s', invoice.id, e)
        raise PaymentGatewayError('La passerelle Konnect a refusé la demande.') from e


def konnect_verify(company, payment_ref):
    """Vérifie côté serveur le statut d'un paiement Konnect (webhook non fiable seul)."""
    cfg = get_payment_settings(company)
    base = (cfg['base_url'] or KONNECT_BASE).rstrip('/')
    try:
        r = requests.get(f'{base}/payments/{payment_ref}',
                         headers={'x-api-key': cfg['api_key']}, timeout=TIMEOUT)
        r.raise_for_status()
        payment = r.json().get('payment') or {}
        return payment.get('status') == 'completed', payment
    except (requests.RequestException, ValueError) as e:
        logger.warning('Konnect verify échec (%s) : %s', payment_ref, e)
        return False, {}


# --------------------------------------------------------------------------- #
# Paymee
# --------------------------------------------------------------------------- #

def _paymee_init(cfg, company, invoice, amount, return_url):
    base = (cfg['base_url'] or PAYMEE_BASE).rstrip('/')
    contact = invoice.contact
    webhook = f'{_public_backend()}/api/v1/billing/online-payments/paymee/webhook/' \
        if _public_backend() else None
    payload = {
        'amount': float(amount),
        'note': f'Facture {invoice.invoice_number or invoice.id}',
        'first_name': (contact.contact_person_name or contact.name).split(' ')[0][:50],
        'last_name': ' '.join((contact.contact_person_name or contact.name).split(' ')[1:])[:50] or '-',
        'email': contact.email or 'client@example.com',
        'phone': contact.phone or contact.mobile or '+21600000000',
        'return_url': return_url,
        'cancel_url': return_url,
        'order_id': invoice.invoice_number or str(invoice.id),
    }
    if webhook:
        payload['webhook_url'] = webhook
    try:
        r = requests.post(f'{base}/payments/create', json=payload,
                          headers={'Authorization': f'Token {cfg["api_key"]}'}, timeout=TIMEOUT)
        r.raise_for_status()
        data = r.json()['data']
        return data['payment_url'], data['token']
    except (requests.RequestException, KeyError, ValueError) as e:
        logger.warning('Paymee create échec (facture %s) : %s', invoice.id, e)
        raise PaymentGatewayError('La passerelle Paymee a refusé la demande.') from e


def paymee_checksum_valid(cfg, token, payment_status, received_checksum):
    """Contrôle d'intégrité du webhook Paymee : md5(token + status(1|0) + api_key)."""
    # MD5 imposé par le protocole Paymee (contrôle d'intégrité, pas un secret) ;
    # comparaison à temps constant pour ne rien laisser deviner du checksum attendu.
    expected = hashlib.md5(
        f'{token}{1 if payment_status else 0}{cfg["api_key"]}'.encode(), usedforsecurity=False).hexdigest()
    return hmac.compare_digest(expected, received_checksum or '')


# --------------------------------------------------------------------------- #
# Enregistrement du règlement (commun aux deux passerelles)
# --------------------------------------------------------------------------- #

def record_online_payment(attempt, raw=None):
    """Marque une tentative payée : crée le Payment (carte) et solde la facture.
    Idempotent : ne crée rien si la tentative est déjà complétée."""
    from django.utils import timezone
    from .models import Payment

    if attempt.status == 'completed':
        return None
    invoice = attempt.invoice
    payment = Payment.objects.create(
        company=attempt.company, invoice=invoice, contact=invoice.contact,
        currency=invoice.currency, amount=attempt.amount,
        payment_method='credit_card', status='completed',
        payment_date=timezone.now().date(),
        reference=f'{attempt.gateway}:{attempt.reference}',
        notes='Paiement en ligne (portail client).',
    )
    attempt.status = 'completed'
    attempt.raw = raw or attempt.raw
    attempt.save(update_fields=['status', 'raw', 'updated_at'])
    return payment
