# backend/apps/core/tests/test_encrypted_tokens.py
"""
Jetons de capacité chiffrés : portail client, signature de devis, invitations,
appareils push.

Deux propriétés à tenir ensemble, et c'est tout l'intérêt du blind index :
le jeton est illisible dans un dump, et le lien envoyé au client marche encore.
"""
import secrets

from django.db import connection

from apps.billing.models import SalesOrder
from apps.contacts.models import Contact
from apps.core import crypto
from apps.core.fields import lookup
from apps.core.tests.crud_base import CompanyAPITestCase
from apps.notifications.models import PushDevice
from apps.users.models import UserInvitation


def raw_value(table, column, pk):
    with connection.cursor() as cursor:
        cursor.execute(f'SELECT {column} FROM {table} WHERE id = %s', [pk])
        row = cursor.fetchone()
    return '' if row is None or row[0] is None else str(row[0])


class PortalTokenTests(CompanyAPITestCase):

    def setUp(self):
        super().setUp()
        self.token = secrets.token_urlsafe(36)
        self.contact = Contact.objects.create(
            company=self.company, name='Client Test', portal_token=self.token)

    def test_the_token_is_unreadable_in_the_database(self):
        stored = raw_value('contacts', 'portal_token', self.contact.id)
        self.assertNotIn(self.token, stored)
        self.assertTrue(crypto.is_encrypted(stored))

    def test_the_application_reads_it_back(self):
        self.assertEqual(Contact.objects.get(pk=self.contact.pk).portal_token, self.token)

    def test_the_link_still_resolves(self):
        """Le test qui protège du pire : un lien portail devenu introuvable."""
        found = lookup(Contact.objects, 'portal_token', self.token).first()
        self.assertEqual(found, self.contact)

    def test_a_wrong_token_finds_nothing(self):
        self.assertIsNone(lookup(Contact.objects, 'portal_token', secrets.token_urlsafe(36)).first())

    def test_regenerating_revokes_the_previous_link(self):
        self.contact.portal_token = secrets.token_urlsafe(36)
        self.contact.save(update_fields=['portal_token', 'portal_token_bidx'])
        self.assertIsNone(lookup(Contact.objects, 'portal_token', self.token).first())

    def test_contacts_without_a_token_do_not_collide(self):
        """L'empreinte est nulle quand il n'y a pas de jeton : l'unicité tient."""
        for index in range(3):
            Contact.objects.create(company=self.company, name=f'Sans portail {index}')
        self.assertEqual(Contact.objects.filter(portal_token__isnull=True).count(), 3)

    def test_the_public_portal_endpoint_still_works(self):
        from rest_framework.test import APIClient
        response = APIClient().get(f'/api/v1/portal/{self.token}/')
        self.assertEqual(response.status_code, 200, response.content)


class SignatureTokenTests(CompanyAPITestCase):

    def test_the_signature_link_is_encrypted_yet_resolvable(self):
        quote = SalesOrder.objects.create(
            company=self.company, contact=Contact.objects.create(
                company=self.company, name='Prospect'),
            order_number='DEV26/000001', validity_date='2026-12-31')
        token = quote.ensure_signature_token()

        stored = raw_value('sales_orders', 'signature_token', quote.id)
        self.assertNotIn(token, stored)
        self.assertEqual(lookup(SalesOrder.objects, 'signature_token', token).first(), quote)

    def test_quotes_without_a_token_share_an_empty_index(self):
        """Pas de contrainte d'unicité ici : les devis non envoyés cohabitent."""
        contact = Contact.objects.create(company=self.company, name='Prospect 2')
        for number in ('DEV26/000002', 'DEV26/000003'):
            SalesOrder.objects.create(company=self.company, contact=contact,
                                      order_number=number, validity_date='2026-12-31')
        self.assertEqual(SalesOrder.objects.filter(signature_token_bidx='').count(), 2)


class PushDeviceTokenTests(CompanyAPITestCase):

    def test_register_then_unregister_through_the_api(self):
        token = 'ExponentPushToken[abcdefghijklmnopqrst]'
        response = self.client.post('/api/v1/push-devices/', {'token': token,
                                                              'platform': 'android'},
                                    format='json')
        self.assertEqual(response.status_code, 201, response.content)

        device = PushDevice.objects.get()
        self.assertNotIn('abcdefghijklmnopqrst',
                         raw_value('push_devices', 'token', device.id))
        self.assertEqual(device.token, token)

        # Réenregistrer le même jeton ne doit pas créer un doublon.
        self.client.post('/api/v1/push-devices/', {'token': token, 'platform': 'android'},
                         format='json')
        self.assertEqual(PushDevice.objects.count(), 1)

        self.client.post('/api/v1/push-devices/unregister/', {'token': token}, format='json')
        device.refresh_from_db()
        self.assertFalse(device.is_active)

    def test_the_token_never_appears_in_str(self):
        """__str__ finit dans les journaux et l'admin."""
        device = PushDevice.objects.create(user=self.user, token='ExponentPushToken[xyz]')
        self.assertNotIn('xyz', str(device))


class InvitationTokenTests(CompanyAPITestCase):

    def test_the_invitation_token_is_encrypted_and_unique(self):
        from django.db import IntegrityError
        from django.utils import timezone

        token = secrets.token_urlsafe(32)
        invitation = UserInvitation.objects.create(
            email='nouveau@exemple.tn', company=self.company, role='employee',
            token=token, invited_by=self.user,
            expires_at=timezone.now() + timezone.timedelta(days=7))

        self.assertNotIn(token, raw_value('user_invitations', 'token', invitation.id))
        self.assertEqual(lookup(UserInvitation.objects, 'token', token).first(), invitation)

        with self.assertRaises(IntegrityError):
            UserInvitation.objects.create(
                email='autre@exemple.tn', company=self.company, role='employee',
                token=token, invited_by=self.user,
                expires_at=timezone.now() + timezone.timedelta(days=7))
