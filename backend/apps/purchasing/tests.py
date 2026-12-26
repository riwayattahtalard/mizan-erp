# backend/apps/purchasing/tests.py
"""Tests CRUD de l'API achats (fournisseurs d'articles, factures d'achat) + isolation."""
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile

from apps.core.tests.crud_base import CompanyAPITestCase
from apps.articles.models import Article
from apps.contacts.models import Contact
from apps.purchasing.models import PurchaseInvoice


class ArticleSupplierCRUDTests(CompanyAPITestCase):
    BASE = '/api/v1/purchasing/article-suppliers/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.article = Article.objects.create(company=cls.company, name='Détergent')
        cls.supplier = Contact.objects.create(
            company=cls.company, name='Fournisseur Alpha', is_supplier=True,
        )

    def test_article_supplier_crud_lifecycle(self):
        self.assert_crud_lifecycle(
            self.BASE,
            create_payload={
                'article': self.article.id,
                'supplier': self.supplier.id,
                'cost': '5.500',
                'supplier_reference': 'REF-123',
            },
            update_payload={'cost': '6.000', 'is_preferred': True},
        )


class PurchaseInvoiceCRUDTests(CompanyAPITestCase):
    BASE = '/api/v1/purchasing/invoices/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.supplier = Contact.objects.create(
            company=cls.company, name='Fournisseur Beta', is_supplier=True,
        )

    def test_purchase_invoice_crud_lifecycle(self):
        self.assert_crud_lifecycle(
            self.BASE,
            create_payload={
                'supplier': self.supplier.id,
                'invoice_number': 'FA-2026-001',
                'invoice_date': '2026-06-01',
                'due_date': '2026-07-01',
                'line_items': [
                    {'description': 'Produits d\'entretien', 'quantity': '10.000',
                     'unit_cost': '5.000', 'tax_rate': '0.19'},
                ],
            },
            update_payload={'notes': 'Facture pointée'},
        )

    def test_purchase_invoice_totals_computed_from_items(self):
        response = self.client.post(self.BASE, {
            'supplier': self.supplier.id,
            'invoice_number': 'FA-2026-002',
            'invoice_date': '2026-06-01',
            'line_items': [
                {'description': 'Ligne', 'quantity': '2.000',
                 'unit_cost': '100.000', 'tax_rate': '0.19'},
            ],
        }, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        invoice = PurchaseInvoice.objects.get(pk=response.data['id'])
        self.assertEqual(invoice.subtotal_ht, Decimal('200.000'))
        self.assertEqual(invoice.total_amount, Decimal('238.000'))

    def test_purchase_invoice_attachment_upload(self):
        """Le justificatif s'attache après création, sans toucher aux lignes."""
        response = self.client.post(self.BASE, {
            'supplier': self.supplier.id,
            'invoice_number': 'FA-2026-003',
            'invoice_date': '2026-06-01',
            'line_items': [
                {'description': 'Ligne', 'quantity': '1.000',
                 'unit_cost': '100.000', 'tax_rate': '0.19'},
            ],
        }, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        invoice_id = response.data['id']

        upload = SimpleUploadedFile('justificatif.pdf', b'%PDF-1.4 facture', content_type='application/pdf')
        patched = self.client.patch(f'{self.BASE}{invoice_id}/', {'attachment': upload}, format='multipart')
        self.assertEqual(patched.status_code, 200, patched.content)
        self.assertTrue(patched.data['attachment'])
        self.assertEqual(patched.data['attachment_name'], 'justificatif.pdf')

        invoice = PurchaseInvoice.objects.get(pk=invoice_id)
        self.assertTrue(invoice.attachment.name.startswith('purchase_invoices/'))
        # Les lignes et les totaux survivent au PATCH multipart.
        self.assertEqual(invoice.line_items.count(), 1)
        self.assertEqual(invoice.total_amount, Decimal('119.000'))
        invoice.attachment.delete(save=False)

    def test_purchase_invoice_attachment_size_limit(self):
        invoice = PurchaseInvoice.objects.create(
            company=self.company, supplier=self.supplier,
            invoice_number='FA-2026-004', invoice_date='2026-06-01',
        )
        oversized = SimpleUploadedFile('gros.jpg', b'x' * (15 * 1024 * 1024 + 1), content_type='image/jpeg')
        response = self.client.patch(f'{self.BASE}{invoice.id}/', {'attachment': oversized}, format='multipart')
        self.assertEqual(response.status_code, 400)
        self.assertIn('attachment', response.data)

    def test_purchase_invoice_tenant_isolation(self):
        foreign_supplier = Contact.objects.create(
            company=self.other_company, name='Fournisseur B', is_supplier=True,
        )
        foreign = PurchaseInvoice.objects.create(
            company=self.other_company, supplier=foreign_supplier,
            invoice_number='FA-B-001', invoice_date='2026-06-01',
        )
        self.assert_tenant_isolated(self.BASE, foreign.id)


class OcrExtractionTests(CompanyAPITestCase):
    """Extraction de factures fournisseurs : heuristiques TN + endpoint."""

    BASE = '/api/v1/purchasing/ocr-extract/'

    SAMPLE = """
        STE FOURNITURES DU SUD SARL
        Avenue Habib Bourguiba, Sfax
        Matricule Fiscal : 1234567/A/M/000

        FACTURE N° FA-2026/0158        Date : 05/07/2026

        Désignation                         Qté     PU HT      Total
        Détergent sol 5L                     50     18,000     900,000

        Total HT                                            900,000
        TVA 19%                                             171,000
        Droit de timbre                                       1,000
        Net à payer                                       1 072,000
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        from apps.fiscal.models import FiscalData
        cls.supplier = Contact.objects.create(
            company=cls.company, name='Fournitures du Sud', is_supplier=True,
        )
        FiscalData.objects.create(
            contact=cls.supplier, company=cls.company,
            unique_identifier='1234567', control_key='A', tva_code='A',
            category_code='M', establishment_number='000',
            fiscal_registration='1234567/A/M/000',
        )

    def test_parse_invoice_text_tunisian_fields(self):
        from apps.purchasing.ocr import parse_invoice_text
        f = parse_invoice_text(self.SAMPLE)
        self.assertEqual(f['invoice_number'], 'FA-2026/0158')
        self.assertEqual(f['invoice_date'], '2026-07-05')
        self.assertEqual(f['tax_id'], '1234567/A/M/000')
        self.assertEqual(f['subtotal_ht'], 900.0)
        self.assertEqual(f['total_tax'], 171.0)
        self.assertEqual(f['stamp_duty'], 1.0)
        self.assertEqual(f['total_amount'], 1072.0)
        self.assertEqual(f['tax_rate'], 0.19)

    def test_parse_completes_missing_ttc(self):
        from apps.purchasing.ocr import parse_invoice_text
        f = parse_invoice_text("Total HT 100,000\nTVA 19,000")
        self.assertEqual(f['total_amount'], 119.0)
        self.assertEqual(f['tax_rate'], 0.19)

    def test_supplier_match_by_tax_id_then_name(self):
        from apps.purchasing.ocr import match_supplier
        s = match_supplier(self.SAMPLE, '1234567/A/M/000', self.company.id)
        self.assertEqual(s.id, self.supplier.id)
        # Sans matricule : rapprochement par nom présent dans le texte.
        s2 = match_supplier(self.SAMPLE, None, self.company.id)
        self.assertEqual(s2.id, self.supplier.id)
        # Isolation : rien pour l'autre société.
        self.assertIsNone(match_supplier(self.SAMPLE, '1234567/A/M/000', self.other_company.id))

    def _make_pdf(self, text):
        # PyMuPDF est déclaré dans requirements/base.txt mais peut manquer d'une
        # image non reconstruite : on skippe plutôt que de faire échouer la suite.
        try:
            import fitz
        except ModuleNotFoundError:
            self.skipTest("PyMuPDF (pymupdf) absent de l'environnement")
        doc = fitz.open()
        page = doc.new_page()
        rect = fitz.Rect(40, 40, page.rect.width - 40, page.rect.height - 40)
        page.insert_textbox(rect, text, fontsize=10)
        data = doc.tobytes()
        doc.close()
        return data

    def test_endpoint_extracts_from_native_pdf(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        pdf = self._make_pdf(self.SAMPLE)
        r = self.client.post(self.BASE, {'file': SimpleUploadedFile('facture.pdf', pdf, 'application/pdf')},
                             format='multipart')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.data['method'], 'pdf-text')
        self.assertEqual(r.data['fields']['invoice_number'], 'FA-2026/0158')
        self.assertEqual(r.data['fields']['total_amount'], 1072.0)
        self.assertEqual(r.data['supplier']['id'], self.supplier.id)

    def test_endpoint_rejects_empty_and_missing_file(self):
        r = self.client.post(self.BASE, {}, format='multipart')
        self.assertEqual(r.status_code, 400)
