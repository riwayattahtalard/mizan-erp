from rest_framework import viewsets, status, permissions
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.pagination import PageNumberPagination
from django.db.models import Q, Count, Case, When, IntegerField
from django.utils import timezone
from datetime import datetime, timedelta
from django.shortcuts import get_object_or_404

from apps.core.crypto import blind_index
from apps.core.fields import lookup
from .models import Notification, NotificationSettings, NotificationTemplate, PushDevice
from .serializers import (
    NotificationSerializer, NotificationCreateSerializer, NotificationBulkActionSerializer,
    NotificationSettingsSerializer, NotificationStatsSerializer, NotificationTemplateSerializer,
    NotificationPreviewSerializer, PushDeviceSerializer
)
from rest_framework.permissions import IsAuthenticated
from apps.core.permissions import BASE_PERMISSIONS, HasCompanyAccess
from apps.core.tenant import get_request_company_id


class NotificationPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = 'page_size'
    max_page_size = 100


class NotificationViewSet(viewsets.ModelViewSet):
    """ViewSet for managing notifications"""
    
    serializer_class = NotificationSerializer
    permission_classes = BASE_PERMISSIONS
    pagination_class = NotificationPagination
    
    def get_serializer_class(self):
        if self.action == 'create':
            return NotificationCreateSerializer
        elif self.action == 'bulk_action':
            return NotificationBulkActionSerializer
        return NotificationSerializer
    
    def get_queryset(self):
        """Filter notifications for current user and company"""
        user = self.request.user
        company_id = get_request_company_id(self.request)
        
        queryset = Notification.objects.filter(
            recipient=user,
            company_id=company_id
        ).select_related('recipient', 'company', 'created_by', 'content_type')
        
        # Filter by read status
        is_read = self.request.query_params.get('is_read')
        if is_read is not None:
            queryset = queryset.filter(is_read=is_read.lower() == 'true')
        
        # Filter by notification type
        notification_type = self.request.query_params.get('type')
        if notification_type:
            queryset = queryset.filter(notification_type=notification_type)
        
        # Filter by priority
        priority = self.request.query_params.get('priority')
        if priority:
            queryset = queryset.filter(priority=priority)
        
        # Filter by date range
        date_from = self.request.query_params.get('date_from')
        date_to = self.request.query_params.get('date_to')
        
        if date_from:
            try:
                date_from = datetime.fromisoformat(date_from.replace('Z', '+00:00'))
                queryset = queryset.filter(created_at__gte=date_from)
            except ValueError:
                pass
        
        if date_to:
            try:
                date_to = datetime.fromisoformat(date_to.replace('Z', '+00:00'))
                queryset = queryset.filter(created_at__lte=date_to)
            except ValueError:
                pass
        
        # Search in title and message
        search = self.request.query_params.get('search')
        if search:
            queryset = queryset.filter(
                Q(title__icontains=search) | Q(message__icontains=search)
            )
        
        # Remove expired notifications
        queryset = queryset.filter(
            Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now())
        )
        
        return queryset.order_by('-created_at')
    
    def perform_create(self, serializer):
        """Set recipient and company when creating notification"""
        company_id = get_request_company_id(self.request)
        serializer.save(
            recipient=self.request.user,
            company_id=company_id,
            created_by=self.request.user
        )
    
    @action(detail=True, methods=['post'])
    def mark_read(self, request, pk=None):
        """Mark single notification as read"""
        notification = self.get_object()
        notification.mark_as_read()
        
        return Response({
            'status': 'success',
            'message': 'Notification marked as read'
        })
    
    @action(detail=True, methods=['post'])
    def mark_unread(self, request, pk=None):
        """Mark single notification as unread"""
        notification = self.get_object()
        notification.is_read = False
        notification.read_at = None
        notification.save(update_fields=['is_read', 'read_at'])
        
        return Response({
            'status': 'success',
            'message': 'Notification marked as unread'
        })
    
    @action(detail=False, methods=['post'])
    def mark_all_read(self, request):
        """Mark all notifications as read for current user"""
        company_id = get_request_company_id(request)
        
        updated_count = Notification.objects.filter(
            recipient=request.user,
            company_id=company_id,
            is_read=False
        ).update(
            is_read=True,
            read_at=timezone.now()
        )
        
        return Response({
            'status': 'success',
            'message': f'{updated_count} notifications marked as read'
        })
    
    @action(detail=False, methods=['post'])
    def bulk_action(self, request):
        """Perform bulk actions on notifications"""
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        
        notification_ids = serializer.validated_data['notification_ids']
        action_type = serializer.validated_data['action']
        
        company_id = get_request_company_id(request)
        
        # Get notifications belonging to current user
        notifications = Notification.objects.filter(
            id__in=notification_ids,
            recipient=request.user,
            company_id=company_id
        )
        
        if action_type == 'mark_read':
            updated_count = notifications.update(
                is_read=True,
                read_at=timezone.now()
            )
            message = f'{updated_count} notifications marked as read'
        
        elif action_type == 'mark_unread':
            updated_count = notifications.update(
                is_read=False,
                read_at=None
            )
            message = f'{updated_count} notifications marked as unread'
        
        elif action_type == 'delete':
            deleted_count = notifications.delete()[0]
            message = f'{deleted_count} notifications deleted'
        
        else:
            return Response(
                {'error': 'Invalid action'}, 
                status=status.HTTP_400_BAD_REQUEST
            )
        
        return Response({
            'status': 'success',
            'message': message
        })
    
    @action(detail=False, methods=['get'])
    def stats(self, request):
        """Get notification statistics"""
        user = request.user
        company_id = get_request_company_id(request)
        
        # Base queryset
        base_qs = Notification.objects.filter(
            recipient=user,
            company_id=company_id
        ).filter(
            Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now())
        )
        
        # Calculate stats
        total_count = base_qs.count()
        unread_count = base_qs.filter(is_read=False).count()
        
        # Today's notifications
        today = timezone.now().date()
        today_count = base_qs.filter(created_at__date=today).count()
        
        # High priority notifications
        high_priority_count = base_qs.filter(
            priority__in=['high', 'urgent'],
            is_read=False
        ).count()
        
        # Type breakdown
        type_breakdown = dict(
            base_qs.values('notification_type').annotate(
                count=Count('id')
            ).values_list('notification_type', 'count')
        )
        
        # Recent notifications (last 5 unread)
        recent_notifications = base_qs.filter(is_read=False)[:5]
        
        stats_data = {
            'total_count': total_count,
            'unread_count': unread_count,
            'today_count': today_count,
            'high_priority_count': high_priority_count,
            'type_breakdown': type_breakdown,
            'recent_notifications': recent_notifications
        }
        
        serializer = NotificationStatsSerializer(stats_data)
        return Response(serializer.data)
    
    @action(detail=False, methods=['delete'])
    def clear_read(self, request):
        """Delete all read notifications"""
        company_id = get_request_company_id(request)
        
        deleted_count = Notification.objects.filter(
            recipient=request.user,
            company_id=company_id,
            is_read=True
        ).delete()[0]
        
        return Response({
            'status': 'success',
            'message': f'{deleted_count} read notifications deleted'
        })


