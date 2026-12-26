"""Livraison des webhooks : signature, réessais, journal."""
import hashlib
import hmac
import json
import logging
from datetime import timedelta

import requests
from celery import shared_task
from django.utils import timezone

logger = logging.getLogger(__name__)

# Attentes entre tentatives. Croissantes : marteler une URL en difficulté la
# fait tomber pour de bon, et un destinataire hors ligne dix minutes ne doit
# pas perdre son événement.
BACKOFF = (60, 300, 1800, 7200, 21600)      # 1 min → 6 h
MAX_ATTEMPTS = len(BACKOFF) + 1
TIMEOUT = 10

# Nombre d'échecs consécutifs après lequel l'abonnement est suspendu.
SEUIL_DESACTIVATION = 20


def sign(secret, timestamp, corps):
    """
    Signature ``t=<horodatage>,v1=<hmac>``.

    L'horodatage est signé avec le corps : sans lui, un envoi capté pourrait
    être rejoué indéfiniment, la signature restant valide.
    """
    message = f'{timestamp}.{corps}'.encode('utf-8')
    empreinte = hmac.new(secret.encode('utf-8'), message, hashlib.sha256).hexdigest()
    return f't={timestamp},v1={empreinte}'


@shared_task(bind=True, max_retries=MAX_ATTEMPTS)
def deliver_webhook(self, delivery_id):
    from apps.publicapi.models import WebhookDelivery

    envoi = WebhookDelivery.objects.select_related('endpoint').filter(pk=delivery_id).first()
    if envoi is None or envoi.status == 'succeeded':
        return
    endpoint = envoi.endpoint
    if not endpoint.is_active:
        return

    corps = json.dumps({
        'event': envoi.event,
        'delivery_id': envoi.id,
        'created_at': envoi.created_at.isoformat(),
        'data': envoi.payload,
    }, ensure_ascii=False, sort_keys=True)
    horodatage = int(timezone.now().timestamp())

    envoi.attempts += 1
    try:
        reponse = requests.post(
            endpoint.url,
            data=corps.encode('utf-8'),
            headers={
                'Content-Type': 'application/json',
                'X-Mizan-Event': envoi.event,
                'X-Mizan-Delivery': str(envoi.id),
                'X-Mizan-Signature': sign(endpoint.secret, horodatage, corps),
            },
            timeout=TIMEOUT,
        )
        envoi.response_status = reponse.status_code
        envoi.response_body = (reponse.text or '')[:1000]
        reussi = 200 <= reponse.status_code < 300
    except requests.RequestException as exc:
        envoi.error = str(exc)[:500]
        reussi = False

    if reussi:
        envoi.status = 'succeeded'
        envoi.delivered_at = timezone.now()
        envoi.next_attempt_at = None
        envoi.save()
        _reussite(endpoint)
        return

    if envoi.attempts >= MAX_ATTEMPTS:
        envoi.status = 'failed'
        envoi.next_attempt_at = None
        envoi.save()
        _echec(endpoint)
        return

    attente = BACKOFF[envoi.attempts - 1]
    envoi.status = 'pending'
    envoi.next_attempt_at = timezone.now() + timedelta(seconds=attente)
    envoi.save()
    deliver_webhook.apply_async((envoi.id,), countdown=attente)


def _reussite(endpoint):
    if endpoint.consecutive_failures:
        endpoint.consecutive_failures = 0
        endpoint.disabled_reason = ''
        endpoint.save(update_fields=['consecutive_failures', 'disabled_reason', 'updated_at'])


def _echec(endpoint):
    endpoint.consecutive_failures += 1
    champs = ['consecutive_failures', 'updated_at']
    if endpoint.consecutive_failures >= SEUIL_DESACTIVATION:
        # Suspendu, pas supprimé : le propriétaire le réactive quand son
        # service est réparé, et voit pourquoi il s'était arrêté.
        endpoint.is_active = False
        endpoint.disabled_reason = (
            f"Suspendu après {endpoint.consecutive_failures} échecs consécutifs."
        )
        champs += ['is_active', 'disabled_reason']
    endpoint.save(update_fields=champs)


@shared_task
def retry_stuck_deliveries():
    """
    Relance les envois en attente dont l'heure est passée.

    Filet pour les tâches perdues au redémarrage d'un worker : sans lui, un
    événement resterait « en attente » pour toujours, et personne ne le saurait.
    """
    from apps.publicapi.models import WebhookDelivery

    en_retard = WebhookDelivery.objects.filter(
        status='pending', next_attempt_at__lte=timezone.now(),
        endpoint__is_active=True,
    ).values_list('id', flat=True)[:200]
    for identifiant in en_retard:
        deliver_webhook.delay(identifiant)
    return len(en_retard)
