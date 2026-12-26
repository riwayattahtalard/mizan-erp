# backend/apps/billing/tests_api.py
"""
Tests CRUD de l'API facturation.

Le cycle de vie métier (numérotation légale, verrouillage, avoirs, retenue à
la source) est couvert par ``tests.py`` ; ici on vérifie la surface REST :
création/lecture/mise à jour/suppression des brouillons, protection des
factures validées et isolation tenant.
"""
from datetime import date
from decimal import Decimal

from apps.core.tests.crud_base import CompanyAPITestCase
from apps.core.money import get_tnd_currency
from apps.contacts.models import Contact
from apps.billing.models import Invoice


class InvoiceAPICRUDTests(CompanyAPITestCase):
    BASE = '/api/v1/billing/invoices/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.tnd = get_tnd_currency()
        cls.contact = Contact.objects.create(company=cls.company, name='Client Facturé')

    def _draft_payload(self, **extra):
        # L'API de création attend ``issue_date`` (mappé sur invoice_date) et
        # des lignes imbriquées ; le statut reste 'draft' (lecture seule).
        payload = {
            'contact': self.contact.id,
            'currency': self.tnd.id,
            'issue_date': '2026-06-01',
            'due_date': '2026-07-01',
        }
        payload.update(extra)
        return payload

    def test_draft_invoice_crud_lifecycle(self):
        self.assert_crud_lifecycle(
            self.BASE,
            create_payload=self._draft_payload(notes='Brouillon initial'),
            update_payload={'notes': 'Brouillon modifié', 'due_date': '2026-08-01'},
        )

    def test_invoice_created_with_nested_line_items(self):
        response = self.client.post(self.BASE, self._draft_payload(line_items=[
            {'description': 'Prestation de nettoyage', 'quantity': '1.000',
             'unit_price': '1000.000', 'tax_rate': '0.19'},
        ]), format='json')
        self.assertEqual(response.status_code, 201, response.content)
        invoice = Invoice.objects.get(pk=response.data['id'])
        self.assertEqual(invoice.status, 'draft')
        self.assertEqual(invoice.line_items.count(), 1)
        self.assertEqual(invoice.subtotal_ht, Decimal('1000.000'))

    def test_validated_invoice_cannot_be_deleted(self):
        invoice = Invoice.objects.create(
            company=self.company, contact=self.contact, currency=self.tnd,
            invoice_date=date(2026, 6, 1), due_date=date(2026, 7, 1), status='open',
        )
        invoice.refresh_from_db()
        self.assertIsNotNone(invoice.invoice_number)

        response = self.client.delete(f'{self.BASE}{invoice.id}/')
        self.assertEqual(response.status_code, 400)
        self.assertTrue(Invoice.objects.filter(pk=invoice.pk).exists())

    def test_invoice_tenant_isolation(self):
        foreign_contact = Contact.objects.create(company=self.other_company, name='Client B')
        foreign = Invoice.objects.create(
            company=self.other_company, contact=foreign_contact, currency=self.tnd,
            invoice_date=date(2026, 6, 1), due_date=date(2026, 7, 1), status='draft',
        )
        self.assert_tenant_isolated(self.BASE, foreign.id)


class InvoiceLineUpdateTests(CompanyAPITestCase):
    """Les lignes se gèrent via le payload imbriqué de la facture (flux réel du front)."""

    BASE = '/api/v1/billing/invoices/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.tnd = get_tnd_currency()
        cls.contact = Contact.objects.create(company=cls.company, name='Client Lignes')

    def test_update_replaces_line_items_and_recomputes_totals(self):
        response = self.client.post(self.BASE, {
            'contact': self.contact.id,
            'currency': self.tnd.id,
            'issue_date': '2026-06-01',
            'due_date': '2026-07-01',
            'line_items': [
                {'description': 'Ligne initiale', 'quantity': '1.000',
                 'unit_price': '100.000', 'tax_rate': '0.19'},
            ],
        }, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        invoice_id = response.data['id']

        response = self.client.patch(f'{self.BASE}{invoice_id}/', {
            'line_items': [
                {'description': 'Ligne remplacée', 'quantity': '2.000',
                 'unit_price': '500.000', 'tax_rate': '0.19'},
            ],
        }, format='json')
        self.assertEqual(response.status_code, 200, response.content)

        invoice = Invoice.objects.get(pk=invoice_id)
        self.assertEqual(invoice.line_items.count(), 1)
        self.assertEqual(invoice.line_items.first().description, 'Ligne remplacée')
        self.assertEqual(invoice.subtotal_ht, Decimal('1000.000'))
