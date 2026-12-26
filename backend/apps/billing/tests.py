# backend/apps/billing/tests.py
"""
Tests du cycle de facturation tunisien : numérotation légale, verrouillage,
avoirs et retenue à la source.
"""
from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase

from apps.companies.models import Company
from apps.contacts.models import Contact
from apps.core.money import get_tnd_currency
from apps.core.tests.crud_base import CompanyAPITestCase
from apps.billing.models import Invoice, InvoiceItem, Payment
from apps.accounting.services import posting
from apps.accounting.chart_of_accounts import TUNISIAN_CHART, class_of
from apps.accounting.models import LedgerAccount


def _seed_accounts(company):
    for code, name, statement in TUNISIAN_CHART:
        LedgerAccount.objects.get_or_create(
            company=company, code=code,
            defaults={'name': name, 'statement': statement, 'account_class': class_of(code)},
        )


class BillingComplianceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            name='ACME', legal_name='ACME SARL',
            registration_number='RC-ACME', tax_id='TAX-ACME',
        )
        _seed_accounts(cls.company)
        cls.tnd = get_tnd_currency()
        cls.contact = Contact.objects.create(company=cls.company, name='Client Test')

    def _make_invoice(self, status='open', **kwargs):
        invoice = Invoice.objects.create(
            company=self.company, contact=self.contact, currency=self.tnd,
            invoice_date=date(2026, 6, 1), due_date=date(2026, 7, 1),
            status=status, **kwargs,
        )
        InvoiceItem.objects.create(
            invoice=invoice, description='Prestation', quantity=1,
            unit_price=Decimal('1000.000'), tax_rate=Decimal('0.19'),
        )
        return Invoice.objects.get(pk=invoice.pk)

    # ---- Numérotation légale ----

    def test_draft_has_no_number_until_validated(self):
        invoice = self._make_invoice(status='draft')
        self.assertIsNone(invoice.invoice_number)
        invoice.status = 'open'
        invoice.save()
        self.assertRegex(invoice.invoice_number, r'^\d{2}/\d{6}$')

    def test_sequence_is_continuous(self):
        first = self._make_invoice()
        second = self._make_invoice()
        n1 = int(first.invoice_number.split('/')[1])
        n2 = int(second.invoice_number.split('/')[1])
        self.assertEqual(n2, n1 + 1)

    def test_credit_note_uses_dedicated_sequence(self):
        self._make_invoice()
        credit_note = Invoice.objects.create(
            company=self.company, contact=self.contact, currency=self.tnd,
            document_type='credit_note', invoice_date=date(2026, 6, 2),
            due_date=date(2026, 6, 2), status='open', stamp_duty=Decimal('0'),
        )
        self.assertTrue(credit_note.invoice_number.startswith('AV'))

    # ---- Verrouillage ----

    def test_sent_invoice_lines_are_locked(self):
        from django.utils import timezone
        invoice = self._make_invoice()
        invoice.sent_at = timezone.now()
        invoice.save()
        invoice = Invoice.objects.get(pk=invoice.pk)
        self.assertTrue(invoice.is_locked)
        line = invoice.line_items.first()
        line.unit_price = Decimal('1.000')
        with self.assertRaises(ValidationError):
            line.save()
        with self.assertRaises(ValidationError):
            line.delete()

    def test_locked_invoice_core_fields_frozen(self):
        from django.utils import timezone
        invoice = self._make_invoice()
        invoice.sent_at = timezone.now()
        invoice.save()
        invoice = Invoice.objects.get(pk=invoice.pk)
        invoice.invoice_date = date(2025, 1, 1)
        with self.assertRaises(ValidationError):
            invoice.save()

    def test_open_unsent_invoice_stays_editable(self):
        """Le flux passages ajoute des lignes aux factures ouvertes non envoyées."""
        invoice = self._make_invoice()
        self.assertFalse(invoice.is_locked)
        InvoiceItem.objects.create(
            invoice=invoice, description='Passage supplémentaire', quantity=1,
            unit_price=Decimal('50.000'), tax_rate=Decimal('0.19'),
        )
        self.assertEqual(invoice.line_items.count(), 2)

    # ---- Retenue à la source ----

    def test_withholding_computed_from_rate(self):
        invoice = self._make_invoice()
        payment = Payment.objects.create(
            company=self.company, invoice=invoice, contact=self.contact,
            currency=self.tnd, amount=Decimal('1191.000'),
            withholding_rate=Decimal('1'),
            payment_method='bank_transfer', status='completed',
            payment_date=date(2026, 6, 10),
        )
        self.assertEqual(payment.withholding_amount, Decimal('11.910'))
        self.assertEqual(payment.net_received, Decimal('1179.090'))

    def test_withholding_posting_is_split(self):
        invoice = self._make_invoice()
        payment = Payment.objects.create(
            company=self.company, invoice=invoice, contact=self.contact,
            currency=self.tnd, amount=Decimal('1000.000'),
            withholding_rate=Decimal('1'), withholding_amount=Decimal('10.000'),
            payment_method='bank_transfer', status='completed',
            payment_date=date(2026, 6, 10),
        )
        entry = posting.post_payment(payment)
        self.assertTrue(entry.is_balanced)
        codes = {l.account.code: (l.debit, l.credit) for l in entry.lines.all()}
        self.assertEqual(codes['532'][0], Decimal('990.000'))   # trésorerie nette
        self.assertEqual(codes['4364'][0], Decimal('10.000'))   # avance d'impôt
        self.assertEqual(codes['411'][1], Decimal('1000.000'))  # client soldé du total

    # ---- Avoirs ----

    def test_credit_note_posting_is_reversed(self):
        credit_note = Invoice.objects.create(
            company=self.company, contact=self.contact, currency=self.tnd,
            document_type='credit_note', invoice_date=date(2026, 6, 2),
            due_date=date(2026, 6, 2), status='open', stamp_duty=Decimal('0'),
        )
        InvoiceItem.objects.create(
            invoice=credit_note, description='Prestation annulée', quantity=1,
            unit_price=Decimal('100.000'), tax_rate=Decimal('0.19'),
        )
        credit_note = Invoice.objects.get(pk=credit_note.pk)
        entry = posting.post_invoice(credit_note)
        self.assertTrue(entry.is_balanced)
        codes = {l.account.code: (l.debit, l.credit) for l in entry.lines.all()}
        self.assertEqual(codes['411'][1], Decimal('119.000'))  # client crédité (TTC)
        self.assertEqual(codes['706'][0], Decimal('100.000'))  # ventes débitées (HT)

    # ---- Timbre fiscal ----

    def test_stamp_duty_survives_create_then_add_lines(self):
        invoice = self._make_invoice()
        self.assertEqual(invoice.stamp_duty, Decimal('1.000'))
        self.assertEqual(invoice.total_amount, Decimal('1191.000'))


