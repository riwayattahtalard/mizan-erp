# backend/apps/messaging/turn.py
"""
Serveurs ICE pour WebRTC (appels vocaux).

STUN suffit quand le pair-à-pair passe (majorité des cas) ; TURN (coturn,
auto-hébergé) sert de relais de secours derrière les NAT stricts/4G. coturn
est configuré en ``use-auth-secret`` : on génère ici des identifiants
éphémères (username = timestamp d'expiration, password = HMAC-SHA1 du secret
partagé) — aucun mot de passe statique ne circule.
"""
import base64
import hashlib
import hmac
import time

from django.conf import settings

# Durée de validité des identifiants TURN éphémères (12 h : couvre un long appel
# et une journée de travail sans re-fetch).
CREDENTIAL_TTL = 12 * 3600


def turn_credentials(secret, ttl=CREDENTIAL_TTL):
    """Identifiants éphémères coturn (mécanisme REST « use-auth-secret »)."""
    username = str(int(time.time()) + ttl)
    digest = hmac.new(secret.encode(), username.encode(), hashlib.sha1).digest()
    return username, base64.b64encode(digest).decode()


def ice_servers():
    """Liste ``iceServers`` prête pour RTCPeerConnection."""
    servers = [{'urls': [getattr(settings, 'STUN_URL', 'stun:stun.l.google.com:19302')]}]
    turn_url = getattr(settings, 'TURN_URL', '')
    turn_secret = getattr(settings, 'TURN_SECRET', '')
    if turn_url and turn_secret:
        username, credential = turn_credentials(turn_secret)
        servers.append({
            'urls': [turn_url],
            'username': username,
            'credential': credential,
        })
    return servers
