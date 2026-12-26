"""Payload FCM de send_push : canal Android, priorité, durée de vie."""
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase

from apps.notifications import push


def _envoyer(**kwargs):
    reponse = MagicMock(status_code=200)
    with patch.object(push, '_get_credentials', return_value=(object(), 'projet')), \
            patch.object(push, '_access_token', return_value='jeton'), \
            patch.object(push.requests, 'post', return_value=reponse) as post:
        envoyes = push.send_push(['appareil'], 'Titre', 'Corps', **kwargs)
    return envoyes, post.call_args.kwargs['json']['message']['android']


class SendPushPayloadTests(SimpleTestCase):
    def test_defaut_canal_planning_sans_ttl(self):
        envoyes, android = _envoyer()
        self.assertEqual(envoyes, 1)
        self.assertEqual(android['notification']['channel_id'], 'planning')
        self.assertNotIn('ttl', android)
        self.assertNotIn('notification_priority', android['notification'])

    def test_appel_canal_calls_priorite_max_et_ttl(self):
        _, android = _envoyer(channel='calls', ttl=45)
        self.assertEqual(android['priority'], 'high')
        self.assertEqual(android['ttl'], '45s')
        self.assertEqual(android['notification']['channel_id'], 'calls')
        self.assertEqual(android['notification']['notification_priority'], 'PRIORITY_MAX')
        self.assertEqual(android['notification']['visibility'], 'PUBLIC')
