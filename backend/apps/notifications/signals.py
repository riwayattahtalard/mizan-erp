from django.db.models.signals import post_save, post_delete, pre_save
from django.dispatch import receiver
from django.contrib.contenttypes.models import ContentType
from django.utils import timezone
from datetime import timedelta

from .models import Notification, NotificationType, NotificationPriority
from .services import NotificationService


@receiver(post_save, sender='contacts.Contact')
def contact_notification_handler(sender, instance, created, raw=False, **kwargs):
    """Handle contact creation/update notifications"""
    if raw:
        return
    if created:
        notification_type = NotificationType.CONTACT_CREATED
        title = "New Contact Created"
        message = f"Contact '{instance.name}' has been created in {instance.company.name}"
    else:
        notification_type = NotificationType.CONTACT_UPDATED
        title = "Contact Updated"
        message = f"Contact '{instance.name}' has been updated"
    
    # Notify company admins and managers
    NotificationService.create_for_company_roles(
        company=instance.company,
        roles=['company_admin', 'manager'],
        exclude_user=getattr(instance, 'updated_by', None),  # Don't notify the person who made the change
        title=title,
        message=message,
        notification_type=notification_type,
        related_object=instance,
        action_url=f"/contacts/{instance.id}",
        priority=NotificationPriority.MEDIUM,
        data={
            'contact_id': instance.id,
            'contact_name': instance.name,
            'contact_type': instance.client_type,
        }
    )


@receiver(post_save, sender='sites.Site')
def site_notification_handler(sender, instance, created, raw=False, **kwargs):
    """Handle site creation/update notifications"""
    if raw:
        return
    if created:
        notification_type = NotificationType.SITE_CREATED
        title = "New Site Created"
        message = f"Site '{instance.designation}' has been created"
    else:
        notification_type = NotificationType.SITE_UPDATED
        title = "Site Updated"
        message = f"Site '{instance.designation}' has been updated"
    
    # Notify company admins and managers
    NotificationService.create_for_company_roles(
        company=instance.company,
        roles=['company_admin', 'manager'],
        exclude_user=getattr(instance, 'updated_by', None),
        title=title,
        message=message,
        notification_type=notification_type,
        related_object=instance,
        action_url=f"/sites/{instance.id}",
        priority=NotificationPriority.MEDIUM,
        data={
            'site_id': instance.id,
            'site_name': instance.designation,
            'site_type': instance.site_type,
        }
    )


@receiver(post_save, sender='contracts.Contract')
def contract_notification_handler(sender, instance, created, raw=False, **kwargs):
    """Handle contract creation/update notifications"""
    if raw:
        return
    if created:
        notification_type = NotificationType.CONTRACT_CREATED
        title = "New Contract Created"
        message = f"Contract '{instance.title}' has been created"
        priority = NotificationPriority.HIGH
    else:
        notification_type = NotificationType.CONTRACT_UPDATED
        title = "Contract Updated"
        message = f"Contract '{instance.title}' has been updated"
        priority = NotificationPriority.MEDIUM
    
    # Notify assigned users and company admins
    recipients = []
    if instance.assigned_user:
        recipients.append(instance.assigned_user)
    
    # Also notify company admins and managers
    NotificationService.create_for_company_roles(
        company=instance.company,
        roles=['company_admin', 'manager'],
        exclude_user=getattr(instance, 'updated_by', None),
        title=title,
        message=message,
        notification_type=notification_type,
        related_object=instance,
        action_url=f"/contracts/{instance.id}",
        priority=priority,
        data={
            'contract_id': instance.id,
            'contract_title': instance.title,
            'start_date': instance.start_date.isoformat() if instance.start_date else None,
            'end_date': instance.end_date.isoformat() if instance.end_date else None,
        }
    )
    
    # Notify assigned user if different from company roles
    if instance.assigned_user and recipients:
        NotificationService.create_notification(
            recipient=instance.assigned_user,
            company=instance.company,
            title=title,
            message=f"{message}. You are assigned to this contract.",
            notification_type=notification_type,
            related_object=instance,
            action_url=f"/contracts/{instance.id}",
            priority=priority,
            data={
                'contract_id': instance.id,
                'contract_title': instance.title,
                'assigned': True,
            }
        )


