# backend/apps/core/utils.py
from django.contrib.contenttypes.models import ContentType
from apps.core.models import ActivityLog
from apps.core.request_ip import client_ip


class ActivityLogger:
    """Utility class for logging user activities"""
    
    @staticmethod
    def log_activity(user, company, activity_type, description, related_object=None, request=None):
        """Log user activity"""
        ActivityLog.objects.create(
            company=company,
            user=user,
            activity_type=activity_type,
            description=description,
            content_object=related_object,
            ip_address=ActivityLogger._get_client_ip(request) if request else None,
            user_agent=request.META.get('HTTP_USER_AGENT', '') if request else ''
        )
    
    @staticmethod
    def _get_client_ip(request):
        return client_ip(request) or None
    
    @staticmethod
    def log_contact_created(user, company, contact, request=None):
        """Log contact creation"""
        ActivityLogger.log_activity(
            user=user,
            company=company,
            activity_type='contact_created',
            description=f'Created contact: {contact.get_display_name()}',
            related_object=contact,
            request=request
        )
    
    @staticmethod
    def log_contact_updated(user, company, contact, request=None):
        """Log contact update"""
        ActivityLogger.log_activity(
            user=user,
            company=company,
            activity_type='contact_updated',
            description=f'Updated contact: {contact.get_display_name()}',
            related_object=contact,
            request=request
        )
    
    @staticmethod
    def log_site_created(user, company, site, request=None):
        """Log site creation"""
        ActivityLogger.log_activity(
            user=user,
            company=company,
            activity_type='site_created',
            description=f'Created site: {site.designation}',
            related_object=site,
            request=request
        )
    
    @staticmethod
    def log_contract_created(user, company, contract, request=None):
        """Log contract creation"""
        ActivityLogger.log_activity(
            user=user,
            company=company,
            activity_type='contract_created',
            description=f'Created contract: {contract.contract_number}',
            related_object=contract,
            request=request
        )
    
    @staticmethod
    def log_user_invited(user, company, invited_email, request=None):
        """Log user invitation"""
        ActivityLogger.log_activity(
            user=user,
            company=company,
            activity_type='user_invited',
            description=f'Invited user: {invited_email}',
            request=request
        )
    
    @staticmethod
    def log_company_switched(user, company, request=None):
        """Log company switch"""
        ActivityLogger.log_activity(
            user=user,
            company=company,
            activity_type='company_switched',
            description=f'Switched to company: {company.name}',
            request=request
        )

    # --- Deletions (no related_object: the row is gone) ---

    @staticmethod
    def log_contact_deleted(user, company, name, request=None):
        ActivityLogger.log_activity(
            user=user, company=company, activity_type='contact_deleted',
            description=f'Deleted contact: {name}', request=request,
        )

    @staticmethod
    def log_site_updated(user, company, site, request=None):
        ActivityLogger.log_activity(
            user=user, company=company, activity_type='site_updated',
            description=f'Updated site: {site.designation}',
            related_object=site, request=request,
        )

    @staticmethod
    def log_site_deleted(user, company, name, request=None):
        ActivityLogger.log_activity(
            user=user, company=company, activity_type='site_deleted',
            description=f'Deleted site: {name}', request=request,
        )

    @staticmethod
    def log_contract_deleted(user, company, number, request=None):
        ActivityLogger.log_activity(
            user=user, company=company, activity_type='contract_deleted',
            description=f'Deleted contract: {number}', request=request,
        )

    # --- Billing ---

    @staticmethod
    def log_invoice_created(user, company, invoice, request=None):
        label = invoice.invoice_number or f'draft #{invoice.pk}'
        ActivityLogger.log_activity(
            user=user, company=company, activity_type='invoice_created',
            description=f'Created invoice {label} - {invoice.contact.name}',
            related_object=invoice, request=request,
        )

    @staticmethod
    def log_invoice_validated(user, company, invoice, request=None):
        ActivityLogger.log_activity(
            user=user, company=company, activity_type='invoice_validated',
            description=f'Validated invoice {invoice.invoice_number} - {invoice.contact.name}',
            related_object=invoice, request=request,
        )

    @staticmethod
    def log_invoice_credit_note(user, company, invoice, credit_note, request=None):
        """Trace de l'émission d'un avoir : qui a annulé quoi, et pour combien."""
        ActivityLogger.log_activity(
            user=user, company=company, activity_type='invoice_credit_note',
            description=(f'Credit note {credit_note.invoice_number} '
                         f'({credit_note.total_amount}) on invoice {invoice.invoice_number}'),
            related_object=credit_note, request=request,
        )

    @staticmethod
    def log_invoice_deleted(user, company, label, request=None):
        ActivityLogger.log_activity(
            user=user, company=company, activity_type='invoice_deleted',
            description=f'Deleted invoice {label}', request=request,
        )

    @staticmethod
    def log_sales_order_created(user, company, order, request=None):
        ActivityLogger.log_activity(
            user=user, company=company, activity_type='sales_order_created',
            description=f'Created sales order: {order.order_number}',
            related_object=order, request=request,
        )

    # --- Articles ---

    @staticmethod
    def log_article_created(user, company, article, request=None):
        ActivityLogger.log_activity(
            user=user, company=company, activity_type='article_created',
            description=f'Created article: {article.name}',
            related_object=article, request=request,
        )

    @staticmethod
    def log_article_updated(user, company, article, request=None):
        ActivityLogger.log_activity(
            user=user, company=company, activity_type='article_updated',
            description=f'Updated article: {article.name}',
            related_object=article, request=request,
        )

    @staticmethod
    def log_article_deleted(user, company, name, request=None):
        ActivityLogger.log_activity(
            user=user, company=company, activity_type='article_deleted',
            description=f'Deleted article: {name}', request=request,
        )

    # --- Purchasing ---

    @staticmethod
    def log_purchase_invoice_created(user, company, invoice, request=None):
        ActivityLogger.log_activity(
            user=user, company=company, activity_type='purchase_invoice_created',
            description=f'Created purchase invoice: {invoice.invoice_number} - {invoice.supplier.name}',
            related_object=invoice, request=request,
        )

    @staticmethod
    def log_purchase_order_created(user, company, order, request=None):
        label = order.order_number or f'#{order.pk}'
        ActivityLogger.log_activity(
            user=user, company=company, activity_type='purchase_order_created',
            description=f'Created purchase order: {label} - {order.supplier.name}',
            related_object=order, request=request,
        )

    # --- Scheduling (passages) ---

    @staticmethod
    def log_appointment_created(user, company, appointment, request=None):
        ActivityLogger.log_activity(
            user=user, company=company, activity_type='appointment_created',
            description=f'Created appointment: {appointment.client.name} ({appointment.date})',
            related_object=appointment, request=request,
        )

    @staticmethod
    def log_appointment_completed(user, company, appointment, request=None):
        ActivityLogger.log_activity(
            user=user, company=company, activity_type='appointment_completed',
            description=f'Completed appointment: {appointment.client.name} ({appointment.date})',
            related_object=appointment, request=request,
        )

    @staticmethod
    def log_appointment_deleted(user, company, label, request=None):
        ActivityLogger.log_activity(
            user=user, company=company, activity_type='appointment_deleted',
            description=f'Deleted appointment: {label}', request=request,
        )


def parse_iso_date(value, default=None):
    """Date ``AAAA-MM-JJ`` d'un paramètre de requête, ou ``default`` si absente ou illisible."""
    from datetime import date

    if not value:
        return default
    try:
        return date.fromisoformat(value)
    except (ValueError, TypeError):
        return default
