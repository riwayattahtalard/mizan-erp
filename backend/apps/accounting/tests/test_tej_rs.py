# backend/apps/accounting/tests/test_tej_rs.py
"""Tests de l'export TEJ (certificats de retenue à la source, XML mensuel)."""
from datetime import date
from decimal import Decimal
from xml.etree import ElementTree as ET

from django.test import TestCase

from apps.companies.models import Company
from apps.contacts.models import Contact
from apps.fiscal.models import FiscalData
from apps.purchasing.models import PurchaseInvoice, PurchaseInvoiceItem, SupplierPayment

from ..tej_rs import TejValidationError, _short_matricule, build_tej_rs_xml


class ShortMatriculeTests(TestCase):
    def test_normalizes_common_formats(self):
        self.assertEqual(_short_matricule('1234567/A/M/000'), '1234567A')
        self.assertEqual(_short_matricule('1234567AAM000'), '1234567A')
        self.assertEqual(_short_matricule('934567B'), '0934567B')   # zéro initial restitué
        self.assertIsNone(_short_matricule('ABC'))
        self.assertIsNone(_short_matricule(''))


class TejRsExportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            name='ACME', legal_name='ACME SARL', registration_number='RC-TEJ',
            tax_id='1234567/A/M/000',
        )
        cls.supplier = Contact.objects.create(
            company=cls.company, name='Fournitures du Sud', is_supplier=True,
            is_company=True, email='contact@fdsud.tn', phone='74 123 456',
            street='Route de Gabès', city='Sfax',
        )
        FiscalData.objects.create(
            contact=cls.supplier, company=cls.company,
            unique_identifier='7654321', control_key='Y', tva_code='A',
            category_code='M', establishment_number='000',
            fiscal_registration='7654321/Y/A/M/000',
        )
        cls.invoice = PurchaseInvoice.objects.create(
            company=cls.company, supplier=cls.supplier,
            invoice_number='FA-2026/0158', invoice_date=date(2026, 6, 10),
        )
        # HT 1000 + TVA 19 % = TTC 1190 (via une vraie ligne : update_amounts()
        # recalcule les totaux depuis les lignes à chaque règlement).
        PurchaseInvoiceItem.objects.create(
            purchase_invoice=cls.invoice, description='Détergent',
            quantity=1, unit_cost=Decimal('1000.000'), tax_rate=Decimal('0.19'))
        cls.invoice.refresh_from_db()

    def _pay(self, **kw):
        defaults = dict(company=self.company, supplier=self.supplier,
                        purchase_invoice=self.invoice, amount=Decimal('1190.000'),
                        payment_date=date(2026, 6, 15), reference='CHQ-889',
                        withholding_rate=Decimal('1.5'))
        defaults.update(kw)
        return SupplierPayment.objects.create(**defaults)

    def test_filename_and_structure_conform(self):
        self._pay()
        filename, xml = build_tej_rs_xml(self.company, 2026, 6)
        self.assertEqual(filename, '1234567A-2026-06-0.xml')
        self.assertTrue(xml.startswith(b"<?xml version='1.0' encoding='UTF-8'?>")
                        or xml.startswith(b'<?xml version="1.0" encoding="UTF-8"?>'))

        root = ET.fromstring(xml)
        self.assertEqual(root.tag, 'DeclarationsRS')
        self.assertEqual(root.get('VersionSchema'), '1.0')
        self.assertEqual(root.findtext('Declarant/Identifiant'), '1234567A')
        self.assertEqual(root.findtext('ReferenceDeclaration/MoisDepot'), '06')

        cert = root.find('AjouterCertificats/Certificat')
        self.assertEqual(cert.findtext('Beneficiaire/IdTaxpayer/MatriculeFiscal/Identifiant'),
                         '7654321Y')
        self.assertEqual(cert.findtext('Beneficiaire/NometprenonOuRaisonsociale'),
                         'Fournitures du Sud')
        self.assertEqual(cert.findtext('Beneficiaire/InfosContact/AdresseMail'),
                         'contact@fdsud.tn')
        self.assertEqual(cert.findtext('DatePayement'), '15/06/2026')
        self.assertEqual(cert.findtext('Ref_certif_chez_declarant'), 'CHQ-889')

        op = cert.find('ListeOperations/Operation')
        self.assertEqual(op.get('IdTypeOperation'), 'RS7_000002')
        # Montants en millimes entiers : TTC 1190.000 -> 1190000 ; RS 1.5 % = 17.850.
        self.assertEqual(op.findtext('MontantTTC'), '1190000')
        self.assertEqual(op.findtext('MontantHT'), '1000000')   # prorata facture
        self.assertEqual(op.findtext('MontantRS'), '17850')
        self.assertEqual(op.findtext('MontantNetServi'), '1172150')
        self.assertEqual(op.findtext('TauxRS'), '1.50')
        self.assertEqual(cert.findtext('TotalPayement/TotalMontantRS'), '17850')

    def test_missing_supplier_data_listed_as_errors(self):
        bare = Contact.objects.create(company=self.company, name='Sans Infos', is_supplier=True)
        inv = PurchaseInvoice.objects.create(company=self.company, supplier=bare,
                                             invoice_number='X-1', invoice_date=date(2026, 6, 1))
        SupplierPayment.objects.create(company=self.company, supplier=bare,
                                       purchase_invoice=inv, amount=Decimal('2000'),
                                       payment_date=date(2026, 6, 20),
                                       withholding_rate=Decimal('1.5'))
        with self.assertRaises(TejValidationError) as ctx:
            build_tej_rs_xml(self.company, 2026, 6)
        joined = ' '.join(ctx.exception.errors)
        self.assertIn('matricule fiscal', joined)
        self.assertIn('email', joined)
        self.assertIn('téléphone', joined)

    def test_empty_month_is_an_explicit_error(self):
        with self.assertRaises(TejValidationError) as ctx:
            build_tej_rs_xml(self.company, 2026, 1)
        self.assertIn('Aucun règlement', ctx.exception.errors[0])
