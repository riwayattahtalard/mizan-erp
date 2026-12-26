# backend/apps/messaging/consumers.py
"""
Consumer WebSocket de la messagerie interne.

L'envoi de messages passe par l'API REST (fiable, réutilise permissions et
pagination) ; le WebSocket ne sert qu'à *recevoir* les événements en temps réel
(nouveau message, accusé de lecture, « en train d'écrire », nouvelle
conversation) et à émettre l'indicateur de frappe.
"""
import json
import logging

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from django.contrib.auth.models import AnonymousUser
from urllib.parse import parse_qs

from .services import company_group_name, user_group_name

logger = logging.getLogger(__name__)

# Invitation d'appel « en attente » : conservée le temps de la sonnerie pour
# être rejouée si le destinataire se (re)connecte pendant ce laps de temps —
# typiquement une app mobile fermée qui démarre après le tap sur la
# notification push. Sans cela, le signal émis vers un groupe vide est perdu.
PENDING_CALL_TTL = 50          # durée de vie de l'entrée en cache (s)
PENDING_CALL_MAX_AGE = 40      # au-delà, on ne rejoue plus (l'appelant a raccroché à 45 s)


def _pending_call_key(company_id, user_id):
    return f'pending_call:{company_id}:{user_id}'


def _call_summary_label(status, duration_seconds):
    """Texte du résumé d'appel affiché dans le fil de conversation."""
    from .models import CallLog

    if status == CallLog.Status.ANSWERED:
        total = duration_seconds or 0
        m, s = divmod(total, 60)
        duration = f'{m} min {s:02d} s' if m else f'{s} s'
        return f'📞 Appel vocal · {duration}'
    return {
        CallLog.Status.MISSED: '📞 Appel manqué',
        CallLog.Status.REJECTED: '📞 Appel refusé',
        CallLog.Status.BUSY: '📞 Appel manqué (occupé)',
    }.get(status, '📞 Appel annulé')


