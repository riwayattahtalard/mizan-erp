import json
import logging
from channels.generic.websocket import AsyncWebsocketConsumer
from channels.db import database_sync_to_async
from django.contrib.auth.models import AnonymousUser
from apps.users.models import User

logger = logging.getLogger(__name__)


class NotificationConsumer(AsyncWebsocketConsumer):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = None
        self.company_id = None
        self.group_name = None

    async def connect(self):
        """Handle WebSocket connection"""
        try:
            # Get user and company from query params or headers
            self.user = self.scope.get("user")
            
            if isinstance(self.user, AnonymousUser) or not self.user:
                logger.warning("Anonymous user attempted to connect to notification WebSocket")
                await self.close()
                return

            # Get company ID from query string or URL
            query_params = dict(self.scope['query_string'].decode().split('&')[i].split('=') for i in range(len(self.scope['query_string'].decode().split('&'))) if '=' in self.scope['query_string'].decode().split('&')[i]) if self.scope['query_string'] else {}
            
            self.company_id = query_params.get('company_id')
            
            if not self.company_id:
                logger.warning(f"User {self.user.email} attempted to connect without company_id")
                await self.close()
                return

            # Verify user has access to this company
            has_access = await self.verify_company_access()
            if not has_access:
                logger.warning(f"User {self.user.email} denied access to company {self.company_id}")
                await self.close()
                return

            # Create unique group name for user + company combination
            self.group_name = f"notifications_user_{self.user.id}_company_{self.company_id}"
            
            # Join notification group
            await self.channel_layer.group_add(
                self.group_name,
                self.channel_name
            )
            
            await self.accept()
            logger.info(f"User {self.user.email} connected to notification WebSocket for company {self.company_id}")
            
            # Send initial notification count
            await self.send_notification_stats()
            
        except Exception as e:
            logger.error(f"Error in WebSocket connect: {e}")
            await self.close()

    async def disconnect(self, close_code):
        """Handle WebSocket disconnection"""
        if self.group_name:
            await self.channel_layer.group_discard(
                self.group_name,
                self.channel_name
            )
            logger.info(f"User {self.user.email if self.user else 'Unknown'} disconnected from notification WebSocket")

    async def receive(self, text_data):
        """Handle messages from WebSocket"""
        try:
            data = json.loads(text_data)
            message_type = data.get('type')
            
            if message_type == 'mark_notification_read':
                notification_id = data.get('notification_id')
                if notification_id:
                    await self.mark_notification_read(notification_id)
                    
            elif message_type == 'request_stats':
                await self.send_notification_stats()
                
            elif message_type == 'ping':
                await self.send(text_data=json.dumps({
                    'type': 'pong',
                    'timestamp': data.get('timestamp')
                }))
                
        except json.JSONDecodeError:
            logger.error("Received invalid JSON from WebSocket")
        except Exception as e:
            logger.error(f"Error handling WebSocket message: {e}")

    async def notification_created(self, event):
        """Handle notification_created event from group"""
        await self.send(text_data=json.dumps({
            'type': 'notification_created',
            'notification': event['notification'],
            'stats': event.get('stats')
        }))

    async def notification_updated(self, event):
        """Handle notification_updated event from group"""
        await self.send(text_data=json.dumps({
            'type': 'notification_updated',
            'notification': event['notification'],
            'stats': event.get('stats')
        }))

    async def notification_stats(self, event):
        """Handle notification_stats event from group"""
        await self.send(text_data=json.dumps({
            'type': 'notification_stats',
            'stats': event['stats']
        }))

    @database_sync_to_async
    def verify_company_access(self):
        """Verify user has access to the specified company"""
        try:
            return self.user.companies.filter(
                id=self.company_id,
                usercompanyrole__is_active=True
            ).exists()
        except Exception:
            return False

    @database_sync_to_async
    def mark_notification_read(self, notification_id):
        """Mark a notification as read"""
        try:
            from .models import Notification
            from django.utils import timezone
            
            notification = Notification.objects.get(
                id=notification_id,
                recipient=self.user,
                company_id=self.company_id
            )
            
            if not notification.is_read:
                notification.is_read = True
                notification.read_at = timezone.now()
                notification.save(update_fields=['is_read', 'read_at'])
                
                # Send updated stats to all user's connections
                self.send_stats_to_user()
                
        except Notification.DoesNotExist:
            logger.warning(f"Notification {notification_id} not found for user {self.user.email}")
        except Exception as e:
            logger.error(f"Error marking notification {notification_id} as read: {e}")

    @database_sync_to_async
    def get_notification_stats(self):
        """Get notification statistics for the user"""
        try:
            from .models import Notification
            from django.db.models import Q
            from django.utils import timezone
            
            notifications = Notification.objects.filter(
                recipient=self.user,
                company_id=self.company_id
            ).filter(
                Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now())
            )
            
            total_count = notifications.count()
            unread_count = notifications.filter(is_read=False).count()
            today_count = notifications.filter(created_at__date=timezone.now().date()).count()
            high_priority_count = notifications.filter(
                priority__in=['high', 'urgent'],
                is_read=False
            ).count()
            
            return {
                'total_count': total_count,
                'unread_count': unread_count,
                'today_count': today_count,
                'high_priority_count': high_priority_count
            }
            
        except Exception as e:
            logger.error(f"Error getting notification stats: {e}")
            return {
                'total_count': 0,
                'unread_count': 0,
                'today_count': 0,
                'high_priority_count': 0
            }

    async def send_notification_stats(self):
        """Send current notification stats to client"""
        stats = await self.get_notification_stats()
        await self.send(text_data=json.dumps({
            'type': 'notification_stats',
            'stats': stats
        }))

    def send_stats_to_user(self):
        """Send updated stats to all user connections (called from sync context)"""
        from asgiref.sync import async_to_sync
        from channels.layers import get_channel_layer
        
        try:
            channel_layer = get_channel_layer()
            stats = self.get_notification_stats()
            
            async_to_sync(channel_layer.group_send)(
                self.group_name,
                {
                    'type': 'notification_stats',
                    'stats': stats
                }
            )
        except Exception as e:
            logger.error(f"Error sending stats to user: {e}")


# Utility functions for sending WebSocket messages
def send_notification_to_user(user_id, company_id, notification_data):
    """Send a notification to a specific user via WebSocket"""
    from asgiref.sync import async_to_sync
    from channels.layers import get_channel_layer
    
    try:
        channel_layer = get_channel_layer()
        group_name = f"notifications_user_{user_id}_company_{company_id}"
        
        async_to_sync(channel_layer.group_send)(
            group_name,
            {
                'type': 'notification_created',
                'notification': notification_data
            }
        )
    except Exception as e:
        logger.error(f"Error sending notification to user {user_id}: {e}")


def send_stats_update_to_user(user_id, company_id, stats):
    """Send updated stats to a specific user via WebSocket"""
    from asgiref.sync import async_to_sync
    from channels.layers import get_channel_layer
    
    try:
        channel_layer = get_channel_layer()
        group_name = f"notifications_user_{user_id}_company_{company_id}"
        
        async_to_sync(channel_layer.group_send)(
            group_name,
            {
                'type': 'notification_stats',
                'stats': stats
            }
        )
    except Exception as e:
        logger.error(f"Error sending stats update to user {user_id}: {e}")