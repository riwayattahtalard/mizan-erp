from rest_framework import serializers
from django.contrib.contenttypes.models import ContentType
from .models import Notification, NotificationSettings, NotificationTemplate, PushDevice


class NotificationSerializer(serializers.ModelSerializer):
    """Serializer for Notification model"""
    
    recipient_name = serializers.CharField(source='recipient.get_full_name', read_only=True)
    company_name = serializers.CharField(source='company.name', read_only=True)
    created_by_name = serializers.CharField(source='created_by.get_full_name', read_only=True)
    time_ago = serializers.SerializerMethodField()
    action_data = serializers.SerializerMethodField()
    
    class Meta:
        model = Notification
        fields = [
            'id', 'title', 'message', 'notification_type', 'priority',
            'recipient', 'recipient_name', 'company', 'company_name',
            'is_read', 'read_at', 'email_sent', 'push_sent',
            'content_type', 'object_id', 'data', 'action_url',
            'expires_at', 'created_by', 'created_by_name', 'created_at',
            'updated_at', 'time_ago', 'action_data'
        ]
        read_only_fields = [
            'recipient', 'company', 'email_sent', 'push_sent',
            'created_by', 'created_at', 'updated_at', 'read_at'
        ]
    
    def get_time_ago(self, obj):
        """Calculate time ago in human readable format"""
        from django.utils.timesince import timesince
        return timesince(obj.created_at)
    
    def get_action_data(self, obj):
        """Get action data for frontend routing"""
        return obj.get_action_data()


class NotificationCreateSerializer(serializers.ModelSerializer):
    """Serializer for creating notifications"""
    
    class Meta:
        model = Notification
        fields = [
            'title', 'message', 'notification_type', 'priority',
            'recipient', 'company', 'content_type', 'object_id',
            'data', 'action_url', 'expires_at'
        ]
    
    def create(self, validated_data):
        # Set created_by from request user
        request = self.context.get('request')
        if request and request.user:
            validated_data['created_by'] = request.user
        
        return super().create(validated_data)


class NotificationBulkActionSerializer(serializers.Serializer):
    """Serializer for bulk notification actions"""
    
    ACTION_CHOICES = [
        ('mark_read', 'Mark as Read'),
        ('mark_unread', 'Mark as Unread'),
        ('delete', 'Delete'),
    ]
    
    notification_ids = serializers.ListField(
        child=serializers.IntegerField(),
        allow_empty=False
    )
    action = serializers.ChoiceField(choices=ACTION_CHOICES)


class NotificationSettingsSerializer(serializers.ModelSerializer):
    """Serializer for NotificationSettings model"""
    
    user_name = serializers.CharField(source='user.get_full_name', read_only=True)
    company_name = serializers.CharField(source='company.name', read_only=True)
    
    class Meta:
        model = NotificationSettings
        fields = [
            'id', 'user', 'user_name', 'company', 'company_name',
            'enabled', 'contact_notifications', 'site_notifications',
            'contract_notifications', 'invoice_notifications',
            'user_notifications', 'system_notifications',
            'quiet_hours_enabled', 'quiet_hours_start', 'quiet_hours_end',
            'weekend_notifications', 'created_at', 'updated_at'
        ]
        read_only_fields = ['user', 'company', 'created_at', 'updated_at']


class NotificationStatsSerializer(serializers.Serializer):
    """Serializer for notification statistics"""
    
    total_count = serializers.IntegerField()
    unread_count = serializers.IntegerField()
    today_count = serializers.IntegerField()
    high_priority_count = serializers.IntegerField()
    type_breakdown = serializers.DictField()
    recent_notifications = NotificationSerializer(many=True)


class NotificationTemplateSerializer(serializers.ModelSerializer):
    """Serializer for NotificationTemplate model"""
    
    class Meta:
        model = NotificationTemplate
        fields = [
            'id', 'notification_type', 'title_template',
            'email_subject_template', 'email_body_template',
            'push_title_template', 'push_body_template',
            'available_variables', 'is_active', 'created_at', 'updated_at'
        ]
        read_only_fields = ['created_at', 'updated_at']


class NotificationPreviewSerializer(serializers.Serializer):
    """Serializer for previewing notification templates"""
    
    notification_type = serializers.CharField()
    context_data = serializers.DictField()
    
    def validate_notification_type(self, value):
        """Validate notification type exists"""
        try:
            NotificationTemplate.objects.get(notification_type=value)
        except NotificationTemplate.DoesNotExist:
            raise serializers.ValidationError("Template for this notification type does not exist")
        return value

class PushDeviceSerializer(serializers.ModelSerializer):
    """Enregistrement d'un jeton push Expo pour l'appareil de l'utilisateur."""

    # Déclaré explicitement pour retirer le UniqueValidator auto-ajouté par le
    # ModelSerializer (token unique=True). Sinon une re-connexion avec un jeton
    # déjà connu renvoie 400 : la (ré)association à l'utilisateur courant et la
    # réactivation sont gérées par update_or_create dans la vue.
    token = serializers.CharField(max_length=255)

    class Meta:
        model = PushDevice
        fields = ['id', 'token', 'platform', 'is_active', 'updated_at']
        read_only_fields = ['id', 'is_active', 'updated_at']
