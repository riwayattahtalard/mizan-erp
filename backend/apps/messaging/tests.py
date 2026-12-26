# backend/apps/messaging/tests.py
"""Tests de la messagerie interne : conversations, messages, non-lus, isolation."""
import tempfile

from asgiref.sync import sync_to_async
from channels.testing import WebsocketCommunicator
from django.contrib.auth.models import AnonymousUser
from django.test import override_settings
from rest_framework.test import APIClient

from apps.core.tests.crud_base import CompanyAPITestCase, make_admin
from apps.users.models import User, UserCompanyRole

BASE = '/api/v1/messaging/conversations/'


# Les uploads des tests vont dans un répertoire temporaire, pas dans media/.
@override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix='mizan-test-media-'))
class MessagingAPITests(CompanyAPITestCase):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        # Un collègue dans la même société que l'admin A.
        cls.colleague = make_admin(cls.company, 'colleague_a')

    def _create_direct(self):
        response = self.client.post(BASE, {'participant_ids': [self.colleague.id]}, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        return response.data

    # ---- Conversations -----------------------------------------------------

    def test_create_direct_conversation_and_dedup(self):
        conv = self._create_direct()
        self.assertFalse(conv['is_group'])
        self.assertEqual(len(conv['participants']), 2)

        # Recréer la même paire renvoie la conversation existante (200, même id).
        response = self.client.post(BASE, {'participant_ids': [self.colleague.id]}, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['id'], conv['id'])

    def test_create_group_conversation(self):
        third = make_admin(self.company, 'third_a')
        response = self.client.post(BASE, {
            'participant_ids': [self.colleague.id, third.id],
            'name': 'Équipe chantier',
        }, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertTrue(response.data['is_group'])
        self.assertEqual(response.data['display_name'], 'Équipe chantier')
        self.assertEqual(len(response.data['participants']), 3)

    def test_cannot_add_participant_from_other_company(self):
        response = self.client.post(BASE, {'participant_ids': [self.other_user.id]}, format='json')
        self.assertEqual(response.status_code, 400)

    # ---- Messages ------------------------------------------------------------

    def test_send_and_list_messages(self):
        conv = self._create_direct()
        url = f"{BASE}{conv['id']}/messages/"

        response = self.client.post(url, {'content': 'Bonjour !'}, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.data['content'], 'Bonjour !')
        self.assertEqual(response.data['sender']['id'], self.user.id)

        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data['results']), 1)
        self.assertFalse(response.data['has_more'])

    def test_messages_pagination_before(self):
        conv = self._create_direct()
        url = f"{BASE}{conv['id']}/messages/"
        for i in range(60):
            self.client.post(url, {'content': f'msg {i}'}, format='json')

        response = self.client.get(url)
        self.assertEqual(len(response.data['results']), 50)
        self.assertTrue(response.data['has_more'])
        oldest_id = response.data['results'][0]['id']

        response = self.client.get(url, {'before': oldest_id})
        self.assertEqual(len(response.data['results']), 10)
        self.assertFalse(response.data['has_more'])

    def test_unread_count_and_mark_read(self):
        conv = self._create_direct()
        url = f"{BASE}{conv['id']}/messages/"
        self.client.post(url, {'content': 'Salut'}, format='json')

        # Côté destinataire : 1 non lu.
        colleague_client = APIClient()
        colleague_client.force_authenticate(self.colleague)
        colleague_client.credentials(HTTP_X_COMPANY_ID=str(self.company.id))

        response = colleague_client.get(f'{BASE}unread-count/')
        self.assertEqual(response.data['unread_count'], 1)
        response = colleague_client.get(BASE)
        self.assertEqual(response.data[0]['unread_count'], 1)

        # Marquer lu -> plus de non-lus.
        response = colleague_client.post(f"{BASE}{conv['id']}/read/")
        self.assertEqual(response.status_code, 200)
        response = colleague_client.get(f'{BASE}unread-count/')
        self.assertEqual(response.data['unread_count'], 0)

        # L'expéditeur n'a jamais de non-lus sur ses propres messages.
        response = self.client.get(f'{BASE}unread-count/')
        self.assertEqual(response.data['unread_count'], 0)

    def test_send_voice_message(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        conv = self._create_direct()
        url = f"{BASE}{conv['id']}/messages/"
        audio = SimpleUploadedFile('voice.m4a', b'fake-audio-bytes', content_type='audio/mp4')

        response = self.client.post(
            url, {'attachment': audio, 'duration_seconds': 7}, format='multipart',
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.data['attachment_type'], 'audio')
        self.assertEqual(response.data['duration_seconds'], 7)
        self.assertTrue(response.data['attachment_url'].startswith('/api/v1/media/chat/'))

        # L'aperçu de la conversation affiche le libellé vocal.
        response = self.client.get(BASE)
        self.assertEqual(response.data[0]['last_message']['content'], '🎤 Message vocal')

    def test_send_file_attachment(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        conv = self._create_direct()
        url = f"{BASE}{conv['id']}/messages/"

        image = SimpleUploadedFile('photo.png', b'\x89PNG fake', content_type='image/png')
        response = self.client.post(url, {'attachment': image}, format='multipart')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.data['attachment_type'], 'image')
        self.assertTrue(response.data['attachment_name'].endswith('.png'))
        self.assertGreater(response.data['attachment_size'], 0)

        doc = SimpleUploadedFile('devis.pdf', b'%PDF fake', content_type='application/pdf')
        response = self.client.post(
            url, {'attachment': doc, 'content': 'Le devis en PJ'}, format='multipart',
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.data['attachment_type'], 'file')
        self.assertEqual(response.data['content'], 'Le devis en PJ')

        # Aperçus dans la liste des conversations.
        response = self.client.get(BASE)
        self.assertEqual(response.data[0]['last_message']['content'], 'Le devis en PJ')

    def test_empty_message_rejected(self):
        conv = self._create_direct()
        response = self.client.post(f"{BASE}{conv['id']}/messages/", {'content': ''}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_edit_own_message(self):
        conv = self._create_direct()
        url = f"{BASE}{conv['id']}/messages/"
        msg = self.client.post(url, {'content': 'brouilon'}, format='json').data

        response = self.client.patch(f"{url}{msg['id']}/", {'content': 'brouillon corrigé'}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data['content'], 'brouillon corrigé')
        self.assertIsNotNone(response.data['edited_at'])

    def test_delete_own_message(self):
        conv = self._create_direct()
        url = f"{BASE}{conv['id']}/messages/"
        msg = self.client.post(url, {'content': 'à supprimer'}, format='json').data

        response = self.client.delete(f"{url}{msg['id']}/")
        self.assertEqual(response.status_code, 200, response.content)

        # La bulle reste mais vide, marquée supprimée.
        listing = self.client.get(url).data['results']
        self.assertTrue(listing[0]['is_deleted'])
        self.assertEqual(listing[0]['content'], '')

        # L'aperçu de conversation est neutralisé.
        response = self.client.get(BASE)
        self.assertEqual(response.data[0]['last_message']['content'], 'Message supprimé')

        # Un message supprimé ne se modifie plus.
        response = self.client.patch(f"{url}{msg['id']}/", {'content': 'x'}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_cannot_touch_others_message(self):
        conv = self._create_direct()
        url = f"{BASE}{conv['id']}/messages/"
        msg = self.client.post(url, {'content': 'de A'}, format='json').data

        colleague_client = APIClient()
        colleague_client.force_authenticate(self.colleague)
        colleague_client.credentials(HTTP_X_COMPANY_ID=str(self.company.id))

        self.assertEqual(colleague_client.delete(f"{url}{msg['id']}/").status_code, 403)
        self.assertEqual(
            colleague_client.patch(f"{url}{msg['id']}/", {'content': 'piraté'}, format='json').status_code,
            403,
        )

    def test_search_messages(self):
        conv = self._create_direct()
        url = f"{BASE}{conv['id']}/messages/"
        self.client.post(url, {'content': 'Rendez-vous chantier Nord lundi'}, format='json')
        self.client.post(url, {'content': 'ok pour moi'}, format='json')

        response = self.client.get(f'{BASE}search/', {'q': 'chantier'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data['results']), 1)
        self.assertIn('chantier', response.data['results'][0]['content'])

        # Un tiers non participant ne trouve rien.
        outsider = make_admin(self.company, 'searcher_x')
        client = APIClient()
        client.force_authenticate(outsider)
        client.credentials(HTTP_X_COMPANY_ID=str(self.company.id))
        response = client.get(f'{BASE}search/', {'q': 'chantier'})
        self.assertEqual(response.data['results'], [])

    def test_reads_exposed_on_conversation(self):
        conv = self._create_direct()
        self.client.post(f"{BASE}{conv['id']}/messages/", {'content': 'coucou'}, format='json')
        response = self.client.get(BASE)
        reads = response.data[0]['reads']
        # L'expéditeur a un repère de lecture, le destinataire pas encore.
        self.assertIsNotNone(reads[str(self.user.id)])
        self.assertIsNone(reads[str(self.colleague.id)])

    # ---- Gestion des groupes -------------------------------------------------

    def _create_group(self, *extra_users):
        ids = [u.id for u in extra_users] or [self.colleague.id, make_admin(self.company, 'g3').id]
        response = self.client.post(BASE, {
            'participant_ids': ids, 'name': 'Groupe', 'is_group': True,
        }, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        return response.data

    def test_rename_group(self):
        conv = self._create_group()
        response = self.client.post(f"{BASE}{conv['id']}/rename/", {'name': 'Chantier Nord'}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data['display_name'], 'Chantier Nord')

        # Une conversation directe ne se renomme pas.
        direct = self._create_direct()
        response = self.client.post(f"{BASE}{direct['id']}/rename/", {'name': 'X'}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_participants_add_and_remove(self):
        newbie = make_admin(self.company, 'newbie_a')
        conv = self._create_group()

        # Ajout par le créateur.
        response = self.client.post(f"{BASE}{conv['id']}/participants/", {'add_ids': [newbie.id]}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIn(newbie.id, [p['id'] for p in response.data['participants']])

        # Retrait par le créateur.
        response = self.client.post(f"{BASE}{conv['id']}/participants/", {'remove_ids': [newbie.id]}, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(newbie.id, [p['id'] for p in response.data['participants']])

    def test_non_creator_cannot_remove_others_but_can_leave(self):
        conv = self._create_group(self.colleague, make_admin(self.company, 'g4'))

        colleague_client = APIClient()
        colleague_client.force_authenticate(self.colleague)
        colleague_client.credentials(HTTP_X_COMPANY_ID=str(self.company.id))

        # Retirer le créateur : interdit.
        response = colleague_client.post(
            f"{BASE}{conv['id']}/participants/", {'remove_ids': [self.user.id]}, format='json',
        )
        self.assertEqual(response.status_code, 403)

        # Se retirer soi-même (quitter) : permis.
        response = colleague_client.post(
            f"{BASE}{conv['id']}/participants/", {'remove_ids': [self.colleague.id]}, format='json',
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'left')
        response = colleague_client.get(f"{BASE}{conv['id']}/")
        self.assertEqual(response.status_code, 404)

    def test_cannot_add_foreign_company_member_to_group(self):
        conv = self._create_group()
        response = self.client.post(
            f"{BASE}{conv['id']}/participants/", {'add_ids': [self.other_user.id]}, format='json',
        )
        self.assertEqual(response.status_code, 400)

    # ---- Isolation -----------------------------------------------------------

    def test_non_participant_cannot_see_conversation(self):
        conv = self._create_direct()
        outsider = make_admin(self.company, 'outsider_a')
        outsider_client = APIClient()
        outsider_client.force_authenticate(outsider)
        outsider_client.credentials(HTTP_X_COMPANY_ID=str(self.company.id))

        response = outsider_client.get(BASE)
        self.assertEqual(response.status_code, 200)
        self.assertEqual([c['id'] for c in response.data], [])

        response = outsider_client.get(f"{BASE}{conv['id']}/")
        self.assertEqual(response.status_code, 404)

        response = outsider_client.post(
            f"{BASE}{conv['id']}/messages/", {'content': 'intrusion'}, format='json',
        )
        self.assertEqual(response.status_code, 404)

    def test_tenant_isolation(self):
        conv = self._create_direct()

        other_client = APIClient()
        other_client.force_authenticate(self.other_user)
        other_client.credentials(HTTP_X_COMPANY_ID=str(self.other_company.id))

        response = other_client.get(f"{BASE}{conv['id']}/")
        self.assertEqual(response.status_code, 404)

    def test_module_restriction(self):
        """Un utilisateur restreint sans le module 'messaging' est refusé."""
        restricted = User.objects.create_user(
            username='restricted_a', email='restricted_a@example.com', password='pw',
            default_company=self.company,
        )
        UserCompanyRole.objects.create(
            user=restricted, company=self.company, role='employee', is_active=True,
            allowed_modules=['contacts'],
        )
        client = APIClient()
        client.force_authenticate(restricted)
        client.credentials(HTTP_X_COMPANY_ID=str(self.company.id))

        response = client.get(BASE)
        self.assertEqual(response.status_code, 403)


class IceServersTests(CompanyAPITestCase):

    def test_stun_only_by_default(self):
        response = self.client.get(f'{BASE}ice-servers/')
        self.assertEqual(response.status_code, 200)
        servers = response.data['iceServers']
        self.assertEqual(len(servers), 1)
        self.assertTrue(servers[0]['urls'][0].startswith('stun:'))

    def test_turn_with_ephemeral_credentials(self):
        import base64
        import hashlib
        import hmac

        from django.test import override_settings

        with override_settings(TURN_URL='turn:pi.example.com:3478', TURN_SECRET='s3cret'):
            response = self.client.get(f'{BASE}ice-servers/')
        servers = response.data['iceServers']
        self.assertEqual(len(servers), 2)
        turn = servers[1]
        self.assertEqual(turn['urls'], ['turn:pi.example.com:3478'])
        # username = timestamp d'expiration ; credential = HMAC-SHA1(secret, username).
        expected = base64.b64encode(
            hmac.new(b's3cret', turn['username'].encode(), hashlib.sha1).digest()
        ).decode()
        self.assertEqual(turn['credential'], expected)


class ChatConsumerTests(CompanyAPITestCase):
    """Connexion WebSocket : authentification, tenant, et réception d'événements."""

    def _communicator(self, user, company_id):
        from apps.messaging.consumers import ChatConsumer
        comm = WebsocketCommunicator(
            ChatConsumer.as_asgi(), f'/ws/chat/?company_id={company_id}',
        )
        comm.scope['user'] = user
        return comm

    async def _next_non_presence(self, comm):
        """Prochain événement hors présence.

        Ne « purge » jamais par timeout : un receive expiré ANNULE l'application
        côté asgiref, ce qui tuerait le consumer en plein test.
        """
        for _ in range(5):
            event = await comm.receive_json_from(timeout=2)
            if event['type'] != 'chat_presence':
                return event
        self.fail('Uniquement des événements de présence reçus')

    async def test_anonymous_rejected(self):
        comm = self._communicator(AnonymousUser(), self.company.id)
        connected, _ = await comm.connect()
        self.assertFalse(connected)

    async def test_wrong_company_rejected(self):
        comm = self._communicator(self.user, self.other_company.id)
        connected, _ = await comm.connect()
        self.assertFalse(connected)

    async def test_connect_and_receive_broadcast(self):
        comm = self._communicator(self.user, self.company.id)
        connected, _ = await comm.connect()
        self.assertTrue(connected)

        from apps.messaging.services import _broadcast
        await sync_to_async(_broadcast)(self.company.id, [self.user.id], {
            'type': 'chat_message',
            'conversation_id': 1,
            'message': {'id': 1, 'content': 'hello'},
        })

        event = await self._next_non_presence(comm)
        self.assertEqual(event['type'], 'chat_message')
        self.assertEqual(event['message']['content'], 'hello')
        await comm.disconnect()

    async def test_call_signaling_relay(self):
        """L'offre d'appel est relayée à l'autre participant, pas à un tiers."""
        from apps.messaging.models import Conversation, ConversationParticipant

        colleague = await sync_to_async(make_admin)(self.company, 'callee_x')
        conversation = await sync_to_async(Conversation.objects.create)(
            company=self.company, is_group=False,
        )
        await sync_to_async(ConversationParticipant.objects.bulk_create)([
            ConversationParticipant(conversation=conversation, user=self.user),
            ConversationParticipant(conversation=conversation, user=colleague),
        ])

        caller = self._communicator(self.user, self.company.id)
        callee = self._communicator(colleague, self.company.id)
        self.assertTrue((await caller.connect())[0])
        self.assertTrue((await callee.connect())[0])

        await caller.send_json_to({
            'type': 'call_invite',
            'conversation_id': conversation.id,
            'call_id': 'call-123',
            'sdp': {'type': 'offer', 'sdp': 'v=0 fake'},
        })

        event = await self._next_non_presence(callee)
        self.assertEqual(event['type'], 'call_signal')
        self.assertEqual(event['kind'], 'invite')
        self.assertEqual(event['call_id'], 'call-123')
        self.assertEqual(event['from']['id'], self.user.id)
        self.assertEqual(event['sdp']['type'], 'offer')

        # Réponse dans l'autre sens.
        await callee.send_json_to({
            'type': 'call_answer',
            'conversation_id': conversation.id,
            'call_id': 'call-123',
            'to_user_id': self.user.id,
            'sdp': {'type': 'answer', 'sdp': 'v=0 fake'},
        })
        event = await self._next_non_presence(caller)
        self.assertEqual(event['kind'], 'answer')

        await caller.disconnect()
        await callee.disconnect()

    async def test_call_history_answered_with_duration(self):
        """Cycle complet : CallLog 'answered' + durée + résumé dans le fil."""
        from apps.messaging.models import CallLog, Conversation, ConversationParticipant, Message

        colleague = await sync_to_async(make_admin)(self.company, 'hist_x')
        conversation = await sync_to_async(Conversation.objects.create)(
            company=self.company, is_group=False,
        )
        await sync_to_async(ConversationParticipant.objects.bulk_create)([
            ConversationParticipant(conversation=conversation, user=self.user),
            ConversationParticipant(conversation=conversation, user=colleague),
        ])

        caller = self._communicator(self.user, self.company.id)
        callee = self._communicator(colleague, self.company.id)
        self.assertTrue((await caller.connect())[0])
        self.assertTrue((await callee.connect())[0])

        await caller.send_json_to({
            'type': 'call_invite', 'conversation_id': conversation.id,
            'call_id': 'hist-1', 'sdp': {'type': 'offer', 'sdp': 'x'},
        })
        event = await self._next_non_presence(callee)
        self.assertEqual(event['kind'], 'invite')

        await callee.send_json_to({
            'type': 'call_answer', 'conversation_id': conversation.id,
            'call_id': 'hist-1', 'to_user_id': self.user.id,
            'sdp': {'type': 'answer', 'sdp': 'x'},
        })
        event = await self._next_non_presence(caller)
        self.assertEqual(event['kind'], 'answer')

        await caller.send_json_to({
            'type': 'call_end', 'conversation_id': conversation.id,
            'call_id': 'hist-1', 'to_user_id': colleague.id, 'reason': 'hangup',
        })
        # Les deux participants reçoivent le message résumé de l'appel.
        event = await self._next_non_presence(caller)
        self.assertEqual(event['type'], 'chat_message')
        self.assertEqual(event['message']['attachment_type'], 'call')
        self.assertIn('Appel vocal', event['message']['content'])

        log = await sync_to_async(CallLog.objects.get)(call_id='hist-1')
        self.assertEqual(log.status, CallLog.Status.ANSWERED)
        self.assertIsNotNone(log.answered_at)
        self.assertIsNotNone(log.ended_at)
        self.assertIsNotNone(log.duration_seconds)

        # Un second call_end (l'autre côté raccroche aussi) ne duplique rien.
        await callee.send_json_to({
            'type': 'call_end', 'conversation_id': conversation.id,
            'call_id': 'hist-1', 'to_user_id': self.user.id, 'reason': 'hangup',
        })
        await callee.send_json_to({'type': 'ping'})
        # File du callee jusqu'au pong : signaux d'appel + UN seul résumé.
        summaries = 0
        while True:
            event = await self._next_non_presence(callee)
            if event['type'] == 'pong':
                break
            if event['type'] == 'chat_message':
                summaries += 1
        self.assertEqual(summaries, 1)
        count = await sync_to_async(
            Message.objects.filter(conversation=conversation, attachment_type='call').count
        )()
        self.assertEqual(count, 1)

        await caller.disconnect()
        await callee.disconnect()

    async def test_call_history_missed(self):
        """Sans réponse : CallLog 'missed' + « Appel manqué » dans le fil."""
        from apps.messaging.models import CallLog, Conversation, ConversationParticipant

        colleague = await sync_to_async(make_admin)(self.company, 'hist_y')
        conversation = await sync_to_async(Conversation.objects.create)(
            company=self.company, is_group=False,
        )
        await sync_to_async(ConversationParticipant.objects.bulk_create)([
            ConversationParticipant(conversation=conversation, user=self.user),
            ConversationParticipant(conversation=conversation, user=colleague),
        ])

        caller = self._communicator(self.user, self.company.id)
        self.assertTrue((await caller.connect())[0])
        await caller.send_json_to({
            'type': 'call_invite', 'conversation_id': conversation.id,
            'call_id': 'hist-2', 'sdp': {'type': 'offer', 'sdp': 'x'},
        })
        await caller.send_json_to({
            'type': 'call_end', 'conversation_id': conversation.id,
            'call_id': 'hist-2', 'reason': 'timeout',
        })
        event = await self._next_non_presence(caller)
        self.assertEqual(event['type'], 'chat_message')
        self.assertEqual(event['message']['content'], '📞 Appel manqué')

        log = await sync_to_async(CallLog.objects.get)(call_id='hist-2')
        self.assertEqual(log.status, CallLog.Status.MISSED)
        self.assertIsNone(log.duration_seconds)

        await caller.disconnect()

    async def test_pending_call_replayed_on_connect(self):
        """App fermée : l'invitation (et les ICE) sont rejouées à la connexion."""
        from apps.messaging.models import Conversation, ConversationParticipant

        colleague = await sync_to_async(make_admin)(self.company, 'offline_x')
        conversation = await sync_to_async(Conversation.objects.create)(
            company=self.company, is_group=False,
        )
        await sync_to_async(ConversationParticipant.objects.bulk_create)([
            ConversationParticipant(conversation=conversation, user=self.user),
            ConversationParticipant(conversation=conversation, user=colleague),
        ])

        # L'appelant invite et envoie un candidat ICE alors que le destinataire
        # est HORS-LIGNE (aucun consumer connecté pour lui).
        caller = self._communicator(self.user, self.company.id)
        self.assertTrue((await caller.connect())[0])
        await caller.send_json_to({
            'type': 'call_invite',
            'conversation_id': conversation.id,
            'call_id': 'call-replay',
            'sdp': {'type': 'offer', 'sdp': 'v=0 fake'},
        })
        await caller.send_json_to({
            'type': 'call_ice',
            'conversation_id': conversation.id,
            'call_id': 'call-replay',
            'candidate': {'candidate': 'candidate:1 fake', 'sdpMid': '0'},
        })
        # Sentinelle : garantit que les deux signaux ont été traités.
        await caller.send_json_to({'type': 'ping'})
        event = await self._next_non_presence(caller)
        self.assertEqual(event['type'], 'pong')

        # Le destinataire se connecte (app réveillée par le push) : il reçoit
        # l'invitation puis le candidat, dans cet ordre.
        callee = self._communicator(colleague, self.company.id)
        self.assertTrue((await callee.connect())[0])
        event = await self._next_non_presence(callee)
        self.assertEqual(event['type'], 'call_signal')
        self.assertEqual(event['kind'], 'invite')
        self.assertEqual(event['call_id'], 'call-replay')
        event = await self._next_non_presence(callee)
        self.assertEqual(event['kind'], 'ice')
        self.assertEqual(event['candidate']['sdpMid'], '0')

        await caller.disconnect()
        await callee.disconnect()

    async def test_pending_call_not_replayed_after_end(self):
        """L'appelant a raccroché avant la connexion : rien n'est rejoué."""
        from apps.messaging.models import Conversation, ConversationParticipant

        colleague = await sync_to_async(make_admin)(self.company, 'offline_y')
        conversation = await sync_to_async(Conversation.objects.create)(
            company=self.company, is_group=False,
        )
        await sync_to_async(ConversationParticipant.objects.bulk_create)([
            ConversationParticipant(conversation=conversation, user=self.user),
            ConversationParticipant(conversation=conversation, user=colleague),
        ])

        caller = self._communicator(self.user, self.company.id)
        self.assertTrue((await caller.connect())[0])
        await caller.send_json_to({
            'type': 'call_invite',
            'conversation_id': conversation.id,
            'call_id': 'call-gone',
            'sdp': {'type': 'offer', 'sdp': 'x'},
        })
        await caller.send_json_to({
            'type': 'call_end',
            'conversation_id': conversation.id,
            'call_id': 'call-gone',
            'reason': 'cancelled',
        })
        await caller.send_json_to({'type': 'ping'})
        event = await self._next_non_presence(caller)
        self.assertEqual(event['type'], 'pong')

        callee = self._communicator(colleague, self.company.id)
        self.assertTrue((await callee.connect())[0])
        # Sentinelle : le prochain événement non-présence doit être le pong,
        # pas une invitation fantôme.
        await callee.send_json_to({'type': 'ping'})
        event = await self._next_non_presence(callee)
        self.assertEqual(event['type'], 'pong', f'invitation rejouée à tort : {event}')

        await caller.disconnect()
        await callee.disconnect()

    async def test_call_signal_not_relayed_outside_conversation(self):
        """Pas de conversation commune => aucun signal relayé."""
        from apps.messaging.models import Conversation

        stranger = await sync_to_async(make_admin)(self.company, 'stranger_x')
        conversation = await sync_to_async(Conversation.objects.create)(
            company=self.company, is_group=False,
        )

        caller = self._communicator(self.user, self.company.id)
        target = self._communicator(stranger, self.company.id)
        self.assertTrue((await caller.connect())[0])
        self.assertTrue((await target.connect())[0])

        await caller.send_json_to({
            'type': 'call_invite',
            'conversation_id': conversation.id,
            'call_id': 'call-999',
            'sdp': {'type': 'offer', 'sdp': 'x'},
        })
        # Le ping/pong sert de sentinelle : quand le pong du caller revient, le
        # relais (s'il avait eu lieu) serait déjà dans la file du target.
        await caller.send_json_to({'type': 'ping'})
        event = await self._next_non_presence(caller)
        self.assertEqual(event['type'], 'pong')

        await target.send_json_to({'type': 'ping'})
        event = await self._next_non_presence(target)
        self.assertEqual(event['type'], 'pong', f'signal relayé à tort : {event}')

        await caller.disconnect()
        await target.disconnect()
