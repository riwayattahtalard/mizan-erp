# backend/apps/messaging/services.py
"""
Diffusion des événements de messagerie.

Chaque utilisateur connecté rejoint un groupe Channels par société
(``chat_user_<user_id>_c<company_id>``) ; tous ses appareils/onglets reçoivent
donc les mêmes événements. Les participants hors-ligne sont couverts par une
notification push FCM. Aucun de ces envois ne doit faire échouer l'opération
métier qui l'a déclenché.
"""
import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer

logger = logging.getLogger(__name__)


def user_group_name(user_id, company_id):
    return f'chat_user_{user_id}_c{company_id}'


def company_group_name(company_id):
    """Groupe société entière (présence en ligne)."""
    return f'chat_company_c{company_id}'


def _broadcast(company_id, user_ids, event):
    """Envoie ``event`` (dict avec 'type' handler du consumer) à chaque utilisateur."""
    try:
        channel_layer = get_channel_layer()
        if channel_layer is None:
            return
        for user_id in user_ids:
            async_to_sync(channel_layer.group_send)(
                user_group_name(user_id, company_id), event,
            )
    except Exception as e:  # noqa: BLE001 — la diffusion temps réel est best-effort
        logger.warning('Diffusion WebSocket messagerie échouée : %s', e)


def _participant_ids(conversation):
    return list(conversation.participant_links.values_list('user_id', flat=True))


def notify_new_message(message, message_data):
    """Nouveau message : WS à tous les participants + push FCM aux autres."""
    conversation = message.conversation
    participant_ids = _participant_ids(conversation)

    _broadcast(conversation.company_id, participant_ids, {
        'type': 'chat_message',
        'message': message_data,
        'conversation_id': conversation.id,
    })

    others = [uid for uid in participant_ids if uid != message.sender_id]
    if not others:
        return
    try:
        from apps.notifications.models import PushDevice
        from apps.notifications.push import send_push

        tokens = list(
            PushDevice.objects.filter(user_id__in=others, is_active=True)
            .values_list('token', flat=True)
        )
        from .serializers import message_preview

        sender_name = ''
        if message.sender:
            sender_name = message.sender.get_full_name() or message.sender.username
        title = conversation.name or sender_name or 'Nouveau message'
        body = (f'{sender_name} : ' if conversation.name and sender_name else '') + message_preview(message)
        send_push(
            tokens, title, body[:240],
            data={
                'type': 'chat_message',
                'conversation_id': conversation.id,
                'message_id': message.id,
            },
        )
    except Exception as e:  # noqa: BLE001
        logger.warning('Push FCM messagerie échoué : %s', e)


def notify_conversation_created(conversation, conversation_data_by_user):
    """Nouvelle conversation : prévient chaque participant (payload personnalisé)."""
    for user_id, data in conversation_data_by_user.items():
        _broadcast(conversation.company_id, [user_id], {
            'type': 'chat_conversation_created',
            'conversation': data,
        })


def notify_message_deleted(conversation, message_id):
    """Message supprimé : chaque client remplace la bulle par « supprimé »."""
    _broadcast(conversation.company_id, _participant_ids(conversation), {
        'type': 'chat_message_deleted',
        'conversation_id': conversation.id,
        'message_id': message_id,
    })


def notify_message_updated(conversation, message_data):
    """Message édité : chaque client remplace le contenu de la bulle."""
    _broadcast(conversation.company_id, _participant_ids(conversation), {
        'type': 'chat_message_updated',
        'conversation_id': conversation.id,
        'message': message_data,
    })


def notify_presence(company_id, user_id, online):
    """Diffuse le changement de présence à toute la société."""
    try:
        channel_layer = get_channel_layer()
        if channel_layer is None:
            return
        async_to_sync(channel_layer.group_send)(
            company_group_name(company_id),
            {'type': 'chat_presence', 'user_id': user_id, 'online': online},
        )
    except Exception as e:  # noqa: BLE001
        logger.warning('Diffusion présence échouée : %s', e)


def notify_conversation_updated(conversation, extra_user_ids=None):
    """Groupe renommé ou membres modifiés : chaque client recharge sa liste."""
    user_ids = set(_participant_ids(conversation)) | set(extra_user_ids or [])
    _broadcast(conversation.company_id, user_ids, {
        'type': 'chat_conversation_updated',
        'conversation_id': conversation.id,
    })


def notify_read(conversation, reader_id, read_at):
    """Accusé de lecture : informe les autres participants."""
    others = [uid for uid in _participant_ids(conversation) if uid != reader_id]
    _broadcast(conversation.company_id, others, {
        'type': 'chat_read',
        'conversation_id': conversation.id,
        'user_id': reader_id,
        'read_at': read_at.isoformat(),
    })


def notify_typing(conversation, typer, company_id):
    """Indicateur « en train d'écrire » (éphémère, jamais persisté)."""
    others = [uid for uid in _participant_ids(conversation) if uid != typer.id]
    _broadcast(company_id, others, {
        'type': 'chat_typing',
        'conversation_id': conversation.id,
        'user_id': typer.id,
        'user_name': typer.get_full_name() or typer.username,
    })
