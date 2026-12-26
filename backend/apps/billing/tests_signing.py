# backend/apps/billing/tests_signing.py
"""
Signature à distance et accusé d'ouverture des devis.

L'essentiel porte sur la chaîne de preuve : une signature qu'on ne peut pas
rattacher à une version précise du document ne vaut rien, et un journal qu'on
peut contourner non plus.
"""
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.utils import timezone

from apps.billing.models import QuoteEvent, SalesOrder, SalesOrderItem
from apps.billing.signing import refuse_quote, sign_quote, signature_proof
from apps.contacts.models import Contact
from apps.core.tests.crud_base import CompanyAPITestCase

SIGNATURE = 'data:image/png;base64,iVBORw0KGgo='


class SigningBase(CompanyAPITestCase):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.contact = Contact.objects.create(company=cls.company, name='Clinique El Amen')
        # Plan Business : signature et suivi inclus.
        cls.company.plan = 'professional'
        cls.company.save(update_fields=['plan'])

    def make_quote(self, status='sent', amount='1000.000', **kwargs):
        quote = SalesOrder.objects.create(
            company=self.company, contact=self.contact, status=status,
            validity_date=date.today() + timedelta(days=30), **kwargs,
        )
        SalesOrderItem.objects.create(
            sales_order=quote, description='Prestation', quantity=1,
            unit_price=Decimal(amount),
        )
        quote.refresh_from_db()
        return quote


class SignatureTests(SigningBase):

    def _request(self):
        from rest_framework.test import APIRequestFactory
        return APIRequestFactory().post('/x/', HTTP_USER_AGENT='Firefox/mobile',
                                        REMOTE_ADDR='41.229.1.1')

    @patch('apps.billing.signing.compute_document_hash', return_value='a' * 64)
    def test_signature_seals_the_document_with_its_hash(self, _hash):
        quote = self.make_quote()
        sign_quote(quote, 'Ahmed Ben Salah', SIGNATURE, self._request())

        quote.refresh_from_db()
        self.assertEqual(quote.document_hash, 'a' * 64)
        self.assertEqual(quote.signer_name, 'Ahmed Ben Salah')
        self.assertEqual(quote.signer_ip, '41.229.1.1')
        self.assertIn('Firefox', quote.signer_user_agent)
        # La signature confirme puis convertit : le devis finit « converti ».
        self.assertEqual(quote.status, 'converted')

    @patch('apps.billing.signing.compute_document_hash', return_value='b' * 64)
    def test_signature_converts_the_quote_into_an_invoice(self, _hash):
        quote = self.make_quote()
        invoice = sign_quote(quote, 'Ahmed', SIGNATURE, self._request())
        self.assertIsNotNone(invoice)
        quote.refresh_from_db()
        self.assertEqual(quote.converted_invoice_id, invoice.id)

    @patch('apps.billing.signing.compute_document_hash', return_value='c' * 64)
    def test_signature_is_journalled(self, _hash):
        quote = self.make_quote()
        sign_quote(quote, 'Ahmed', SIGNATURE, self._request())
        event = QuoteEvent.objects.get(sales_order=quote, kind='signed')
        self.assertEqual(event.actor_name, 'Ahmed')
        self.assertEqual(event.meta['empreinte'], 'c' * 64)

    def test_a_quote_that_is_not_sent_cannot_be_signed(self):
        quote = self.make_quote(status='draft')
        with self.assertRaises(ValueError):
            sign_quote(quote, 'Ahmed', SIGNATURE, self._request())

    def test_a_signature_needs_a_name_and_a_drawing(self):
        quote = self.make_quote()
        with self.assertRaises(ValueError):
            sign_quote(quote, '', SIGNATURE, self._request())
        with self.assertRaises(ValueError):
            sign_quote(quote, 'Ahmed', 'pas-une-image', self._request())

    @patch('apps.billing.signing.compute_document_hash', return_value='')
    def test_an_unavailable_pdf_does_not_block_the_client(self, _hash):
        """Mieux vaut une signature sans empreinte qu'un client bloqué."""
        quote = self.make_quote()
        sign_quote(quote, 'Ahmed', SIGNATURE, self._request())
        quote.refresh_from_db()
        self.assertEqual(quote.document_hash, '')
        self.assertIsNotNone(quote.signed_at)

    def test_refusal_records_the_reason(self):
        quote = self.make_quote()
        refuse_quote(quote, 'Prix trop élevé', self._request())
        quote.refresh_from_db()
        self.assertEqual(quote.refusal_reason, 'Prix trop élevé')
        self.assertEqual(quote.status, 'cancelled')
        self.assertTrue(QuoteEvent.objects.filter(sales_order=quote, kind='refused').exists())

    def test_a_refusal_without_a_reason_is_rejected(self):
        quote = self.make_quote()
        with self.assertRaises(ValueError):
            refuse_quote(quote, '   ', self._request())


