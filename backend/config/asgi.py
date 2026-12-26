import os

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.development')

from django.core.asgi import get_asgi_application

# Initialize Django ASGI application early to ensure the AppRegistry
# is populated before importing code that may import ORM models.
django_asgi_app = get_asgi_application()

from channels.routing import ProtocolTypeRouter, URLRouter
from channels.security.websocket import AllowedHostsOriginValidator

from apps.core.ws_auth import JWTAuthMiddleware
from apps.notifications.routing import websocket_urlpatterns as notification_urlpatterns
from apps.messaging.routing import websocket_urlpatterns as messaging_urlpatterns

application = ProtocolTypeRouter({
    "http": django_asgi_app,
    "websocket": AllowedHostsOriginValidator(
        JWTAuthMiddleware(
            URLRouter(
                notification_urlpatterns + messaging_urlpatterns
            )
        )
    ),
})