@receiver(post_save, sender='billing.Invoice')
def invoice_notification_handler(sender, instance, created, raw=False, **kwargs):
    """Handle invoice creation/payment notifications"""
    if raw:
        return
    if created:
        notification_type = NotificationType.INVOICE_CREATED
        title = "New Invoice Created"
        message = f"Invoice #{instance.invoice_number} for {instance.total_amount} has been created"
        priority = NotificationPriority.HIGH
    else:
        # Check if invoice was paid
        if instance.status == 'paid' and hasattr(instance, '_previous_status'):
            if instance._previous_status != 'paid':
                notification_type = NotificationType.INVOICE_PAID
                title = "Invoice Paid"
                message = f"Invoice #{instance.invoice_number} has been marked as paid"
                priority = NotificationPriority.MEDIUM
            else:
                return  # No notification needed
        else:
            return  # No notification needed for other updates
    
    # Notify company admins and finance team
    NotificationService.create_for_company_roles(
        company=instance.company,
        roles=['company_admin', 'manager'],
        permissions=['can_view_financials'],
        exclude_user=getattr(instance, 'updated_by', None),
        title=title,
        message=message,
        notification_type=notification_type,
        related_object=instance,
        action_url=f"/billing/invoices/{instance.id}",
        priority=priority,
        data={
            'invoice_id': instance.id,
            'invoice_number': instance.invoice_number,
            'amount': str(instance.total_amount),
            'status': instance.status,
        }
    )


@receiver(pre_save, sender='billing.Invoice')
def invoice_pre_save_handler(sender, instance, **kwargs):
    """Store previous invoice status for comparison"""
    if instance.pk:
        try:
            previous = sender.objects.get(pk=instance.pk)
            instance._previous_status = previous.status
        except sender.DoesNotExist:
            instance._previous_status = None


@receiver(post_save, sender='scheduling.PassageRequest')
def passage_request_notification_handler(sender, instance, created, raw=False, **kwargs):
    """Notify the company's responsables when an agent requests a manual passage validation."""
    if raw or not created:
        return

    agent = instance.agent
    agent_name = (agent.get_full_name() or agent.username) if agent else "Un agent"
    client = instance.appointment.client if instance.appointment else None
    client_name = client.name if client else "un client"
    kind_fr = "sortie" if instance.kind == 'check_out' else "entrée"

    NotificationService.create_for_company_roles(
        company=instance.company,
        roles=['super_admin', 'company_admin', 'manager'],
        exclude_user=agent,
        title="Demande de validation de passage",
        message=f"{agent_name} demande la validation de son {kind_fr} chez « {client_name} » (QR non scannable).",
        notification_type=NotificationType.PASSAGE_REQUEST,
        related_object=instance,
        action_url="/passages",
        priority=NotificationPriority.HIGH,
        data={
            'request_id': instance.id,
            'appointment_id': instance.appointment_id,
            'kind': instance.kind,
            'agent_name': agent_name,
            'client_name': client_name,
        },
    )


@receiver(post_save, sender='users.UserCompanyRole')
def user_role_notification_handler(sender, instance, created, raw=False, **kwargs):
    """Handle user invitation/role notifications"""
    if raw:
        return
    if created:
        notification_type = NotificationType.USER_INVITED
        title = "You've been invited to join a company"
        message = f"You have been invited to join {instance.company.name} as {instance.get_role_display()}"
        priority = NotificationPriority.HIGH
        
        # Notify the invited user
        NotificationService.create_notification(
            recipient=instance.user,
            company=instance.company,
            title=title,
            message=message,
            notification_type=notification_type,
            related_object=instance,
            action_url="/settings/companies",
            priority=priority,
            data={
                'company_id': instance.company.id,
                'company_name': instance.company.name,
                'role': instance.role,
                'invited_by': instance.created_by.get_full_name() if instance.created_by else None,
            }
        )
    
    # If user is activated, notify company admins
    if not created and instance.activated_at and not hasattr(instance, '_was_activated'):
        notification_type = NotificationType.USER_JOINED
        title = "New Team Member Joined"
        message = f"{instance.user.get_full_name()} has joined your company as {instance.get_role_display()}"
        
        NotificationService.create_for_company_roles(
            company=instance.company,
            roles=['company_admin'],
            exclude_user=instance.user,
            title=title,
            message=message,
            notification_type=notification_type,
            related_object=instance.user,
            action_url="/settings/users",
            priority=NotificationPriority.MEDIUM,
            data={
                'user_id': instance.user.id,
                'user_name': instance.user.get_full_name(),
                'role': instance.role,
            }
        )


