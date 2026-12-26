"""
Envoi de notifications push aux appareils mobiles via Firebase Cloud Messaging
(FCM HTTP v1). Service Google gratuit ; aucun intermédiaire (auto-hébergé).

Configuration : ``FCM_CREDENTIALS_FILE`` (settings) = chemin du JSON de compte
de service Firebase. Si absent, l'envoi est un no-op silencieux (push désactivé).

Les échecs sont journalisés mais ne lèvent jamais d'exception : un push raté ne
doit pas casser l'opération métier qui l'a déclenché. Les jetons rejetés par FCM
(appareil désinscrit) sont automatiquement désactivés.
"""
import logging
import threading

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

FCM_SCOPE = 'https://www.googleapis.com/auth/firebase.messaging'

# Credentials FCM mis en cache (le rafraîchissement du jeton OAuth2 est géré par
# la lib google-auth ; on réutilise l'objet entre les appels).
_lock = threading.Lock()
_credentials = None
_project_id = None


def _get_credentials():
    """Charge (une fois) les credentials du compte de service Firebase."""
    global _credentials, _project_id
    path = getattr(settings, 'FCM_CREDENTIALS_FILE', '')
    if not path:
        return None, None
    with _lock:
        if _credentials is None:
            from google.oauth2 import service_account
            _credentials = service_account.Credentials.from_service_account_file(
                path, scopes=[FCM_SCOPE],
            )
            _project_id = _credentials.project_id
    return _credentials, _project_id


def _access_token(credentials):
    """Renvoie un jeton OAuth2 valide (rafraîchi si nécessaire)."""
    from google.auth.transport.requests import Request
    if not credentials.valid:
        credentials.refresh(Request())
    return credentials.token


def send_to_users(users, title, body, data=None, sound='default'):
    """Pousse un message aux appareils d'une liste d'utilisateurs.

    Existe parce que ``NotificationService.create_notification`` n'envoie PAS
    de push : son ``send_push`` interne est un gabarit inachevé qui journalise
    et marque le message comme envoyé. Chaque appelant devait donc rassembler
    les jetons lui-même, et ceux qui l'oubliaient créaient une notification que
    personne ne recevait sur son téléphone.

    Accepte des utilisateurs ou des identifiants. Respecte la préférence
    ``push_notifications`` de chacun, et ne lève jamais : un push raté ne doit
    pas casser l'opération métier qui l'a déclenché.
    """
    from apps.notifications.models import PushDevice

    try:
        ids = []
        for u in users or []:
            if isinstance(u, int):
                ids.append(u)
            elif u is not None and getattr(u, 'push_notifications', True):
                ids.append(u.pk)
        if not ids:
            return 0

        tokens = list(PushDevice.objects.filter(
            user_id__in=ids, is_active=True).values_list('token', flat=True))
        # Aucun appareil joignable : on s'arrête là plutôt que d'entrer dans
        # l'envoi pour en ressortir aussitôt.
        if not tokens:
            return 0
        return send_push(tokens, title, body, data=data, sound=sound)
    except Exception:  # noqa: BLE001
        logger.warning('Push groupé échoué', exc_info=True)
        return 0


def send_push(tokens, title, body, data=None, sound='default', channel='planning', ttl=None):
    """
    Envoie une notification (avec son) aux jetons FCM fournis.

    ``channel`` : canal Android créé par l'app (``planning`` ou ``calls``) ;
    ``calls`` sonne en priorité maximale, visible sur l'écran verrouillé.
    ``ttl`` (secondes) : FCM abandonne le message au-delà — un « Appel
    entrant » livré quand le téléphone se rallume n'a plus de sens.

    Renvoie le nombre de messages acceptés par FCM. Désactive les jetons
    invalides (UNREGISTERED / INVALID_ARGUMENT).
    """
    tokens = [t for t in (tokens or []) if t]
    if not tokens:
        return 0

    credentials, project_id = _get_credentials()
    if not credentials:
        logger.info('FCM non configuré (FCM_CREDENTIALS_FILE vide) — push ignoré.')
        return 0

    # FCM v1 attend des valeurs de data en chaînes de caractères.
    str_data = {k: str(v) for k, v in (data or {}).items()}
    url = f'https://fcm.googleapis.com/v1/projects/{project_id}/messages:send'

    sent = 0
    dead = []
    try:
        token_header = _access_token(credentials)
    except Exception as e:  # noqa: BLE001
        logger.warning('FCM auth échouée : %s', e)
        return 0

    headers = {'Authorization': f'Bearer {token_header}', 'Content-Type': 'application/json'}
    android = {
        'priority': 'high',
        'notification': {'sound': sound, 'channel_id': channel},
    }
    if channel == 'calls':
        android['notification'].update(
            notification_priority='PRIORITY_MAX', visibility='PUBLIC')
    if ttl:
        android['ttl'] = f'{int(ttl)}s'
    for device_token in tokens:
        message = {
            'message': {
                'token': device_token,
                'notification': {'title': title, 'body': body},
                'data': str_data,
                'android': android,
            }
        }
        try:
            resp = requests.post(url, json=message, headers=headers, timeout=10)
            if resp.status_code == 200:
                sent += 1
            elif resp.status_code in (400, 404):
                # Jeton invalide ou appareil désinscrit -> à désactiver.
                err = (resp.json().get('error', {}) or {}).get('status', '')
                if err in ('NOT_FOUND', 'UNREGISTERED', 'INVALID_ARGUMENT'):
                    dead.append(device_token)
                logger.info('FCM a rejeté un jeton (%s): %s', resp.status_code, err)
            else:
                logger.warning('FCM erreur %s: %s', resp.status_code, resp.text[:200])
        except Exception as e:  # noqa: BLE001 — un push ne doit jamais propager
            logger.warning('Envoi FCM échoué : %s', e)

    if dead:
        from .models import PushDevice
        PushDevice.objects.filter(token__in=dead).update(is_active=False)
        logger.info('Désactivé %d jeton(s) push invalide(s).', len(dead))
    return sent
