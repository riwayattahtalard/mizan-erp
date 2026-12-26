# backend/apps/billing/tasks.py
from celery import shared_task


@shared_task
def send_payment_reminders():
    """Relances quotidiennes d'impayés pour les sociétés qui les ont activées."""
    from apps.companies.models import Company
    from apps.billing.reminders import send_company_reminders, get_reminder_settings

    total_sent = total_failed = 0
    for company in Company.objects.filter(is_active=True):
        if not get_reminder_settings(company)['enabled']:
            continue
        sent, failed = send_company_reminders(company)
        total_sent += sent
        total_failed += failed
    return {'sent': total_sent, 'failed': total_failed}


@shared_task
def generate_recurring_invoices():
    """Génère chaque nuit les factures récurrentes (abonnements) arrivées à échéance."""
    from apps.billing.recurring import generate_due

    return {'created': generate_due()}


# ---------------------------------------------------------------------------
# Facture électronique TTN
# ---------------------------------------------------------------------------

# Reprise après erreur réseau : 1, 2, 4, 8… minutes, plafonnées à une heure.
EINVOICE_MAX_RETRIES = 10


@shared_task(bind=True, max_retries=EINVOICE_MAX_RETRIES)
def einvoice_deliver(self, invoice_id):
    """Redépose une facture signée dont le dépôt a échoué pour raison réseau."""
    from apps.billing.einvoice import service

    try:
        _, outcome = service.deliver(invoice_id)
    except service.EInvoiceError as exc:
        return {'invoice': invoice_id, 'error': str(exc)}
    if outcome == 'retry':
        raise self.retry(countdown=min(60 * 2 ** self.request.retries, 3600))
    return {'invoice': invoice_id, 'outcome': outcome}


@shared_task
def einvoice_submit(invoice_id, user_id=None):
    """Dépôt en lot : signature avec le certificat de la société, puis dépôt."""
    from apps.billing.einvoice import service
    from apps.users.models import User

    user = User.objects.filter(pk=user_id).first() if user_id else None
    try:
        _, outcome = service.submit(invoice_id, user)
    except service.EInvoiceError as exc:
        return {'invoice': invoice_id, 'error': str(exc)}
    if outcome == 'retry':
        einvoice_deliver.apply_async((invoice_id,), countdown=60)
    return {'invoice': invoice_id, 'outcome': outcome}


@shared_task
def einvoice_poll():
    """Relève les verdicts TTN en attente, et relance les dépôts oubliés.

    Filet de sécurité : un worker redémarré en pleine reprise laisserait
    sinon une facture « en cours de dépôt » pour toujours.
    """
    from datetime import timedelta

    from django.utils import timezone

    from apps.billing.einvoice import service
    from apps.billing.models import Invoice

    refreshed = relaunched = 0
    for invoice_id in Invoice.objects.filter(ttn_status='pending').values_list('pk', flat=True)[:500]:
        try:
            service.refresh(invoice_id)
            refreshed += 1
        except service.EInvoiceError:
            continue
    stale = timezone.now() - timedelta(minutes=30)
    for invoice_id in Invoice.objects.filter(ttn_status='submitting', ttn_last_attempt_at__lt=stale,
                                             ttn_attempts__lt=50).values_list('pk', flat=True)[:100]:
        einvoice_deliver.delay(invoice_id)
        relaunched += 1
    return {'refreshed': refreshed, 'relaunched': relaunched}


@shared_task
def einvoice_renew_archives():
    """Renouvelle l'horodatage d'archive des copies LTA vieillissantes."""
    from apps.billing.einvoice import service

    return {'renewed': service.renew_archives()}