class CreditNoteApiTests(CompanyAPITestCase):
    """
    Avoirs : une facture validée ne se supprime ni ne s'annule — elle se
    corrige par un avoir, total ou partiel.
    """

    BASE = '/api/v1/billing/invoices/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.tnd = get_tnd_currency()
        cls.contact = Contact.objects.create(company=cls.company, name='Client Avoir')

    def _make_invoice(self, status='open', quantity=Decimal('10.000'),
                      unit_price=Decimal('100.000')):
        # Échéance dans le futur : le statut reste 'open' quelle que soit la
        # date d'exécution des tests (sinon il bascule en 'overdue').
        from django.utils import timezone
        today = timezone.now().date()
        invoice = Invoice.objects.create(
            company=self.company, contact=self.contact, currency=self.tnd,
            invoice_date=today, due_date=today + timedelta(days=30), status=status,
        )
        InvoiceItem.objects.create(
            invoice=invoice, description='Prestation', quantity=quantity,
            unit_price=unit_price, tax_rate=Decimal('0.19'),
        )
        return Invoice.objects.get(pk=invoice.pk)

    # ---- Interdits ----

    def test_validated_invoice_cannot_be_deleted(self):
        invoice = self._make_invoice()
        response = self.client.delete(f'{self.BASE}{invoice.id}/')
        self.assertEqual(response.status_code, 400)
        self.assertIn('avoir', response.data['error'].lower())
        self.assertTrue(Invoice.objects.filter(pk=invoice.id).exists())

    def test_draft_can_still_be_deleted(self):
        draft = self._make_invoice(status='draft')
        self.assertIsNone(draft.invoice_number)
        response = self.client.delete(f'{self.BASE}{draft.id}/')
        self.assertEqual(response.status_code, 204)

    def test_validated_invoice_cannot_be_cancelled_directly(self):
        invoice = self._make_invoice()
        response = self.client.post(f'{self.BASE}{invoice.id}/cancel/')
        self.assertEqual(response.status_code, 400)
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, 'open')

    def test_cancelling_a_draft_does_not_consume_a_legal_number(self):
        draft = self._make_invoice(status='draft')
        response = self.client.post(f'{self.BASE}{draft.id}/cancel/')
        self.assertEqual(response.status_code, 200)
        draft.refresh_from_db()
        self.assertEqual(draft.status, 'cancelled')
        self.assertIsNone(draft.invoice_number)

    # ---- Avoir total ----

    def test_full_credit_note_settles_the_invoice(self):
        invoice = self._make_invoice()          # 1000 HT + 190 TVA + 1 timbre = 1191
        self.assertEqual(invoice.total_amount, Decimal('1191.000'))

        response = self.client.post(f'{self.BASE}{invoice.id}/create_credit_note/',
                                    {'reason': 'Prestation non réalisée'}, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertTrue(response.data['invoice_number'].startswith('AV'))
        # Pas de timbre sur un avoir : 1000 + 190.
        self.assertEqual(Decimal(response.data['total_amount']), Decimal('1190.000'))
        self.assertIn('Prestation non réalisée', response.data['notes'])

        invoice.refresh_from_db()
        self.assertEqual(invoice.credited_amount, Decimal('1190.000'))
        self.assertEqual(invoice.remaining_amount, Decimal('0.000'))
        self.assertEqual(invoice.status, 'cancelled')

    def test_credit_note_is_linked_both_ways(self):
        invoice = self._make_invoice()
        created = self.client.post(f'{self.BASE}{invoice.id}/create_credit_note/', {}, format='json')
        self.assertEqual(created.data['reversed_invoice'], invoice.id)
        self.assertEqual(created.data['reversed_invoice_number'], invoice.invoice_number)

        detail = self.client.get(f'{self.BASE}{invoice.id}/')
        self.assertEqual(len(detail.data['credit_notes']), 1)
        self.assertEqual(detail.data['credit_notes'][0]['id'], created.data['id'])

    # ---- Avoir partiel ----

    def test_partial_credit_note_reduces_the_balance(self):
        invoice = self._make_invoice()          # 10 × 100 HT
        line = invoice.line_items.first()

        response = self.client.post(
            f'{self.BASE}{invoice.id}/create_credit_note/',
            {'reason': 'Retour de 2 unités', 'items': [{'item': line.id, 'quantity': '2.000'}]},
            format='json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(Decimal(response.data['total_amount']), Decimal('238.000'))  # 200 + 19%

        invoice.refresh_from_db()
        self.assertEqual(invoice.credited_amount, Decimal('238.000'))
        self.assertEqual(invoice.remaining_amount, Decimal('953.000'))  # 1191 - 238
        self.assertEqual(invoice.status, 'open')  # toujours due pour le reste

    def test_successive_partial_credit_notes_cannot_exceed_the_invoice(self):
        invoice = self._make_invoice()
        line = invoice.line_items.first()

        first = self.client.post(
            f'{self.BASE}{invoice.id}/create_credit_note/',
            {'items': [{'item': line.id, 'quantity': '6.000'}]}, format='json')
        self.assertEqual(first.status_code, 201, first.content)

        # 6 + 6 > 10 unités : refusé, et aucun avoir supplémentaire n'est créé.
        second = self.client.post(
            f'{self.BASE}{invoice.id}/create_credit_note/',
            {'items': [{'item': line.id, 'quantity': '6.000'}]}, format='json')
        self.assertEqual(second.status_code, 400, second.content)
        invoice.refresh_from_db()
        self.assertEqual(invoice.credit_notes.count(), 1)
        self.assertEqual(invoice.credited_amount, Decimal('714.000'))

    def test_quantity_cannot_exceed_the_original_line(self):
        invoice = self._make_invoice()
        line = invoice.line_items.first()
        response = self.client.post(
            f'{self.BASE}{invoice.id}/create_credit_note/',
            {'items': [{'item': line.id, 'quantity': '11.000'}]}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(invoice.credit_notes.count(), 0)

    def test_line_from_another_invoice_is_rejected(self):
        invoice = self._make_invoice()
        other = self._make_invoice()
        response = self.client.post(
            f'{self.BASE}{invoice.id}/create_credit_note/',
            {'items': [{'item': other.line_items.first().id, 'quantity': '1.000'}]}, format='json')
        self.assertEqual(response.status_code, 400)

    # ---- Garde-fous ----

    def test_no_credit_note_on_a_draft(self):
        draft = self._make_invoice(status='draft')
        response = self.client.post(f'{self.BASE}{draft.id}/create_credit_note/', {}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_no_credit_note_on_a_credit_note(self):
        invoice = self._make_invoice()
        credit_note = self.client.post(f'{self.BASE}{invoice.id}/create_credit_note/', {}, format='json')
        response = self.client.post(
            f'{self.BASE}{credit_note.data["id"]}/create_credit_note/', {}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_fully_credited_invoice_leaves_the_receivables(self):
        from apps.accounting.services import reports

        invoice = self._make_invoice()
        self.client.post(f'{self.BASE}{invoice.id}/create_credit_note/', {}, format='json')
        unpaid = reports.unpaid_invoices(self.company)
        numbers = [row['invoice_number'] for group in unpaid['rows'] for row in group['invoices']]
        self.assertNotIn(invoice.invoice_number, numbers)


class OnlinePaymentTests(TestCase):
    """Paiement en ligne au portail (Konnect/Paymee) : init, webhooks, idempotence."""

    @classmethod
    def setUpTestData(cls):
        import secrets
        cls.company = Company.objects.create(
            name='ACME', legal_name='ACME SARL', registration_number='RC-PAY',
            tax_id='TAX-PAY',
            payment_settings={'gateway': 'konnect', 'api_key': 'k-test', 'wallet_id': 'w-1'},
        )
        _seed_accounts(cls.company)
        cls.tnd = get_tnd_currency()
        cls.contact = Contact.objects.create(company=cls.company, name='Client Pay',
                                             portal_token=secrets.token_urlsafe(36))

    def _invoice(self):
        invoice = Invoice.objects.create(
            company=self.company, contact=self.contact, currency=self.tnd,
            invoice_date=date(2026, 7, 1), due_date=date(2026, 8, 1), status='open',
        )
        InvoiceItem.objects.create(invoice=invoice, description='Prestation', quantity=1,
                                   unit_price=Decimal('100.000'), tax_rate=Decimal('0.19'))
        return Invoice.objects.get(pk=invoice.pk)

    def test_portal_summary_exposes_online_payment_flag(self):
        from rest_framework.test import APIClient
        r = APIClient().get(f'/api/v1/portal/{self.contact.portal_token}/')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.data['online_payment'])
        # Passerelle non configurée -> bouton absent.
        self.company.payment_settings = {}
        self.company.save(update_fields=['payment_settings'])
        r2 = APIClient().get(f'/api/v1/portal/{self.contact.portal_token}/')
        self.assertFalse(r2.data['online_payment'])
        self.company.payment_settings = {'gateway': 'konnect', 'api_key': 'k-test',
                                         'wallet_id': 'w-1'}
        self.company.save(update_fields=['payment_settings'])

    def test_konnect_pay_flow_and_webhook(self):
        from unittest.mock import patch, MagicMock
        from rest_framework.test import APIClient
        from apps.billing.models import OnlinePaymentAttempt, Payment

        invoice = self._invoice()
        init_resp = MagicMock()
        init_resp.json.return_value = {'payUrl': 'https://pay.konnect/x', 'paymentRef': 'ref-123'}
        init_resp.raise_for_status.return_value = None
        with patch('apps.billing.online_payments.requests.post', return_value=init_resp):
            r = APIClient().post(
                f'/api/v1/portal/{self.contact.portal_token}/invoices/{invoice.id}/pay/',
                {'return_url': 'https://mizan.tn/merci'}, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.data['pay_url'], 'https://pay.konnect/x')
        attempt = OnlinePaymentAttempt.objects.get(reference='ref-123')
        self.assertEqual(attempt.status, 'pending')

        # Webhook : le statut est revérifié auprès de l'API avant enregistrement.
        verify_resp = MagicMock()
        verify_resp.json.return_value = {'payment': {'status': 'completed'}}
        verify_resp.raise_for_status.return_value = None
        with patch('apps.billing.online_payments.requests.get', return_value=verify_resp):
            w = APIClient().get('/api/v1/billing/online-payments/konnect/webhook/',
                                {'payment_ref': 'ref-123'})
            self.assertEqual(w.status_code, 200, w.content)
            # Rejouer le webhook ne crée pas un second règlement (idempotent).
            APIClient().get('/api/v1/billing/online-payments/konnect/webhook/',
                            {'payment_ref': 'ref-123'})

        attempt.refresh_from_db()
        self.assertEqual(attempt.status, 'completed')
        payments = Payment.objects.filter(invoice=invoice, payment_method='credit_card')
        self.assertEqual(payments.count(), 1)
        self.assertEqual(payments.first().reference, 'konnect:ref-123')
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, 'paid')

    def test_paymee_webhook_requires_valid_checksum(self):
        import hashlib
        from rest_framework.test import APIClient
        from apps.billing.models import OnlinePaymentAttempt

        self.company.payment_settings = {'gateway': 'paymee', 'api_key': 'p-test'}
        self.company.save(update_fields=['payment_settings'])
        invoice = self._invoice()
        attempt = OnlinePaymentAttempt.objects.create(
            company=self.company, invoice=invoice, gateway='paymee',
            reference='tok-9', amount=invoice.remaining_amount)

        # Mauvais checksum -> refusé, rien n'est enregistré.
        r = APIClient().post('/api/v1/billing/online-payments/paymee/webhook/',
                             {'token': 'tok-9', 'payment_status': True,
                              'check_sum': 'wrong'}, format='json')
        self.assertEqual(r.status_code, 403)
        attempt.refresh_from_db()
        self.assertEqual(attempt.status, 'pending')

        # Bon checksum -> règlement enregistré.
        good = hashlib.md5(b'tok-91p-test').hexdigest()
        r2 = APIClient().post('/api/v1/billing/online-payments/paymee/webhook/',
                              {'token': 'tok-9', 'payment_status': True,
                               'check_sum': good}, format='json')
        self.assertEqual(r2.status_code, 200, r2.content)
        attempt.refresh_from_db()
        self.assertEqual(attempt.status, 'completed')
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, 'paid')

    def test_pay_rejected_when_gateway_disabled_or_settled(self):
        from rest_framework.test import APIClient
        invoice = self._invoice()
        self.company.payment_settings = {}
        self.company.save(update_fields=['payment_settings'])
        r = APIClient().post(
            f'/api/v1/portal/{self.contact.portal_token}/invoices/{invoice.id}/pay/',
            {}, format='json')
        self.assertEqual(r.status_code, 400)
        self.company.payment_settings = {'gateway': 'konnect', 'api_key': 'k', 'wallet_id': 'w'}
        self.company.save(update_fields=['payment_settings'])


class SmsReminderTests(CompanyAPITestCase):
    """Relance SMS via passerelle HTTP générique configurée par société."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.company.sms_settings = {'enabled': True, 'method': 'GET',
                                    'url': 'https://sms.example.tn/send?key=K&to={phone}&msg={message}'}
        cls.company.save(update_fields=['sms_settings'])
        cls.tnd = get_tnd_currency()
        cls.contact = Contact.objects.create(company=cls.company, name='Client SMS',
                                             phone='20 123 456')

    def test_sms_reminder_sends_and_logs(self):
        from unittest.mock import patch, MagicMock
        from apps.crm.models import Activity

        invoice = Invoice.objects.create(
            company=self.company, contact=self.contact, currency=self.tnd,
            invoice_date=date(2026, 7, 1), due_date=date(2026, 8, 1), status='open',
        )
        ok = MagicMock(); ok.raise_for_status.return_value = None; ok.text = 'OK'
        with patch('apps.core.sms.requests.get', return_value=ok) as mock_get:
            r = self.client.post(f'/api/v1/billing/invoices/{invoice.id}/sms/', {}, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        called_url = mock_get.call_args[0][0]
        self.assertIn('to=21620123456', called_url)          # numéro normalisé 216…
        self.assertIn('msg=', called_url)
        self.assertTrue(Activity.objects.filter(company=self.company, contact=self.contact,
                                                summary__startswith='Relance SMS').exists())

    def test_sms_rejected_when_not_configured(self):
        self.company.sms_settings = {}
        self.company.save(update_fields=['sms_settings'])
        invoice = Invoice.objects.create(
            company=self.company, contact=self.contact, currency=self.tnd,
            invoice_date=date(2026, 7, 1), due_date=date(2026, 8, 1), status='open',
        )
        r = self.client.post(f'/api/v1/billing/invoices/{invoice.id}/sms/', {}, format='json')
        self.assertEqual(r.status_code, 400)
        self.company.sms_settings = {'enabled': True, 'method': 'GET',
                                     'url': 'https://sms.example.tn/send?to={phone}&msg={message}'}
        self.company.save(update_fields=['sms_settings'])


class PaymentQrTests(TestCase):
    """QR de la facture PDF : URL du portail si possible, sinon texte de virement."""

    @classmethod
    def setUpTestData(cls):
        import secrets
        cls.company = Company.objects.create(
            name='ACME', legal_name='ACME SARL', registration_number='RC-QR', tax_id='TAX-QR',
            bank_rib='04 038 124 0000000000 00', bank_name='BIAT',
        )
        _seed_accounts(cls.company)
        cls.tnd = get_tnd_currency()
        cls.contact = Contact.objects.create(company=cls.company, name='Client QR',
                                             portal_token=secrets.token_urlsafe(36))

    def _decode_qr_payload(self, invoice):
        # Fonction pure : pas besoin de la lib d'image pour tester le contenu.
        from apps.billing.services import payment_qr_payload
        return payment_qr_payload(invoice)

    def _invoice(self, contact=None):
        return Invoice.objects.create(
            company=self.company, contact=contact or self.contact, currency=self.tnd,
            invoice_date=date(2026, 7, 1), due_date=date(2026, 8, 1), status='open',
        )

    def test_qr_targets_portal_url_when_configured(self):
        from django.test import override_settings
        invoice = self._invoice()
        with override_settings(PUBLIC_FRONTEND_URL='https://acme.example.tn'):
            payload = self._decode_qr_payload(invoice)
        self.assertEqual(payload, f'https://acme.example.tn/portal/{self.contact.portal_token}')

    def test_qr_falls_back_to_text_without_frontend_url_or_token(self):
        from django.test import override_settings
        # Sans PUBLIC_FRONTEND_URL : texte, référence en première ligne
        # (limite la détection « numéro de téléphone » des scanners mobiles).
        invoice = self._invoice()
        with override_settings(PUBLIC_FRONTEND_URL=''):
            payload = self._decode_qr_payload(invoice)
        self.assertTrue(payload.startswith('Virement — Facture'))
        self.assertIn('RIB: 04 038 124', payload)
        # Contact sans lien portail : texte aussi, même avec l'URL configurée.
        no_portal = Contact.objects.create(company=self.company, name='Sans Portail')
        with override_settings(PUBLIC_FRONTEND_URL='https://acme.example.tn'):
            payload2 = self._decode_qr_payload(self._invoice(no_portal))
        self.assertTrue(payload2.startswith('Virement — Facture'))


class DeliveryNoteTests(CompanyAPITestCase):
    """Bons de livraison : numérotation, création depuis facture, PDF, isolation."""

    BASE = '/api/v1/billing/delivery-notes/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.tnd = get_tnd_currency()
        cls.contact = Contact.objects.create(company=cls.company, name='Client BL',
                                             is_customer=True)

    def test_crud_with_nested_items_and_numbering(self):
        r = self.client.post(self.BASE, {
            'contact': self.contact.id, 'delivery_date': '2026-07-17',
            'items': [{'description': 'Détergent sol 5L', 'quantity': '10', 'unit': 'bidon'},
                      {'description': 'Chiffons microfibre', 'quantity': '50', 'unit': 'pièce'}],
        }, format='json')
        self.assertEqual(r.status_code, 201, r.content)
        self.assertRegex(r.data['number'], r'^BL\d{2}/\d{6}$')
        self.assertEqual(len(r.data['items']), 2)
        # Séquence : le suivant s'incrémente.
        r2 = self.client.post(self.BASE, {'contact': self.contact.id,
                                          'delivery_date': '2026-07-17', 'items': []},
                              format='json')
        n1 = int(r.data['number'].split('/')[1])
        n2 = int(r2.data['number'].split('/')[1])
        self.assertEqual(n2, n1 + 1)
        # Mise à jour des lignes (remplacement complet).
        r3 = self.client.patch(f"{self.BASE}{r.data['id']}/", {
            'items': [{'description': 'Détergent sol 5L', 'quantity': '12', 'unit': 'bidon'}],
        }, format='json')
        self.assertEqual(len(r3.data['items']), 1)

    def test_from_invoice_copies_lines(self):
        invoice = Invoice.objects.create(
            company=self.company, contact=self.contact, currency=self.tnd,
            invoice_date=date(2026, 7, 1), due_date=date(2026, 8, 1), status='open')
        InvoiceItem.objects.create(invoice=invoice, description='Nettoyage boutique',
                                   quantity=4, unit_price=Decimal('250.000'),
                                   tax_rate=Decimal('0.19'))
        r = self.client.post(f'{self.BASE}from_invoice/', {'invoice': invoice.id}, format='json')
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.data['contact'], self.contact.id)
        self.assertEqual(r.data['invoice'], invoice.id)
        self.assertEqual(r.data['items'][0]['description'], 'Nettoyage boutique')
        self.assertEqual(float(r.data['items'][0]['quantity']), 4.0)

    def test_pdf_template_renders(self):
        # Le template doit rendre sans erreur (WeasyPrint n'est présent qu'en
        # Docker : on valide ici le HTML, et le PDF complet si la lib est là).
        from django.template.loader import render_to_string
        from apps.billing.models import DeliveryNote, DeliveryNoteItem
        note = DeliveryNote.objects.create(company=self.company, contact=self.contact,
                                           delivery_date=date(2026, 7, 17))
        DeliveryNoteItem.objects.create(delivery_note=note, description='Détergent',
                                        quantity=Decimal('10'), unit='bidon')
        html = render_to_string('billing/delivery_note_pdf.html',
                                {'note': note, 'company': self.company, 'company_logo': ''})
        self.assertIn('BON DE LIVRAISON', html)
        self.assertIn(note.number, html)
        self.assertIn('Détergent', html)

        try:
            import weasyprint  # noqa: F401
        except ImportError:
            return  # PDF binaire testé en environnement Docker uniquement
        pdf = self.client.get(f'{self.BASE}{note.id}/pdf/')
        self.assertEqual(pdf.status_code, 200)
        self.assertEqual(pdf['Content-Type'], 'application/pdf')

    def test_tenant_isolation(self):
        from apps.billing.models import DeliveryNote
        other_contact = Contact.objects.create(company=self.other_company, name='Autre')
        other = DeliveryNote.objects.create(company=self.other_company, contact=other_contact,
                                            delivery_date=date(2026, 7, 1))
        self.assertEqual(self.client.get(f'{self.BASE}{other.id}/').status_code, 404)


class InvoicePdfLayoutTests(TestCase):
    """Maquette papier ACME : cartouches, colonnes des lignes et récapitulatifs."""

    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            name='ACME', legal_name='ACME Services',
            registration_number='BO 347872005', tax_id='935714/B/A/M/000',
            bank_name='Tunisian Saudi Bank', bank_agency='ARIANA',
            bank_rib='21 012 0124047000759 05',
        )
        _seed_accounts(cls.company)
        cls.tnd = get_tnd_currency()
        cls.contact = Contact.objects.create(
            company=cls.company, name='FOX & HARE', customer_code='41100278',
            phone='71889849', is_customer=True,
        )

    def _invoice(self):
        invoice = Invoice.objects.create(
            company=self.company, contact=self.contact, currency=self.tnd,
            invoice_date=date(2019, 8, 28), due_date=date(2019, 9, 28),
            status='open', stamp_duty=Decimal('0.600'),
        )
        for label, price in (("TRAVAUX D'ASSAINISSEMENT (3D) MOIS D'AOUT DEPOT", '30.000'),
                             ("TRAVAUX D'ASSAINISSEMENT (3D) MOIS D'AOUT", '60.000')):
            InvoiceItem.objects.create(invoice=invoice, description=label, quantity=1,
                                       unit_price=Decimal(price), tax_rate=Decimal('0.19'))
        return Invoice.objects.get(pk=invoice.pk)

    def test_tax_rows_group_by_rate_without_stamp_duty(self):
        from apps.billing.services import InvoiceService

        rows = InvoiceService._build_tax_rows(self._invoice())
        self.assertEqual(len(rows), 1)                      # le timbre a sa propre colonne
        self.assertEqual(rows[0]['code'], 'TVA')
        self.assertEqual(rows[0]['rate'], '19%')
        self.assertEqual(rows[0]['base'], Decimal('90.000'))
        self.assertEqual(rows[0]['amount'], Decimal('17.100'))

    def test_custom_settings_reach_the_template(self):
        """Chaque famille de réglages doit se retrouver dans le HTML produit."""
        from django.template.loader import render_to_string
        from apps.billing.services import InvoiceService

        override = {
            'table_style': 'grid', 'table_border_style': 'dashed', 'table_border_width': 2,
            'table_border_color': '#0f4c81', 'zebra_rows': True, 'zebra_color': '#eef2ff',
            'client_box_position': 'left', 'show_qr': False, 'show_tax_table': False,
            'show_discount_column': False, 'show_due_date': True, 'signature_height': 3,
            'labels': {'net_to_pay': 'NET À RÉGLER', 'col_description': 'Prestation'},
            'elements': {'net_amount': {'font_size': 12, 'color': '#0f4c81', 'uppercase': True}},
        }
        html = render_to_string(
            'billing/invoice_pdf.html',
            InvoiceService.build_pdf_context(self._invoice(), pdf_override=override))
        self.assertIn('2px dashed #0f4c81', html)      # filets du tableau
        self.assertIn('#eef2ff', html)                 # lignes alternées
        self.assertIn('NET À RÉGLER', html)            # libellé surchargé
        self.assertIn('Prestation', html)
        self.assertIn('Échéance', html)                # colonne activée
        self.assertIn('height: 3cm', html)             # case d'émargement
        self.assertIn('font-size: 12pt; color: #0f4c81', html)
        self.assertNotIn('Remise', html)               # colonne masquée
        self.assertNotIn('Payer par virement', html)   # QR masqué

    def test_free_texts_are_printed_when_configured(self):
        """Mentions de la société et notes de la facture, sous les lignes."""
        from django.template.loader import render_to_string
        from apps.billing.services import InvoiceService

        invoice = self._invoice()
        invoice.notes = 'Intervention en présence du responsable du site.'
        mentions = 'Conditions de règlement : 30 jours.\nRéserve de propriété.'

        html = render_to_string('billing/invoice_pdf.html', InvoiceService.build_pdf_context(
            invoice, pdf_override={'show_notes': True, 'notes_text': mentions}))
        self.assertIn('Intervention en présence du responsable du site.', html)
        self.assertIn('Conditions de règlement : 30 jours.', html)
        self.assertIn('Réserve de propriété.', html)

        # Sans réglage, la facture reste telle quelle.
        plain = render_to_string('billing/invoice_pdf.html',
                                 InvoiceService.build_pdf_context(invoice))
        self.assertNotIn('Intervention en présence', plain)
        self.assertNotIn('Réserve de propriété', plain)

    def test_template_renders_paper_layout(self):
        from django.template.loader import render_to_string
        from apps.billing.services import InvoiceService

        invoice = self._invoice()
        html = render_to_string('billing/invoice_pdf.html',
                                InvoiceService.build_pdf_context(invoice))
        for label in ('N°Facture', 'Raison Sociale', 'Adresse', 'Mat.Fisc', 'Exonération',
                      'BC N°', 'Item', 'Désignation', 'P.U HT', 'Remise', 'MT NET',
                      'Code', 'Base', 'Taux', 'Total HT', 'Timbre', 'Total TTC',
                      'NET A PAYER', 'Emargement Client'):
            self.assertIn(label, html)
        self.assertIn(invoice.invoice_number, html)
        self.assertIn('107,700', html)                      # net à payer = 90 + 17,100 + 0,600
        self.assertIn('Cent Sept Dinar et Sept Cents Millimes', html)


class PdfConfigTests(TestCase):
    """Le configurateur PDF ne doit jamais produire de CSS cassé."""

    def test_defaults_are_complete_and_css_safe(self):
        from apps.billing.pdf_config import PDF_DEFAULTS, LABEL_DEFAULTS, sanitize_pdf_settings

        s = sanitize_pdf_settings({})
        for key in PDF_DEFAULTS:
            self.assertIn(key, s)
        self.assertEqual(set(s['labels']), set(LABEL_DEFAULTS))
        # Les nombres posés dans le CSS sont des chaînes à point décimal :
        # Django localise sinon 2.0 en « 2,0 », ce qui casse la feuille de style.
        for key in ('base_font_size', 'margin_top', 'items_min_height',
                    'signature_height', 'table_border_width'):
            self.assertIsInstance(s[key], str)
            self.assertNotIn(',', s[key])

    def test_invalid_values_fall_back_to_defaults(self):
        from apps.billing.pdf_config import PDF_DEFAULTS, sanitize_pdf_settings

        s = sanitize_pdf_settings({
            'font_family': 'Comic Sans MS',        # non installée
            'accent_color': 'red; } body { x:1',   # tentative d'injection CSS
            'table_style': 'fancy',
            'table_border_style': 'groove',
            'client_box_position': 'middle',
            'base_font_size': 99,                  # hors bornes -> borné
            'labels': 'pas un dict',
            'elements': ['pas', 'un', 'dict'],
        })
        self.assertEqual(s['font_family'], PDF_DEFAULTS['font_family'])
        self.assertEqual(s['accent_color'], PDF_DEFAULTS['accent_color'])
        self.assertEqual(s['table_style'], 'blocks')
        self.assertEqual(s['table_border_style'], 'solid')
        self.assertEqual(s['client_box_position'], 'right')
        self.assertEqual(s['base_font_size'], '14')
        self.assertEqual(s['labels']['net_to_pay'], 'NET A PAYER')

    def test_labels_and_zone_styles_are_applied(self):
        from apps.billing.pdf_config import sanitize_pdf_settings

        s = sanitize_pdf_settings({
            'labels': {'net_to_pay': 'NET À RÉGLER', 'date': '   ', 'total': 'T' * 90},
            'elements': {'brand': {'uppercase': True, 'font_size': 20, 'color': '#0f4c81'},
                         'inconnue': {'font_size': 40}},
        })
        self.assertEqual(s['labels']['net_to_pay'], 'NET À RÉGLER')
        self.assertEqual(s['labels']['date'], 'Date')           # vide -> défaut
        self.assertEqual(len(s['labels']['total']), 60)         # tronqué
        self.assertNotIn('inconnue', s['elements'])
        brand = s['elements']['brand']['style']
        self.assertIn('text-transform: uppercase', brand)
        self.assertIn('font-size: 20pt', brand)
        self.assertIn('#0f4c81', brand)

    def test_free_text_is_bounded(self):
        from apps.billing.pdf_config import sanitize_pdf_settings

        s = sanitize_pdf_settings({'notes_text': 'x' * 1500, 'show_notes': 'oui'})
        self.assertEqual(len(s['notes_text']), 1000)
        self.assertIs(s['show_notes'], True)
        self.assertEqual(sanitize_pdf_settings({})['notes_text'], '')

    def test_computed_css_shortcuts(self):
        from apps.billing.pdf_config import sanitize_pdf_settings

        s = sanitize_pdf_settings({'table_style': 'grid', 'table_border_style': 'dashed',
                                   'table_border_width': 2, 'table_border_color': '#0f4c81'})
        self.assertEqual(s['table_border_css'], '2px dashed #0f4c81')
        self.assertEqual(sanitize_pdf_settings({'table_style': 'none'})['table_border_css'], 'none')
        # Sans case d'émargement, le bloc de contacts prend toute la largeur.
        self.assertEqual(sanitize_pdf_settings({'show_signature': False})['footer_contact_width'], '100')
        self.assertEqual(sanitize_pdf_settings({'signature_width': 30})['footer_contact_width'], '66')
