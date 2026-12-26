# backend/apps/messaging/presence.py
"""
Présence « en ligne » basée sur les connexions WebSocket du chat.

Un compteur de connexions par utilisateur/société vit dans le cache (Redis) :
incrémenté à la connexion, décrémenté à la déconnexion. Plusieurs onglets ou
appareils comptent chacun pour 1 — l'utilisateur ne passe hors-ligne que
lorsque sa dernière connexion se ferme. Le TTL sert de filet de sécurité si un
process meurt sans exécuter les déconnexions (nettoyage automatique).
"""
from django.core.cache import cache

# Filet de sécurité : une connexion « fantôme » disparaît au bout d'une heure.
_TTL = 3600


def _key(company_id, user_id):
    return f'chat_online:{company_id}:{user_id}'


def connection_opened(company_id, user_id):
    """Retourne True si c'est la première connexion (=> diffuser « en ligne »)."""
    key = _key(company_id, user_id)
    try:
        count = cache.incr(key)
    except ValueError:  # clé absente
        cache.set(key, 1, _TTL)
        return True
    return count == 1


def connection_closed(company_id, user_id):
    """Retourne True si c'était la dernière connexion (=> diffuser « hors ligne »)."""
    key = _key(company_id, user_id)
    try:
        count = cache.decr(key)
    except ValueError:
        return True
    if count <= 0:
        cache.delete(key)
        return True
    return False


def online_user_ids(company_id, member_ids):
    """Filtre ``member_ids`` sur ceux ayant au moins une connexion active."""
    keys = {_key(company_id, uid): uid for uid in member_ids}
    found = cache.get_many(list(keys.keys()))
    return [keys[k] for k, v in found.items() if v and int(v) > 0]