class TrackingTests(SigningBase):

    def _view(self, quote, ip='41.229.1.1'):
        from rest_framework.test import APIRequestFactory
        from apps.billing.signing import register_view
        request = APIRequestFactory().get('/x/', REMOTE_ADDR=ip,
                                          HTTP_USER_AGENT='Chrome')
        return register_view(quote, request, source='signature_link')

    def test_first_view_is_recorded_and_counted(self):
        quote = self.make_quote()
        self._view(quote)
        quote.refresh_from_db()
        self.assertIsNotNone(quote.first_viewed_at)
        self.assertEqual(quote.view_count, 1)

    def test_a_reload_within_two_minutes_is_not_a_new_view(self):
        quote = self.make_quote()
        self._view(quote)
        self._view(quote)
        quote.refresh_from_db()
        self.assertEqual(quote.view_count, 1)

    def test_a_later_view_increments_the_counter_without_moving_the_first(self):
        quote = self.make_quote()
        self._view(quote)
        quote.refresh_from_db()
        first = quote.first_viewed_at

        quote.last_viewed_at = timezone.now() - timedelta(minutes=10)
        quote.save(update_fields=['last_viewed_at'])
        self._view(quote)

        quote.refresh_from_db()
        self.assertEqual(quote.view_count, 2)
        self.assertEqual(quote.first_viewed_at, first)

    def test_tracking_is_off_without_the_subscription(self):
        self.company.feature_overrides = {'billing.tracking': {'enabled': False}}
        self.company.save(update_fields=['feature_overrides'])
        quote = self.make_quote()
        self.assertIsNone(self._view(quote))
        quote.refresh_from_db()
        self.assertEqual(quote.view_count, 0)

    def test_the_seller_is_notified_only_on_the_first_opening(self):
        from apps.notifications.models import Notification
        quote = self.make_quote()
        self._view(quote)
        count = Notification.objects.filter(company=self.company).count()

        quote.last_viewed_at = timezone.now() - timedelta(minutes=10)
        quote.save(update_fields=['last_viewed_at'])
        self._view(quote)
        self.assertEqual(Notification.objects.filter(company=self.company).count(), count)


