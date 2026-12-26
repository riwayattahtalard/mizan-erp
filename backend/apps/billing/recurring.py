# backend/apps/billing/recurring.py
"""Génération des factures récurrentes (abonnements).

Une facture est créée en BROUILLON par défaut (revue humaine avant émission).
Si le modèle a ``auto_send``, la facture est validée (numéro légal) et envoyée
par email au client. La tâche Celery ``generate_recurring_invoices`` appelle
``generate_due`` chaque nuit.
"""
from datetime import date, timedelta

from django.db import transaction
from django.utils import timezone


def generate_one(recurring, today=None, force=False):
    """Génère UNE facture depuis un modèle récurrent. Retourne l'Invoice ou None.

    force=True : génération manuelle immédiate (n'avance pas la planification).
    """
    from apps.billing.models import Invoice, InvoiceItem

    today = today or date.today()
    if not force:
        if not recurring.is_active or recurring.next_run > today:
            return None
        if recurring.end_date and recurring.next_run > recurring.end_date:
            recurring.is_active = False
            recurring.save(update_fields=['is_active'])
            return None

    with transaction.atomic():
        invoice = Invoice.objects.create(
            company=recurring.company,
            contact=recurring.contact,
            currency=recurring.currency,
            status='draft',
            invoice_date=today,
            due_date=today + timedelta(days=recurring.due_days),
            notes=recurring.notes,
        )
        for seq, line in enumerate(recurring.line_items.all(), 1):
            InvoiceItem.objects.create(
                invoice=invoice,
                article=line.article,
                description=line.description,
                quantity=line.quantity,
                unit_price=line.unit_price,
                discount_percent=line.discount_percent,
                tax_rate=line.tax_rate,
                fodec_rate=line.fodec_rate,
                apply_fodec=line.apply_fodec,
                sequence=seq,
            )
        recurring.last_generated_at = timezone.now()
        recurring.generated_count = (recurring.generated_count or 0) + 1
        if not force:
            recurring.advance_next_run()
        recurring.save()

    if recurring.auto_send and invoice.line_items.exists():
        _validate_and_send(invoice)
    return invoice


def _validate_and_send(invoice):
    """Valide la facture (numéro légal) puis l'envoie par email si configuré.

    La facture reste générée même si l'envoi échoue (email non configuré, etc.).
    """
    from apps.core.emailing import send_company_email, EmailNotConfigured
    from apps.billing.services import InvoiceService

    invoice.status = 'open'
    invoice.save()  # attribue le numéro légal
    contact = invoice.contact
    if not contact.email:
        return
    company = invoice.company
    company_name = company.legal_name or company.name
    try:
        pdf, filename = InvoiceService.generate_pdf(invoice)
        attachments = [(filename, pdf, 'application/pdf')] if pdf else None
        subject = f"Facture {invoice.invoice_number} — {company_name}"
        body = (f"Bonjour,\n\nVeuillez trouver ci-joint la facture "
                f"{invoice.invoice_number} du {invoice.invoice_date.strftime('%d/%m/%Y')}.\n\n"
                f"Cordialement,\n{company_name}")
        send_company_email(company, contact.email, subject, body, attachments=attachments)
    except (EmailNotConfigured, Exception):
        pass


def generate_due(today=None):
    """Génère toutes les factures récurrentes dues (toutes sociétés)."""
    from apps.billing.models import RecurringInvoice

    today = today or date.today()
    created = 0
    for rec in (RecurringInvoice.objects
                .filter(is_active=True, next_run__lte=today)
                .select_related('company', 'contact', 'currency')):
        if generate_one(rec, today=today):
            created += 1
    return created
