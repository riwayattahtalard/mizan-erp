import smtplib
import logging
from typing import List, Optional, Dict, Any
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from django.conf import settings
from django.utils import timezone
from django.contrib.contenttypes.models import ContentType
from django.contrib.auth import get_user_model
from django.db.models import Q

from .models import (
    Notification, NotificationSettings, NotificationTemplate, 
    NotificationType, NotificationPriority
)

User = get_user_model()
logger = logging.getLogger(__name__)


class NotificationService:
    """Service class for creating and delivering notifications"""
    
    @staticmethod
    def create_notification(
        recipient: User,
        company,
        title: str,
        message: str,
        notification_type: str = NotificationType.SYSTEM_ALERT,
        priority: str = NotificationPriority.MEDIUM,
        related_object=None,
        action_url: Optional[str] = None,
        data: Optional[Dict] = None,
        expires_at=None,
        created_by: Optional[User] = None,
        auto_send: bool = True
    ) -> Notification:
        """Create a single notification"""
        
        # Prepare content type and object id for related object
        content_type = None
        object_id = None
        
        if related_object:
            content_type = ContentType.objects.get_for_model(related_object)
            object_id = related_object.pk
        
        # Create the notification
        notification = Notification.objects.create(
            title=title,
            message=message,
            notification_type=notification_type,
            priority=priority,
            recipient=recipient,
            company=company,
            content_type=content_type,
            object_id=object_id,
            data=data or {},
            action_url=action_url,
            expires_at=expires_at,
            created_by=created_by
        )
        
        logger.info(f"Created notification {notification.id} for user {recipient.email}")
        
        # Auto-send if enabled
        if auto_send:
            NotificationService.send_notification(notification)
        
        # Send WebSocket notification
        NotificationService.send_websocket_notification(notification)
        
        return notification
    
    @staticmethod
    def create_for_users(
        recipients: List[User],
        company,
        title: str,
        message: str,
        notification_type: str = NotificationType.SYSTEM_ALERT,
        **kwargs
    ) -> List[Notification]:
        """Create notifications for multiple users"""
        
        notifications = []
        for recipient in recipients:
            notification = NotificationService.create_notification(
                recipient=recipient,
                company=company,
                title=title,
                message=message,
                notification_type=notification_type,
                **kwargs
            )
            notifications.append(notification)
        
        return notifications
    
    @staticmethod
    def create_for_company_roles(
        company,
        roles: List[str],
        title: str,
        message: str,
        permissions: Optional[List[str]] = None,
        exclude_user: Optional[User] = None,
        **kwargs
    ) -> List[Notification]:
        """Create notifications for users with specific roles in a company"""
        
        from apps.users.models import UserCompanyRole
        
        # Build query for user roles
        query = Q(
            company=company,
            role__in=roles,
            is_active=True
        )
        
        # Add permission filters if specified
        if permissions:
            for permission in permissions:
                query &= Q(**{permission: True})
        
        # Get users with specified roles
        user_roles = UserCompanyRole.objects.filter(query).select_related('user')
        
        recipients = []
        for user_role in user_roles:
            if exclude_user and user_role.user.id == exclude_user.id:
                continue
            recipients.append(user_role.user)
        
        # Remove duplicates
        recipients = list(set(recipients))
        
        return NotificationService.create_for_users(
            recipients=recipients,
            company=company,
            title=title,
            message=message,
            **kwargs
        )
    
    @staticmethod
    def send_notification(notification: Notification) -> Dict[str, bool]:
        """Send notification via enabled channels"""
        
        # Get user notification settings
        settings_obj = NotificationService.get_user_settings(
            notification.recipient, 
            notification.company
        )
        
        # Check if notifications should be sent
        current_time = timezone.now()
        if not settings_obj.should_send_notification(
            notification.notification_type, 
            current_time
        ):
            logger.info(f"Notification {notification.id} not sent due to user preferences")
            return {'email': False, 'push': False}
        
        results = {}
        
        # Les canaux sont des préférences de la personne, pas de la société.
        user = notification.recipient
        if user.email_notifications:
            results['email'] = NotificationService.send_email(notification)
        else:
            results['email'] = False
        
        if user.push_notifications:
            results['push'] = NotificationService.send_push(notification)
        else:
            results['push'] = False
        
        return results
    
    @staticmethod
    def send_email(notification: Notification) -> bool:
        """Send email notification"""
        
        try:
            # Get email template
            template = NotificationService.get_template(notification.notification_type)
            
            if not template:
                logger.warning(f"No email template found for {notification.notification_type}")
                return False
            
            # Prepare template context
            context = NotificationService.get_template_context(notification)
            
            # Render email content
            rendered_content = template.get_rendered_content(context)
            
            # Create email message
            msg = MIMEMultipart()
            msg['From'] = settings.DEFAULT_FROM_EMAIL
            msg['To'] = notification.recipient.email
            msg['Subject'] = rendered_content['email_subject']
            
            # Add HTML body
            msg.attach(MIMEText(rendered_content['email_body'], 'html'))
            
            # Send email
            with smtplib.SMTP(settings.EMAIL_HOST, settings.EMAIL_PORT) as server:
                if settings.EMAIL_USE_TLS:
                    server.starttls()
                
                if settings.EMAIL_HOST_USER and settings.EMAIL_HOST_PASSWORD:
                    server.login(settings.EMAIL_HOST_USER, settings.EMAIL_HOST_PASSWORD)
                
                server.send_message(msg)
            
            # Update notification
            notification.email_sent = True
            notification.email_sent_at = timezone.now()
            notification.save(update_fields=['email_sent', 'email_sent_at'])
            
            logger.info(f"Email sent for notification {notification.id}")
            return True
            
        except Exception as e:
            logger.error(f"Failed to send email for notification {notification.id}: {e}")
            return False
    
    @staticmethod
    def send_push(notification: Notification) -> bool:
        """Send push notification"""
        
        try:
            # Get push template
            template = NotificationService.get_template(notification.notification_type)
            
            if not template:
                logger.warning(f"No push template found for {notification.notification_type}")
                return False
            
            # Prepare template context
            context = NotificationService.get_template_context(notification)
            
            # Render push content
            rendered_content = template.get_rendered_content(context)
            
            # Here you would integrate with a push notification service
            # like Firebase Cloud Messaging (FCM) or Apple Push Notification (APN)
            
            # For now, we'll just log it
            logger.info(f"Push notification would be sent: {rendered_content['push_title']} - {rendered_content['push_body']}")
            
            # Update notification
            notification.push_sent = True
            notification.push_sent_at = timezone.now()
            notification.save(update_fields=['push_sent', 'push_sent_at'])
            
            return True
            
        except Exception as e:
            logger.error(f"Failed to send push notification for {notification.id}: {e}")
            return False
    
    
    @staticmethod
    def get_user_settings(user: User, company) -> NotificationSettings:
        """Get or create user notification settings"""
        
        settings, created = NotificationSettings.objects.get_or_create(
            user=user, company=company)

        return settings
    
    @staticmethod
    def get_template(notification_type: str) -> Optional[NotificationTemplate]:
        """Get notification template"""
        
        try:
            return NotificationTemplate.objects.get(
                notification_type=notification_type,
                is_active=True
            )
        except NotificationTemplate.DoesNotExist:
            return None
    
    @staticmethod
    def get_template_context(notification: Notification) -> Dict[str, Any]:
        """Get template context for rendering"""
        
        context = {
            'notification': notification,
            'recipient': notification.recipient,
            'company': notification.company,
            'title': notification.title,
            'message': notification.message,
            'priority': notification.priority,
            'created_at': notification.created_at,
            'action_url': notification.action_url or '#',
        }
        
        # Add related object data if available
        if notification.related_object:
            context['related_object'] = notification.related_object
            context['object_type'] = notification.content_type.model
        
        # Add custom data
        if notification.data:
            context.update(notification.data)
        
        return context
    
    @staticmethod
    def create_system_notification(
        company,
        title: str,
        message: str,
        priority: str = NotificationPriority.MEDIUM,
        notification_type: str = NotificationType.SYSTEM_ALERT,
        **kwargs
    ) -> List[Notification]:
        """Create system notification for all company admins"""
        
        return NotificationService.create_for_company_roles(
            company=company,
            roles=['company_admin', 'super_admin'],
            title=title,
            message=message,
            notification_type=notification_type,
            priority=priority,
            **kwargs
        )
    
    @staticmethod
    def cleanup_expired_notifications():
        """Remove expired notifications"""
        
        expired_count = Notification.objects.filter(
            expires_at__lt=timezone.now()
        ).delete()[0]
        
        logger.info(f"Cleaned up {expired_count} expired notifications")
        
        return expired_count
    
    @staticmethod
    def cleanup_old_read_notifications(days: int = 30):
        """Remove old read notifications"""
        
        cutoff_date = timezone.now() - timezone.timedelta(days=days)
        
        old_count = Notification.objects.filter(
            is_read=True,
            read_at__lt=cutoff_date
        ).delete()[0]
        
        logger.info(f"Cleaned up {old_count} old read notifications")
        
        return old_count
    
    @staticmethod
    def send_websocket_notification(notification):
        """Send notification via WebSocket"""
        try:
            from .consumers import send_notification_to_user
            from .serializers import NotificationSerializer
            
            # Serialize notification data
            serializer = NotificationSerializer(notification)
            notification_data = serializer.data
            
            # Send to WebSocket
            send_notification_to_user(
                user_id=notification.recipient.id,
                company_id=notification.company.id,
                notification_data=notification_data
            )
            
            logger.info(f"Sent WebSocket notification {notification.id} to user {notification.recipient.email}")
            
        except Exception as e:
            logger.error(f"Failed to send WebSocket notification {notification.id}: {e}")
    
    @staticmethod
    def send_websocket_stats_update(user, company):
        """Send updated notification stats via WebSocket"""
        try:
            from .consumers import send_stats_update_to_user
            from django.db.models import Q
            from django.utils import timezone
            
            # Calculate stats
            notifications = Notification.objects.filter(
                recipient=user,
                company=company
            ).filter(
                Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now())
            )
            
            stats = {
                'total_count': notifications.count(),
                'unread_count': notifications.filter(is_read=False).count(),
                'today_count': notifications.filter(created_at__date=timezone.now().date()).count(),
                'high_priority_count': notifications.filter(
                    priority__in=['high', 'urgent'],
                    is_read=False
                ).count()
            }
            
            # Send to WebSocket
            send_stats_update_to_user(
                user_id=user.id,
                company_id=company.id,
                stats=stats
            )
            
            logger.info(f"Sent WebSocket stats update to user {user.email}")
            
        except Exception as e:
            logger.error(f"Failed to send WebSocket stats update: {e}")