class NotificationSettingsViewSet(viewsets.ModelViewSet):
    """ViewSet for managing notification settings"""
    
    serializer_class = NotificationSettingsSerializer
    permission_classes = BASE_PERMISSIONS
    
    def get_queryset(self):
        """Filter settings for current user and company"""
        user = self.request.user
        company_id = get_request_company_id(self.request)
        
        return NotificationSettings.objects.filter(
            user=user,
            company_id=company_id
        )
    
    def get_object(self):
        """Get or create notification settings for current user/company"""
        user = self.request.user
        company_id = get_request_company_id(self.request)
        
        settings, created = NotificationSettings.objects.get_or_create(
            user=user, company_id=company_id)
        return settings

    def create(self, request, *args, **kwargs):
        # Un seul jeu de réglages par (utilisateur, société) : POST = mise à jour.
        serializer = self.get_serializer(self.get_object(), data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)
    
    @action(detail=False, methods=['get', 'put', 'patch'])
    def my_settings(self, request):
        """Get or update current user's notification settings"""
        settings = self.get_object()
        
        if request.method == 'GET':
            serializer = self.get_serializer(settings)
            return Response(serializer.data)
        
        elif request.method in ['PUT', 'PATCH']:
            partial = request.method == 'PATCH'
            serializer = self.get_serializer(settings, data=request.data, partial=partial)
            serializer.is_valid(raise_exception=True)
            serializer.save()
            
            return Response(serializer.data)


class NotificationTemplateViewSet(viewsets.ModelViewSet):
    """ViewSet for managing notification templates (admin only)"""
    
    serializer_class = NotificationTemplateSerializer
    permission_classes = [IsAuthenticated]
    queryset = NotificationTemplate.objects.all()
    
    def get_permissions(self):
        """Only allow admins to modify templates"""
        if self.action in ['create', 'update', 'partial_update', 'destroy']:
            self.permission_classes = [permissions.IsAdminUser]
        return super().get_permissions()
    
    @action(detail=False, methods=['post'])
    def preview(self, request):
        """Preview notification template with given context"""
        serializer = NotificationPreviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        
        notification_type = serializer.validated_data['notification_type']
        context_data = serializer.validated_data['context_data']
        
        try:
            template = NotificationTemplate.objects.get(notification_type=notification_type)
            rendered_content = template.get_rendered_content(context_data)
            
            return Response({
                'status': 'success',
                'rendered_content': rendered_content
            })
        
        except NotificationTemplate.DoesNotExist:
            return Response(
                {'error': 'Template not found'}, 
                status=status.HTTP_404_NOT_FOUND
            )
        
        except Exception as e:
            return Response(
                {'error': f'Template rendering error: {str(e)}'}, 
                status=status.HTTP_400_BAD_REQUEST
            )

class PushDeviceViewSet(viewsets.ViewSet):
    """
    Enregistre / supprime le jeton push (Expo) de l'appareil de l'utilisateur
    connecté. L'app mobile poste son jeton après login et le retire au logout.
    """
    permission_classes = [IsAuthenticated]

    def create(self, request):
        serializer = PushDeviceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        token = serializer.validated_data['token']
        platform = serializer.validated_data.get('platform', PushDevice.Platform.OTHER)
        # Un jeton appartient à un seul utilisateur : on (ré)attache à l'appelant.
        # Le jeton étant chiffré, l'unicité se joue sur son empreinte.
        device, _ = PushDevice.objects.update_or_create(
            token_bidx=blind_index(token),
            defaults={'user': request.user, 'platform': platform,
                      'is_active': True, 'token': token},
        )
        return Response(PushDeviceSerializer(device).data, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=['post'])
    def unregister(self, request):
        token = request.data.get('token')
        if token:
            lookup(PushDevice.objects.filter(user=request.user), 'token', token) \
                .update(is_active=False)
        return Response(status=status.HTTP_204_NO_CONTENT)