@receiver(pre_save, sender='users.UserCompanyRole')
def user_role_pre_save_handler(sender, instance, **kwargs):
    """Track activation status changes"""
    if instance.pk:
        try:
            previous = sender.objects.get(pk=instance.pk)
            instance._was_activated = bool(previous.activated_at)
        except sender.DoesNotExist:
            instance._was_activated = False


def create_contract_expiry_notifications():
    """
    Utility function to create notifications for expiring contracts.
    This should be called by a periodic task (e.g., celery beat)
    """
    from apps.contracts.models import Contract
    
    # Get contracts expiring in 30 days
    thirty_days_from_now = timezone.now().date() + timedelta(days=30)
    seven_days_from_now = timezone.now().date() + timedelta(days=7)
    
    # Contracts expiring in 30 days
    contracts_30_days = Contract.objects.filter(
        end_date=thirty_days_from_now,
        status='active'
    )
    
    for contract in contracts_30_days:
        NotificationService.create_for_company_roles(
            company=contract.company,
            roles=['company_admin', 'manager'],
            title="Contract Expiring Soon",
            message=f"Contract '{contract.title}' will expire in 30 days on {contract.end_date}",
            notification_type=NotificationType.CONTRACT_EXPIRING,
            related_object=contract,
            action_url=f"/contracts/{contract.id}",
            priority=NotificationPriority.HIGH,
            data={
                'contract_id': contract.id,
                'contract_title': contract.title,
                'expiry_date': contract.end_date.isoformat(),
                'days_until_expiry': 30,
            }
        )
    
    # Contracts expiring in 7 days (urgent)
    contracts_7_days = Contract.objects.filter(
        end_date=seven_days_from_now,
        status='active'
    )
    
    for contract in contracts_7_days:
        NotificationService.create_for_company_roles(
            company=contract.company,
            roles=['company_admin', 'manager'],
            title="Contract Expiring This Week",
            message=f"URGENT: Contract '{contract.title}' expires in 7 days on {contract.end_date}",
            notification_type=NotificationType.CONTRACT_EXPIRING,
            related_object=contract,
            action_url=f"/contracts/{contract.id}",
            priority=NotificationPriority.URGENT,
            data={
                'contract_id': contract.id,
                'contract_title': contract.title,
                'expiry_date': contract.end_date.isoformat(),
                'days_until_expiry': 7,
            }
        )


def create_overdue_invoice_notifications():
    """
    Utility function to create notifications for overdue invoices.
    This should be called by a periodic task
    """
    from apps.billing.models import Invoice
    
    # Get overdue invoices
    today = timezone.now().date()
    overdue_invoices = Invoice.objects.filter(
        due_date__lt=today,
        status__in=['pending', 'sent']
    )
    
    for invoice in overdue_invoices:
        days_overdue = (today - invoice.due_date).days
        
        NotificationService.create_for_company_roles(
            company=invoice.company,
            roles=['company_admin', 'manager'],
            permissions=['can_view_financials'],
            title="Invoice Overdue",
            message=f"Invoice #{invoice.invoice_number} is {days_overdue} days overdue (Amount: {invoice.total_amount})",
            notification_type=NotificationType.INVOICE_OVERDUE,
            related_object=invoice,
            action_url=f"/billing/invoices/{invoice.id}",
            priority=NotificationPriority.HIGH,
            data={
                'invoice_id': invoice.id,
                'invoice_number': invoice.invoice_number,
                'amount': str(invoice.total_amount),
                'due_date': invoice.due_date.isoformat(),
                'days_overdue': days_overdue,
            }
        )