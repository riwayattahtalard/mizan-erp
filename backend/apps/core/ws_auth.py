# backend/apps/core/ws_auth.py
"""
Authentification JWT des connexions WebSocket.

Le frontend (SPA/mobile) s'authentifie par jeton Bearer, pas par session ;
l'``AuthMiddlewareStack`` de Channels (sessions/cookies) ne peut donc pas
identifier l'utilisateur. Ce middleware lit le jeton d'accès simplejwt passé
en query string (``?token=...``) — les navigateurs ne permettent pas de poser
un header Authorization sur une connexion WebSocket.

Le jeton n'est jamais journalisé. En cas de jeton absent/invalide, l'utilisateur
reste anonyme et c'est au consumer de refuser la connexion.
"""
import logging
from urllib.parse import parse_qs

from channels.db import database_sync_to_async
from django.contrib.auth.models import AnonymousUser

logger = logging.getLogger(__name__)


@database_sync_to_async
def _get_user_from_token(raw_token):
    from rest_framework_simplejwt.authentication import JWTAuthentication

    try:
        auth = JWTAuthentication()
        validated = auth.get_validated_token(raw_token)
        return auth.get_user(validated)
    except Exception:  # noqa: BLE001 — tout échec = anonyme
        return AnonymousUser()


class JWTAuthMiddleware:
    """Pose ``scope['user']`` à partir du jeton JWT de la query string."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        query = parse_qs(scope.get('query_string', b'').decode())
        token = (query.get('token') or [None])[0]

        if token:
            scope['user'] = await _get_user_from_token(token)
        else:
            scope['user'] = AnonymousUser()

        return await self.inner(scope, receive, send)