class SignatureLinkAPITests(SigningBase):
    """Le lien de signature n'expose qu'un devis, pas tout le dossier client."""

    def _link(self, quote):
        response = self.client.post(
            f'/api/v1/billing/sales-orders/{quote.id}/signature-link/', format='json')
        return response

    def test_link_is_created_and_journalled(self):
        quote = self.make_quote()
        response = self._link(quote)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(response.data['token'])
        self.assertTrue(QuoteEvent.objects.filter(sales_order=quote, kind='link_sent').exists())

    def test_rotating_the_link_invalidates_the_previous_one(self):
        quote = self.make_quote()
        first = self._link(quote).data['token']
        response = self.client.post(
            f'/api/v1/billing/sales-orders/{quote.id}/signature-link/',
            {'rotate': True}, format='json')
        self.assertNotEqual(response.data['token'], first)
        self.assertEqual(
            self.client.get(f'/api/v1/signature/{first}/').status_code, 404)

    def test_link_requires_the_esign_subscription(self):
        self.company.feature_overrides = {'billing.esign': {'enabled': False}}
        self.company.save(update_fields=['feature_overrides'])
        self.assertEqual(self._link(self.make_quote()).status_code, 403)

    def test_public_view_exposes_the_quote_and_records_the_opening(self):
        quote = self.make_quote()
        token = self._link(quote).data['token']

        self.client.credentials()      # visiteur anonyme
        self.client.force_authenticate(None)
        response = self.client.get(f'/api/v1/signature/{token}/')

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data['numero'], quote.order_number)
        self.assertTrue(response.data['signable'])
        quote.refresh_from_db()
        self.assertEqual(quote.view_count, 1)

    def test_an_unknown_token_reveals_nothing(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get('/api/v1/signature/' + 'x' * 40 + '/').status_code, 404)

    @patch('apps.billing.signing.compute_document_hash', return_value='d' * 64)
    def test_signing_through_the_public_link(self, _hash):
        quote = self.make_quote()
        token = self._link(quote).data['token']

        self.client.force_authenticate(None)
        response = self.client.post(f'/api/v1/signature/{token}/sign/', {
            'signer_name': 'Ahmed Ben Salah', 'signature_data': SIGNATURE,
        }, format='json')

        self.assertEqual(response.status_code, 200, response.content)
        quote.refresh_from_db()
        self.assertEqual(quote.status, 'converted')
        self.assertEqual(
            QuoteEvent.objects.get(sales_order=quote, kind='signed').source, 'signature_link')

    def test_an_expired_quote_cannot_be_signed(self):
        quote = self.make_quote()
        quote.validity_date = date.today() - timedelta(days=1)
        quote.save(update_fields=['validity_date'])
        token = self._link(quote).data['token']

        self.client.force_authenticate(None)
        response = self.client.post(f'/api/v1/signature/{token}/sign/', {
            'signer_name': 'Ahmed', 'signature_data': SIGNATURE,
        }, format='json')
        self.assertEqual(response.status_code, 400)

    def test_refusing_through_the_public_link(self):
        quote = self.make_quote()
        token = self._link(quote).data['token']

        self.client.force_authenticate(None)
        response = self.client.post(f'/api/v1/signature/{token}/refuse/',
                                    {'motif': 'Budget insuffisant'}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        quote.refresh_from_db()
        self.assertEqual(quote.refusal_reason, 'Budget insuffisant')


class ProofAPITests(SigningBase):

    @patch('apps.billing.signing.compute_document_hash', return_value='e' * 64)
    def _signed_quote(self, _hash):
        from rest_framework.test import APIRequestFactory
        quote = self.make_quote()
        request = APIRequestFactory().post('/x/', REMOTE_ADDR='41.229.1.1')
        sign_quote(quote, 'Ahmed Ben Salah', SIGNATURE, request)
        return quote

    def test_proof_gathers_identity_hash_and_journal(self):
        quote = self._signed_quote()
        proof = signature_proof(quote)
        self.assertEqual(proof['signature']['signataire'], 'Ahmed Ben Salah')
        self.assertEqual(proof['signature']['empreinte_sha256'], 'e' * 64)
        self.assertIn('Signature électronique simple', proof['avertissement'])
        self.assertTrue(any(row['code'] == 'signed' for row in proof['journal']))

    def test_proof_endpoint_returns_the_certificate(self):
        quote = self._signed_quote()
        response = self.client.get(
            f'/api/v1/billing/sales-orders/{quote.id}/signature-proof/')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data['devis']['numero'], quote.order_number)

    def test_proof_is_refused_on_an_unsigned_quote(self):
        quote = self.make_quote()
        response = self.client.get(
            f'/api/v1/billing/sales-orders/{quote.id}/signature-proof/')
        self.assertEqual(response.status_code, 400)

    def test_events_endpoint_lists_the_trail(self):
        quote = self._signed_quote()
        response = self.client.get(f'/api/v1/billing/sales-orders/{quote.id}/events/')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(any(row['code'] == 'signed' for row in response.data['journal']))

    def test_events_require_the_tracking_subscription(self):
        quote = self._signed_quote()
        self.company.feature_overrides = {'billing.tracking': {'enabled': False}}
        self.company.save(update_fields=['feature_overrides'])
        response = self.client.get(f'/api/v1/billing/sales-orders/{quote.id}/events/')
        self.assertEqual(response.status_code, 403)

    def test_a_quote_from_another_company_is_out_of_reach(self):
        other_contact = Contact.objects.create(company=self.other_company, name='Tiers')
        foreign = SalesOrder.objects.create(
            company=self.other_company, contact=other_contact, status='sent',
            validity_date=date.today() + timedelta(days=30),
        )
        response = self.client.get(
            f'/api/v1/billing/sales-orders/{foreign.id}/signature-proof/')
        self.assertEqual(response.status_code, 404)