class NotificationTemplateService:
    """Service for managing notification templates"""
    
    @staticmethod
    def create_default_templates():
        """Create default notification templates"""
        
        templates = [
            {
                'notification_type': NotificationType.CONTACT_CREATED,
                'title_template': 'New Contact: {{ contact_name }}',
                'email_subject_template': '[{{ company.name }}] New Contact Created',
                'email_body_template': '''
                <h2>New Contact Created</h2>
                <p>Hello {{ recipient.first_name }},</p>
                <p>A new contact has been created in {{ company.name }}:</p>
                <ul>
                    <li><strong>Name:</strong> {{ contact_name }}</li>
                    <li><strong>Type:</strong> {{ contact_type }}</li>
                    <li><strong>Created:</strong> {{ created_at }}</li>
                </ul>
                <p><a href="{{ action_url }}">View Contact</a></p>
                ''',
                'push_title_template': 'New Contact Created',
                'push_body_template': '{{ contact_name }} has been added',
            },
            {
                'notification_type': NotificationType.CONTRACT_EXPIRING,
                'title_template': 'Contract Expiring: {{ contract_title }}',
                'email_subject_template': '[{{ company.name }}] Contract Expiring Soon',
                'email_body_template': '''
                <h2 style="color: #f59e0b;">Contract Expiring Soon</h2>
                <p>Hello {{ recipient.first_name }},</p>
                <p>The following contract is expiring soon:</p>
                <ul>
                    <li><strong>Contract:</strong> {{ contract_title }}</li>
                    <li><strong>Expires:</strong> {{ expiry_date }}</li>
                    <li><strong>Days Remaining:</strong> {{ days_until_expiry }}</li>
                </ul>
                <p><a href="{{ action_url }}" style="background-color: #f59e0b; color: white; padding: 10px 20px; text-decoration: none; border-radius: 4px;">Review Contract</a></p>
                ''',
                'push_title_template': 'Contract Expiring Soon',
                'push_body_template': '{{ contract_title }} expires in {{ days_until_expiry }} days',
            },
            {
                'notification_type': NotificationType.INVOICE_OVERDUE,
                'title_template': 'Overdue Invoice: #{{ invoice_number }}',
                'email_subject_template': '[{{ company.name }}] Invoice Overdue',
                'email_body_template': '''
                <h2 style="color: #dc2626;">Invoice Overdue</h2>
                <p>Hello {{ recipient.first_name }},</p>
                <p>The following invoice is overdue:</p>
                <ul>
                    <li><strong>Invoice:</strong> #{{ invoice_number }}</li>
                    <li><strong>Amount:</strong> {{ amount }}</li>
                    <li><strong>Due Date:</strong> {{ due_date }}</li>
                    <li><strong>Days Overdue:</strong> {{ days_overdue }}</li>
                </ul>
                <p><a href="{{ action_url }}" style="background-color: #dc2626; color: white; padding: 10px 20px; text-decoration: none; border-radius: 4px;">View Invoice</a></p>
                ''',
                'push_title_template': 'Invoice Overdue',
                'push_body_template': 'Invoice #{{ invoice_number }} is {{ days_overdue }} days overdue',
            },
        ]
        
        created_templates = []
        for template_data in templates:
            template, created = NotificationTemplate.objects.get_or_create(
                notification_type=template_data['notification_type'],
                defaults=template_data
            )
            if created:
                created_templates.append(template)
        
        logger.info(f"Created {len(created_templates)} default notification templates")
        return created_templates