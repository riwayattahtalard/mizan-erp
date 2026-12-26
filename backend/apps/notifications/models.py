from django.db import models
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.utils import timezone
from django.contrib.auth import get_user_model

from apps.core.fields import BlindIndexField, EncryptedCharField

User = get_user_model()


class NotificationType(models.TextChoices):
    """Predefined notification types"""
    CONTACT_CREATED = 'contact_created', 'Contact Created'
    CONTACT_UPDATED = 'contact_updated', 'Contact Updated'
    CONTACT_ASSIGNED = 'contact_assigned', 'Contact Assigned'
    
    SITE_CREATED = 'site_created', 'Site Created'
    SITE_UPDATED = 'site_updated', 'Site Updated'
    
    CONTRACT_CREATED = 'contract_created', 'Contract Created'
    CONTRACT_UPDATED = 'contract_updated', 'Contract Updated'
    CONTRACT_EXPIRING = 'contract_expiring', 'Contract Expiring'
    
    INVOICE_CREATED = 'invoice_created', 'Invoice Created'
    INVOICE_PAID = 'invoice_paid', 'Invoice Paid'
    INVOICE_OVERDUE = 'invoice_overdue', 'Invoice Overdue'
    
    USER_INVITED = 'user_invited', 'User Invited'
    USER_JOINED = 'user_joined', 'User Joined'

    PASSAGE_REQUEST = 'passage_request', 'Passage Validation Requested'

    APPOINTMENT_ASSIGNED = 'appointment_assigned', 'Passage assigné'
    APPOINTMENT_UPDATED = 'appointment_updated', 'Passage modifié'
    APPOINTMENT_CANCELLED = 'appointment_cancelled', 'Passage annulé'

    AI_BRIEFING = 'ai_briefing', 'Briefing IA du matin'

    APPROVAL_REQUESTED = 'approval_requested', 'Validation demandée'
    APPROVAL_DECIDED = 'approval_decided', 'Demande de validation tranchée'

    # Congés hors circuit de validation : sous circuit, ce sont les types
    # APPROVAL_* qui portent le message, et dédoubler préviendrait deux fois.
    LEAVE_REQUESTED = 'leave_requested', 'Demande de congé déposée'
    LEAVE_DECIDED = 'leave_decided', 'Demande de congé tranchée'
    LEAVE_CANCELLED = 'leave_cancelled', 'Demande de congé retirée'

    SYSTEM_ALERT = 'system_alert', 'System Alert'
    SYSTEM_UPDATE = 'system_update', 'System Update'


class NotificationPriority(models.TextChoices):
    LOW = 'low', 'Low'
    MEDIUM = 'medium', 'Medium'
    HIGH = 'high', 'High'
    URGENT = 'urgent', 'Urgent'


class Notification(models.Model):
    """Main notification model"""
    
    # Basic notification info
    title = models.CharField(max_length=255)
    message = models.TextField()
    notification_type = models.CharField(
        max_length=50, 
        choices=NotificationType.choices,
        default=NotificationType.SYSTEM_ALERT
    )
    priority = models.CharField(
        max_length=10,
        choices=NotificationPriority.choices,
        default=NotificationPriority.MEDIUM
    )
    
    # Recipients
    recipient = models.ForeignKey(User, on_delete=models.CASCADE, related_name='notifications')
    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE)
    
    # Status tracking
    is_read = models.BooleanField(default=False)
    read_at = models.DateTimeField(null=True, blank=True)
    
    # Delivery tracking
    email_sent = models.BooleanField(default=False)
    email_sent_at = models.DateTimeField(null=True, blank=True)
    push_sent = models.BooleanField(default=False)
    push_sent_at = models.DateTimeField(null=True, blank=True)
    
    # Related object (generic foreign key)
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE, null=True, blank=True)
    object_id = models.PositiveIntegerField(null=True, blank=True)
    related_object = GenericForeignKey('content_type', 'object_id')
    
    # Metadata
    data = models.JSONField(default=dict, blank=True)  # Additional data for the notification
    action_url = models.URLField(null=True, blank=True)  # URL to navigate when clicked
    expires_at = models.DateTimeField(null=True, blank=True)  # Auto-delete after this date
    
    # Audit fields
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='created_notifications')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'notifications'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['recipient', 'is_read']),
            models.Index(fields=['company', 'created_at']),
            models.Index(fields=['notification_type', 'priority']),
            models.Index(fields=['expires_at']),
        ]
    
    def __str__(self):
        return f"{self.title} - {self.recipient.get_full_name()}"
    
    def mark_as_read(self):
        """Mark notification as read"""
        if not self.is_read:
            self.is_read = True
            self.read_at = timezone.now()
            self.save(update_fields=['is_read', 'read_at'])
    
    def is_expired(self):
        """Check if notification is expired"""
        if self.expires_at:
            return timezone.now() > self.expires_at
        return False
    
    def get_action_data(self):
        """Get action data for frontend"""
        if self.related_object:
            model_name = self.content_type.model
            return {
                'type': 'navigate',
                'url': self.action_url or f'/{model_name}s/{self.object_id}',
                'model': model_name,
                'id': self.object_id
            }
        return {'type': 'none'}