class ChatConsumer(AsyncWebsocketConsumer):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = None
        self.company_id = None
        self.group_name = None
        self.company_group = None

    async def connect(self):
        self.user = self.scope.get('user')
        if isinstance(self.user, AnonymousUser) or not getattr(self.user, 'is_authenticated', False):
            await self.close(code=4001)
            return

        query = parse_qs(self.scope.get('query_string', b'').decode())
        raw_company = (query.get('company_id') or [None])[0]
        try:
            self.company_id = int(raw_company)
        except (TypeError, ValueError):
            await self.close(code=4003)
            return

        if not await self._has_company_access():
            logger.warning(
                'Chat WS refusé : %s sans accès à la société %s',
                self.user, self.company_id,
            )
            await self.close(code=4003)
            return

        self.group_name = user_group_name(self.user.id, self.company_id)
        self.company_group = company_group_name(self.company_id)
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.channel_layer.group_add(self.company_group, self.channel_name)
        await self.accept()

        # Présence : « en ligne » diffusé à la société sur la première connexion.
        if await self._presence_opened():
            await self._broadcast_presence(True)

        # Un appel sonne-t-il pour cet utilisateur ? (app réveillée par le push)
        await self._replay_pending_call()

    async def disconnect(self, close_code):
        if self.group_name:
            await self.channel_layer.group_discard(self.group_name, self.channel_name)
        if self.company_group:
            await self.channel_layer.group_discard(self.company_group, self.channel_name)
            if await self._presence_closed():
                await self._broadcast_presence(False)

    async def receive(self, text_data):
        try:
            data = json.loads(text_data)
        except json.JSONDecodeError:
            return

        message_type = data.get('type')
        if message_type == 'typing':
            conversation_id = data.get('conversation_id')
            if conversation_id:
                await self._notify_typing(conversation_id)
        elif message_type in ('call_invite', 'call_answer', 'call_ice', 'call_end'):
            await self._relay_call(message_type, data)
        elif message_type == 'ping':
            await self.send(text_data=json.dumps({
                'type': 'pong', 'timestamp': data.get('timestamp'),
            }))

    # ---- Événements reçus du channel layer --------------------------------

    async def chat_message(self, event):
        await self.send(text_data=json.dumps({
            'type': 'chat_message',
            'conversation_id': event['conversation_id'],
            'message': event['message'],
        }))

    async def chat_read(self, event):
        await self.send(text_data=json.dumps({
            'type': 'chat_read',
            'conversation_id': event['conversation_id'],
            'user_id': event['user_id'],
            'read_at': event['read_at'],
        }))

    async def chat_typing(self, event):
        await self.send(text_data=json.dumps({
            'type': 'chat_typing',
            'conversation_id': event['conversation_id'],
            'user_id': event['user_id'],
            'user_name': event['user_name'],
        }))

    async def chat_conversation_created(self, event):
        await self.send(text_data=json.dumps({
            'type': 'chat_conversation_created',
            'conversation': event['conversation'],
        }))

    async def chat_conversation_updated(self, event):
        await self.send(text_data=json.dumps({
            'type': 'chat_conversation_updated',
            'conversation_id': event['conversation_id'],
        }))

    async def chat_message_deleted(self, event):
        await self.send(text_data=json.dumps({
            'type': 'chat_message_deleted',
            'conversation_id': event['conversation_id'],
            'message_id': event['message_id'],
        }))

    async def chat_message_updated(self, event):
        await self.send(text_data=json.dumps({
            'type': 'chat_message_updated',
            'conversation_id': event['conversation_id'],
            'message': event['message'],
        }))

    async def chat_presence(self, event):
        await self.send(text_data=json.dumps({
            'type': 'chat_presence',
            'user_id': event['user_id'],
            'online': event['online'],
        }))

    async def call_signal(self, event):
        await self.send(text_data=json.dumps({
            'type': 'call_signal',
            'kind': event['kind'],
            'conversation_id': event['conversation_id'],
            'call_id': event['call_id'],
            'from': event['from'],
            'sdp': event.get('sdp'),
            'candidate': event.get('candidate'),
            'reason': event.get('reason'),
        }))

    # ---- Signalisation d'appel (WebRTC) -------------------------------------
    #
    # Le serveur ne fait que relayer offre/réponse/candidats ICE entre les deux
    # participants d'une conversation directe : l'audio passe ensuite en
    # pair-à-pair (ou via TURN), jamais par Django.

    async def _relay_call(self, message_type, data):
        conversation_id = data.get('conversation_id')
        call_id = data.get('call_id')
        if not conversation_id or not call_id:
            return

        target_id = await self._call_target(conversation_id, data.get('to_user_id'))
        if target_id is None:
            return

        kind = message_type.removeprefix('call_')
        event = {
            'type': 'call_signal',
            'kind': kind,
            'conversation_id': conversation_id,
            'call_id': str(call_id)[:64],
            'from': {
                'id': self.user.id,
                'name': self.user.get_full_name() or self.user.username,
            },
            'sdp': data.get('sdp'),
            'candidate': data.get('candidate'),
            'reason': data.get('reason'),
        }
        await self.channel_layer.group_send(
            user_group_name(target_id, self.company_id), event,
        )

        if kind == 'invite':
            # Mémorise l'invitation : rejouée si le destinataire se connecte
            # pendant la sonnerie (app fermée réveillée par le push).
            await self._store_pending_call(target_id, event)
            await self._log_call_invite(conversation_id, event['call_id'], target_id)
            await self._push_call_invite(target_id, conversation_id, call_id)
        elif kind == 'ice':
            # Les candidats émis pendant que le destinataire est hors-ligne
            # seraient perdus : on les accroche à l'invitation en attente.
            await self._append_pending_candidate(target_id, event)
        elif kind in ('answer', 'end'):
            # Appel décroché/terminé : plus rien à rejouer, ni pour l'autre
            # ni pour soi-même (refus d'un appel qu'on avait en attente).
            await self._clear_pending_call(target_id)
            await self._clear_pending_call(self.user.id)
            if kind == 'answer':
                await self._log_call_answer(event['call_id'])
            else:
                # Clôture : historise et poste le résumé dans le fil
                # (« Appel vocal · 3 min 24 », « Appel manqué »...).
                summary = await self._log_call_end(event['call_id'], data.get('reason'))
                if summary:
                    message_data, participant_ids = summary
                    for uid in participant_ids:
                        await self.channel_layer.group_send(
                            user_group_name(uid, self.company_id),
                            {
                                'type': 'chat_message',
                                'conversation_id': conversation_id,
                                'message': message_data,
                            },
                        )

    @database_sync_to_async
    def _call_target(self, conversation_id, to_user_id):
        """Destinataire du signal : l'autre participant de la conversation directe.

        Vérifie que l'appelant ET le destinataire sont bien participants — un
        signal ne peut jamais être relayé hors de la conversation.
        """
        from .models import Conversation

        conversation = Conversation.objects.filter(
            id=conversation_id,
            company_id=self.company_id,
            is_group=False,
            participant_links__user_id=self.user.id,
        ).first()
        if conversation is None:
            return None
        others = list(
            conversation.participant_links
            .exclude(user_id=self.user.id)
            .values_list('user_id', flat=True)
        )
        if not others:
            return None
        if to_user_id is not None and int(to_user_id) not in others:
            return None
        return int(to_user_id) if to_user_id is not None else others[0]

    @database_sync_to_async
    def _push_call_invite(self, target_id, conversation_id, call_id):
        """Push FCM « appel entrant » pour réveiller le téléphone hors app."""
        try:
            from apps.notifications.models import PushDevice
            from apps.notifications.push import send_push

            tokens = list(
                PushDevice.objects.filter(user_id=target_id, is_active=True)
                .values_list('token', flat=True)
            )
            caller = self.user.get_full_name() or self.user.username
            send_push(
                tokens, 'Appel entrant', f'{caller} vous appelle — ouvrez l’application.',
                data={
                    'type': 'call_invite',
                    'conversation_id': conversation_id,
                    'call_id': call_id,
                },
                channel='calls', ttl=45,  # au-delà, l'invitation a expiré
            )
        except Exception as e:  # noqa: BLE001 — le push ne doit pas casser l'appel
            logger.warning('Push appel entrant échoué : %s', e)

    # ---- Historique des appels (CallLog + résumé dans le fil) ----------------

    @database_sync_to_async
    def _log_call_invite(self, conversation_id, call_id, target_id):
        from .models import CallLog
        try:
            CallLog.objects.get_or_create(
                call_id=call_id,
                defaults={
                    'conversation_id': conversation_id,
                    'caller': self.user,
                    'callee_id': target_id,
                },
            )
        except Exception as e:  # noqa: BLE001 — l'historique ne doit pas casser l'appel
            logger.warning('Journalisation appel (invite) échouée : %s', e)

    @database_sync_to_async
    def _log_call_answer(self, call_id):
        from django.utils import timezone
        from .models import CallLog
        try:
            CallLog.objects.filter(call_id=call_id, answered_at__isnull=True).update(
                status=CallLog.Status.ANSWERED, answered_at=timezone.now(),
            )
        except Exception as e:  # noqa: BLE001
            logger.warning('Journalisation appel (answer) échouée : %s', e)

    @database_sync_to_async
    def _log_call_end(self, call_id, reason):
        """Clôture le CallLog et poste le résumé dans la conversation.

        Retourne ``(message_data, participant_ids)`` ou ``None``. Les deux
        côtés envoient souvent ``call_end`` : seul le premier clôture (les
        suivants trouvent ``ended_at`` déjà posé et ne font rien).
        """
        from django.utils import timezone
        from .models import CallLog, Conversation, Message
        from .serializers import MessageSerializer

        try:
            log = CallLog.objects.filter(call_id=call_id, ended_at__isnull=True).first()
            if log is None:
                return None
            now = timezone.now()
            log.ended_at = now
            if log.answered_at:
                log.status = CallLog.Status.ANSWERED
                log.duration_seconds = max(0, int((now - log.answered_at).total_seconds()))
            else:
                log.status = {
                    'rejected': CallLog.Status.REJECTED,
                    'busy': CallLog.Status.BUSY,
                    'timeout': CallLog.Status.MISSED,
                    'missed': CallLog.Status.MISSED,
                    'connection_lost': CallLog.Status.MISSED,
                }.get(reason, CallLog.Status.CANCELLED)
            log.save()

            message = Message.objects.create(
                conversation_id=log.conversation_id,
                sender=log.caller,
                content=_call_summary_label(log.status, log.duration_seconds),
                attachment_type=Message.AttachmentType.CALL,
                duration_seconds=log.duration_seconds,
            )
            Conversation.objects.filter(id=log.conversation_id).update(last_message_at=now)
            # L'appelant a évidemment « vu » sa propre entrée d'appel.
            if log.caller_id:
                message.conversation.participant_links.filter(
                    user_id=log.caller_id,
                ).update(last_read_at=now)

            participant_ids = list(
                message.conversation.participant_links.values_list('user_id', flat=True)
            )
            return MessageSerializer(message).data, participant_ids
        except Exception as e:  # noqa: BLE001
            logger.warning('Journalisation appel (end) échouée : %s', e)
            return None

    # ---- Invitation d'appel en attente (rejeu à la connexion) ----------------

    @database_sync_to_async
    def _store_pending_call(self, target_id, event):
        import time
        from django.core.cache import cache
        cache.set(
            _pending_call_key(self.company_id, target_id),
            {'event': event, 'candidates': [], 'ts': time.time()},
            PENDING_CALL_TTL,
        )

    @database_sync_to_async
    def _append_pending_candidate(self, target_id, event):
        from django.core.cache import cache
        key = _pending_call_key(self.company_id, target_id)
        pending = cache.get(key)
        if pending and pending['event']['call_id'] == event['call_id']:
            pending['candidates'].append(event)
            cache.set(key, pending, PENDING_CALL_TTL)

    @database_sync_to_async
    def _clear_pending_call(self, user_id):
        from django.core.cache import cache
        cache.delete(_pending_call_key(self.company_id, user_id))

    @database_sync_to_async
    def _get_pending_call(self):
        import time
        from django.core.cache import cache
        pending = cache.get(_pending_call_key(self.company_id, self.user.id))
        if not pending or time.time() - pending['ts'] > PENDING_CALL_MAX_AGE:
            return None
        return pending

    async def _replay_pending_call(self):
        pending = await self._get_pending_call()
        if not pending:
            return
        await self.call_signal(pending['event'])
        for candidate_event in pending['candidates']:
            await self.call_signal(candidate_event)

    # ---- Présence ----------------------------------------------------------

    async def _broadcast_presence(self, online):
        await self.channel_layer.group_send(self.company_group, {
            'type': 'chat_presence', 'user_id': self.user.id, 'online': online,
        })

    @database_sync_to_async
    def _presence_opened(self):
        from .presence import connection_opened
        return connection_opened(self.company_id, self.user.id)

    @database_sync_to_async
    def _presence_closed(self):
        from .presence import connection_closed
        return connection_closed(self.company_id, self.user.id)

    # ---- Accès BDD ---------------------------------------------------------

    @database_sync_to_async
    def _has_company_access(self):
        from apps.core.tenant import user_has_company_access
        return user_has_company_access(self.user, self.company_id)

    @database_sync_to_async
    def _notify_typing(self, conversation_id):
        from .models import Conversation
        from .services import notify_typing

        conversation = Conversation.objects.filter(
            id=conversation_id,
            company_id=self.company_id,
            participant_links__user_id=self.user.id,
        ).first()
        if conversation:
            notify_typing(conversation, self.user, self.company_id)