class NotificationSettings(models.Model):
    """User notification preferences per company"""
    
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE)
    
    # Interrupteur général pour cette société. Les canaux (email, push) ne
    # sont pas ici : ce sont des préférences de la personne, portées par
    # ``User.email_notifications`` / ``User.push_notifications`` et partagées
    # par toutes ses sociétés — c'est ce que lisent le push et les apps mobiles.
    enabled = models.BooleanField(default=True)

    # Type-specific preferences
    contact_notifications = models.BooleanField(default=True)
    site_notifications = models.BooleanField(default=True)
    contract_notifications = models.BooleanField(default=True)
    invoice_notifications = models.BooleanField(default=True)
    user_notifications = models.BooleanField(default=True)
    system_notifications = models.BooleanField(default=True)
    
    # Quiet hours
    quiet_hours_enabled = models.BooleanField(default=False)
    quiet_hours_start = models.TimeField(null=True, blank=True)  # e.g., 22:00
    quiet_hours_end = models.TimeField(null=True, blank=True)    # e.g., 08:00
    
    # Weekend settings
    weekend_notifications = models.BooleanField(default=True)
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'notification_settings'
        ordering = ['user_id']
        unique_together = ['user', 'company']
        indexes = [
            models.Index(fields=['user', 'company']),
        ]
    
    def __str__(self):
        return f"{self.user.get_full_name()} - {self.company.name} Settings"
    
    def should_send_notification(self, notification_type, current_time=None):
        """Check if notification should be sent based on preferences"""
        if not self.enabled:
            return False
        
        # Check type-specific preferences
        type_preferences = {
            'contact': self.contact_notifications,
            'site': self.site_notifications, 
            'contract': self.contract_notifications,
            'invoice': self.invoice_notifications,
            'user': self.user_notifications,
            'system': self.system_notifications,
        }
        
        # Extract base type from notification_type
        base_type = notification_type.split('_')[0]
        if base_type in type_preferences and not type_preferences[base_type]:
            return False
        
        # Check quiet hours
        if self.quiet_hours_enabled and current_time:
            if self._is_quiet_time(current_time):
                return False
        
        # Check weekend settings
        if not self.weekend_notifications and current_time:
            if current_time.weekday() >= 5:  # Saturday = 5, Sunday = 6
                return False
        
        return True
    
    def _is_quiet_time(self, current_time):
        """Check if current time is within quiet hours"""
        if not self.quiet_hours_start or not self.quiet_hours_end:
            return False
        
        current_time_only = current_time.time()
        
        # Handle overnight quiet hours (e.g., 22:00 to 08:00)
        if self.quiet_hours_start > self.quiet_hours_end:
            return (current_time_only >= self.quiet_hours_start or 
                   current_time_only <= self.quiet_hours_end)
        else:
            # Same day quiet hours (e.g., 12:00 to 14:00)
            return (self.quiet_hours_start <= current_time_only <= self.quiet_hours_end)


class NotificationTemplate(models.Model):
    """Templates for different notification types"""
    
    notification_type = models.CharField(
        max_length=50,
        choices=NotificationType.choices,
        unique=True
    )
    
    # Templates for different channels
    title_template = models.CharField(max_length=255)
    email_subject_template = models.CharField(max_length=255)
    email_body_template = models.TextField()
    push_title_template = models.CharField(max_length=100)
    push_body_template = models.CharField(max_length=200)
    
    # Template variables documentation
    available_variables = models.JSONField(default=dict, blank=True)
    
    # Settings
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'notification_templates'
        ordering = ['notification_type', 'id']
    
    def __str__(self):
        return f"Template for {self.get_notification_type_display()}"
    
    def render_template(self, template_string, context):
        """Simple template rendering"""
        from django.template import Template, Context
        template = Template(template_string)
        return template.render(Context(context))
    
    def get_rendered_content(self, context):
        """Get all rendered templates"""
        return {
            'title': self.render_template(self.title_template, context),
            'email_subject': self.render_template(self.email_subject_template, context),
            'email_body': self.render_template(self.email_body_template, context),
            'push_title': self.render_template(self.push_title_template, context),
            'push_body': self.render_template(self.push_body_template, context),
        }

class PushDevice(models.Model):
    """
    Jeton de notification push (Expo) d'un appareil mobile rattaché à un
    utilisateur (équipe/agent). Permet d'envoyer une notification sur le
    téléphone lorsque son planning change.
    """
    class Platform(models.TextChoices):
        IOS = 'ios', 'iOS'
        ANDROID = 'android', 'Android'
        OTHER = 'other', 'Autre'

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='push_devices')
    # Chiffré : ce jeton permet d'ENVOYER une notification sur le téléphone du
    # salarié. Dans un dump volé, il donnerait de quoi pousser un message
    # crédible (hameçonnage) à toute la flotte. Réversible, puisqu'il faut le
    # transmettre tel quel au service push.
    token = EncryptedCharField(max_length=255, help_text="Jeton Expo (ExponentPushToken[...])")
    token_bidx = BlindIndexField(source='token', unique=True)
    platform = models.CharField(max_length=10, choices=Platform.choices, default=Platform.OTHER)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'push_devices'
        indexes = [models.Index(fields=['user', 'is_active'])]

    def __str__(self):
        # Jamais le jeton, même tronqué : __str__ finit dans les journaux,
        # l'admin Django et les remontées d'erreur.
        return f"{self.user_id} · {self.platform}"
