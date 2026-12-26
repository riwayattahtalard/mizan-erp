"""
Facture électronique TTN : TEIF, signature XAdES, dépôt, archive, API.

Suit le plan de tests de TUNTRUST_TTN.md §7 :
7.1 règles métier du TEIF, 7.2 validation contre le XSD officiel,
7.3 signature (dont vérification par xmlsec1, outil tiers), 7.4 cycle de dépôt
avec un TTN simulé (rejet, délai dépassé sans doublon, lot, gros document),
7.5 isolation entre sociétés.
"""
import base64
import shutil
import subprocess
import tempfile
from datetime import date, datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from django.core.exceptions import ValidationError
from django.test import TestCase
from lxml import etree

from apps.billing.einvoice import service, ttn, xades
from apps.billing.einvoice.models import EInvoiceConfig, EInvoiceDocument, EInvoiceEvent
from apps.billing.einvoice.testing import FakeRevocation, FakeTSA, TestPKI
from apps.billing.einvoice.validation import compare_with_invoice, summarize, validate_teif
from apps.billing.models import Invoice, InvoiceItem
from apps.billing.teif import TeifError, generate_teif_bytes
from apps.companies.models import Company
from apps.contacts.models import Contact
from apps.core.models import Currency
from apps.core.money import get_tnd_currency
from apps.core.tests.crud_base import CompanyAPITestCase
from apps.fiscal.models import FiscalData

DS = '{http://www.w3.org/2000/09/xmldsig#}'
PKI = TestPKI()  # une seule PKI pour la suite : générer des clés RSA coûte cher


def make_company(name='Société Émettrice', tax_id='1234567ABM000', plan='professional'):
    return Company.objects.create(
        name=name, legal_name=f'{name} SARL', registration_number=f'RC-{tax_id}', tax_id=tax_id,
        street='12 rue de Marseille', city='Tunis', zip_code='1000', bank_name='BIAT',
        bank_rib='08 006 0123456789012 34', plan=plan)


def make_client(company, name='Client SA', matricule='7654321NAP000', is_company=True):
    contact = Contact.objects.create(company=company, name=name, is_company=is_company,
                                     street='Avenue Habib Bourguiba', city='Sfax', zip_code='3000')
    if matricule is not None:
        FiscalData.objects.create(
            contact=contact, company=company, unique_identifier=matricule[:7],
            control_key=matricule[7:8], tva_code=matricule[8:9], category_code=matricule[9:10],
            establishment_number=matricule[10:], fiscal_registration=matricule)
    return contact


def make_invoice(company, contact, lines=None, status='open', stamp=Decimal('1.000'), **extra):
    invoice = Invoice.objects.create(
        company=company, contact=contact, currency=extra.pop('currency', get_tnd_currency()),
        invoice_date=date(2026, 9, 1), due_date=date(2026, 10, 1), status=status, stamp_duty=stamp, **extra)
    for idx, line in enumerate(lines or [{}], 1):
        InvoiceItem.objects.create(invoice=invoice, sequence=idx, **{
            'description': f'Prestation {idx}', 'quantity': Decimal('1'),
            'unit_price': Decimal('100.000'), 'tax_rate': Decimal('0.19'), **line})
    invoice.refresh_from_db()
    invoice.update_amounts()
    invoice.refresh_from_db()
    return invoice


def parse(xml):
    return etree.fromstring(xml)


def moa(node, code):
    return node.find(f'.//Moa[@amountTypeCode="{code}"]/Amount')


# ---------------------------------------------------------------------------
# 7.1 / 7.2 — Génération TEIF
# ---------------------------------------------------------------------------

class TeifGenerationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = make_company()
        cls.client_co = make_client(cls.company)

    def assert_valid(self, xml):
        report = validate_teif(xml, signed=False)
        self.assertEqual(report.errors, [], xml.decode())
        self.assertEqual(report.warnings, [], xml.decode())
        return parse(xml)

    def test_facture_simple_19_pourcent(self):
        invoice = make_invoice(self.company, self.client_co)
        root = self.assert_valid(generate_teif_bytes(invoice))

        self.assertEqual(root.findtext('InvoiceBody/Bgm/DocumentType'), 'Facture')
        self.assertEqual(root.find('InvoiceBody/Bgm/DocumentType').get('code'), 'I-11')
        body = root.find('InvoiceBody')
        self.assertEqual(moa(body.find('InvoiceMoa'), 'I-176').text, '100.000')  # HT
        self.assertEqual(moa(body.find('InvoiceMoa'), 'I-180').text, '120.000')  # TTC = 100 + 19 + 1
        self.assertEqual(moa(body.find('InvoiceMoa'), 'I-180').get('currencyIdentifier'), 'TND')
        vat = body.find('InvoiceTax/InvoiceTaxDetails/Tax/TaxTypeName[@code="I-1602"]/../..')
        self.assertEqual(vat.findtext('Tax/TaxDetails/TaxRate'), '19')
        self.assertEqual(moa(vat, 'I-178').text, '19.000')
        stamp = body.find('InvoiceTax/InvoiceTaxDetails/Tax/TaxTypeName[@code="I-1601"]/../..')
        self.assertEqual(moa(stamp, 'I-178').text, '1.000')
        line = body.find('LinSection/Lin')
        self.assertEqual(moa(line, 'I-183').text, '100.000')  # prix unitaire
        self.assertEqual(moa(line, 'I-171').text, '100.000')  # total HT ligne

    def test_montant_en_lettres(self):
        root = parse(generate_teif_bytes(make_invoice(self.company, self.client_co)))
        words = root.findtext('.//Moa[@amountTypeCode="I-180"]/AmountDescription')
        self.assertIn('Cent Vingt', words)

    def test_multi_taux_un_recapitulatif_par_taux(self):
        invoice = make_invoice(self.company, self.client_co, lines=[
            {'tax_rate': Decimal('0')}, {'tax_rate': Decimal('0.07')},
            {'tax_rate': Decimal('0.13')}, {'tax_rate': Decimal('0.19')}])
        root = self.assert_valid(generate_teif_bytes(invoice))
        rates = [d.findtext('Tax/TaxDetails/TaxRate')
                 for d in root.iterfind('.//InvoiceTaxDetails') if d.find('Tax/TaxTypeName').get('code') == 'I-1602']
        self.assertEqual(rates, ['0', '7', '13', '19'])
        # 4 × 100 HT + TVA (0 + 7 + 13 + 19) + timbre 1
        self.assertEqual(moa(root.find('InvoiceBody/InvoiceMoa'), 'I-180').text, '440.000')

    def test_fodec_declare_comme_taxe_distincte(self):
        invoice = make_invoice(self.company, self.client_co, lines=[
            {'apply_fodec': True, 'fodec_rate': Decimal('0.01')}])
        root = self.assert_valid(generate_teif_bytes(invoice))
        fodec = root.find('.//InvoiceTaxDetails/Tax/TaxTypeName[@code="I-162"]/../..')
        self.assertIsNotNone(fodec)
        self.assertEqual(moa(fodec, 'I-178').text, '1.000')
        vat = root.find('.//InvoiceTaxDetails/Tax/TaxTypeName[@code="I-1602"]/../..')
        self.assertEqual(moa(vat, 'I-177').text, '101.000')  # TVA assise sur HT + FODEC

    def test_remise_ligne_recalculable(self):
        invoice = make_invoice(self.company, self.client_co, lines=[
            {'quantity': Decimal('2'), 'discount_percent': Decimal('10')}])
        root = self.assert_valid(generate_teif_bytes(invoice))
        line = root.find('InvoiceBody/LinSection/Lin')
        self.assertEqual(line.findtext('LinAlc/Pcd/Percentage'), '10')
        self.assertEqual(line.find('LinAlc/Alc').get('allowanceCode'), 'I-151')
        self.assertEqual(moa(line, 'I-183').text, '100.000')
        self.assertEqual(moa(line, 'I-171').text, '180.000')  # 2 × 100 − 10 %

    def test_facture_en_devise_porte_devise_et_cours(self):
        eur, _ = Currency.objects.get_or_create(code='EUR', defaults={'name': 'Euro', 'symbol': '€'})
        invoice = make_invoice(self.company, self.client_co, currency=eur, exchange_rate=Decimal('3.412500'))
        root = self.assert_valid(generate_teif_bytes(invoice))
        self.assertEqual(moa(root.find('InvoiceBody/InvoiceMoa'), 'I-180').get('currencyIdentifier'), 'EUR')
        self.assertIn('1 EUR = 3.412500 TND', root.findtext('InvoiceBody/Ftx/FreeTextDetail/FreeTexts'))

    def test_avoir_reference_la_facture_d_origine(self):
        original = make_invoice(self.company, self.client_co)
        credit = make_invoice(self.company, self.client_co, document_type='credit_note',
                              reversed_invoice=original)
        root = self.assert_valid(generate_teif_bytes(credit))
        self.assertEqual(root.find('InvoiceBody/Bgm/DocumentType').get('code'), 'I-12')
        ref = root.find('InvoiceBody/Bgm/DocumentReferences/DocumentReference/Reference')
        self.assertEqual(ref.get('refID'), 'I-89')
        self.assertEqual(ref.text, original.invoice_number)

    def test_matricule_sans_zero_initial_normalise(self):
        company = make_company('Sans Zéro', tax_id='234567ABM000')
        root = self.assert_valid(generate_teif_bytes(make_invoice(company, make_client(company))))
        self.assertEqual(root.findtext('InvoiceHeader/MessageSenderIdentifier'), '0234567ABM000')

    def test_matricule_avec_separateurs_normalise(self):
        company = make_company('Séparateurs', tax_id='1234568/B/B/M/000')
        root = self.assert_valid(generate_teif_bytes(make_invoice(company, make_client(company))))
        self.assertEqual(root.findtext('InvoiceHeader/MessageSenderIdentifier'), '1234568BBM000')

    def test_particulier_identifie_par_cin(self):
        person = make_client(self.company, 'Mme Particulière', matricule=None, is_company=False)
        FiscalData.objects.create(contact=person, company=self.company, unique_identifier='04801333',
                                  control_key='', tva_code='', category_code='', establishment_number='')
        root = self.assert_valid(generate_teif_bytes(make_invoice(self.company, person)))
        receiver = root.find('InvoiceHeader/MessageRecieverIdentifier')
        self.assertEqual((receiver.text, receiver.get('type')), ('04801333', 'I-02'))
        self.assertEqual(root.find('.//PartnerDetails[@functionCode="I-64"]/Nad/PartnerName').get('nameType'),
                         'Physical')

    def test_client_sans_identifiant_refuse_explicitement(self):
        anonymous = make_client(self.company, 'Sans MF', matricule=None)
        with self.assertRaisesMessage(TeifError, 'Identifiant fiscal du client'):
            generate_teif_bytes(make_invoice(self.company, anonymous))

    def test_matricule_societe_invalide_refuse(self):
        company = make_company('Mauvais MF', tax_id='656543E')
        with self.assertRaisesMessage(TeifError, 'Matricule fiscal de la société invalide'):
            generate_teif_bytes(make_invoice(company, make_client(company)))

    def test_brouillon_refuse(self):
        with self.assertRaises(TeifError):
            generate_teif_bytes(make_invoice(self.company, self.client_co, status='draft'))

    def test_facture_sans_ligne_refusee(self):
        invoice = make_invoice(self.company, self.client_co)
        invoice.line_items.all().delete()
        with self.assertRaisesMessage(TeifError, 'aucune ligne'):
            generate_teif_bytes(invoice)

    def test_generation_deterministe(self):
        invoice = make_invoice(self.company, self.client_co)
        self.assertEqual(generate_teif_bytes(invoice), generate_teif_bytes(invoice))

    def test_resume_wysiwys_concorde_avec_la_facture(self):
        invoice = make_invoice(self.company, self.client_co, lines=[{}, {'quantity': Decimal('3')}])
        summary = summarize(generate_teif_bytes(invoice))
        self.assertEqual(compare_with_invoice(summary, invoice), [])
        self.assertEqual(summary['total_ttc'], '477.000')
        self.assertEqual(summary['buyer']['identifier'], '7654321NAP000')

    def test_ecart_xml_facture_detecte(self):
        invoice = make_invoice(self.company, self.client_co)
        summary = summarize(generate_teif_bytes(invoice))
        summary['total_ttc'] = '999.000'
        self.assertTrue(compare_with_invoice(summary, invoice))


# ---------------------------------------------------------------------------
# 7.3 — Signature XAdES
# ---------------------------------------------------------------------------

class XadesSignatureTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        company = make_company()
        cls.xml = generate_teif_bytes(make_invoice(company, make_client(company)))

    def sign(self, **kwargs):
        return xades.sign(self.xml, PKI.signer_obj(), claimed_role='Gérant', **kwargs)

    def test_signature_b_valide_et_conforme_au_schema_signe(self):
        signed = self.sign()
        result = xades.verify(signed, trusted_roots=[PKI.root])
        self.assertTrue(result.valid, result.errors)
        self.assertTrue(result.chain_trusted)
        self.assertEqual(result.level, 'B')
        self.assertEqual(validate_teif(signed, signed=True).errors, [])

    def test_structure_imposee_par_ttn(self):
        root = parse(self.sign())
        sig = root.find(f'{DS}Signature')
        self.assertEqual(sig.get('Id'), 'SigFrs')
        self.assertIs(sig.getprevious(), root.find('InvoiceBody'))
        ref = sig.find(f'{DS}SignedInfo/{DS}Reference[@Id="r-id-frs"]')
        self.assertEqual(ref.get('URI'), '')
        xpaths = [t.findtext(f'{DS}XPath') for t in ref.iter(f'{DS}Transform') if t.find(f'{DS}XPath') is not None]
        self.assertEqual(xpaths, ['not(ancestor-or-self::ds:Signature)', 'not(ancestor-or-self::RefTtnVal)'])
        self.assertIsNotNone(sig.find(f'{DS}SignedInfo/{DS}Reference[@URI="#xades-SigFrs"]'))
        self.assertIn('2.16.788.1.2.1', etree.tostring(sig).decode())

    def test_modification_d_un_octet_invalide_la_signature(self):
        signed = self.sign()
        tampered = signed.replace(b'<Amount currencyIdentifier="TND">120.000',
                                  b'<Amount currencyIdentifier="TND">121.000', 1)
        self.assertNotEqual(signed, tampered)
        self.assertFalse(xades.verify(tampered, trusted_roots=[PKI.root]).valid)

    def test_proprietes_signees_protegees(self):
        signed = self.sign()
        root = parse(signed)
        el = root.find('.//{http://uri.etsi.org/01903/v1.3.2#}SigningTime')
        el.text = '2020-01-01T00:00:00Z'
        self.assertFalse(xades.verify(etree.tostring(root), trusted_roots=[PKI.root]).valid)

    def test_signature_survit_a_la_contre_signature_ttn(self):
        """TTN insère RefTtnVal et sa propre signature : la nôtre doit rester valide."""
        root = parse(self.sign())
        ref = etree.Element('RefTtnVal')
        etree.SubElement(ref, 'ReferenceTTN', refID='I-88').text = 'TTN-REF-0001'
        etree.SubElement(ref, 'ReferenceCEV').text = 'QRBASE64'
        root.find(f'{DS}Signature').addprevious(ref)
        ttn_sig = etree.SubElement(root, f'{DS}Signature', Id='SigTTN', nsmap={'ds': DS[1:-1]})
        etree.SubElement(ttn_sig, f'{DS}SignatureValue').text = 'AAAA'
        result = xades.verify(etree.tostring(root), trusted_roots=[PKI.root])
        self.assertTrue(result.valid, result.errors)

    def test_racine_inconnue_signalee(self):
        other = TestPKI()
        result = xades.verify(self.sign(), trusted_roots=[other.root])
        self.assertFalse(result.valid)
        self.assertFalse(result.chain_trusted)

    def test_racine_tuntrust_livree(self):
        roots = xades.load_trusted_roots()
        self.assertTrue(any('Tunisia National Root CA' in r.subject.rfc4514_string() for r in roots))

    def test_certificat_expire_refuse_a_la_signature(self):
        expired = TestPKI(signer_days=10, signer_not_before=datetime.now(dt_timezone.utc) - timedelta(days=30))
        with self.assertRaisesMessage(Exception, 'expiré'):
            xades.sign(self.xml, expired.signer_obj())

    def test_horodatage_rend_la_signature_verifiable_apres_expiration(self):
        """7.3 : vérification après expiration simulée du certificat (intérêt de T/LTA)."""
        short = TestPKI(signer_days=30)
        signed = xades.sign(self.xml, short.signer_obj(), level='T', tsa=FakeTSA(short))
        later = datetime.now(dt_timezone.utc) + timedelta(days=400)
        result = xades.verify(signed, trusted_roots=[short.root], now=later)
        self.assertTrue(result.valid, result.errors)
        self.assertIsNotNone(result.timestamp_time)

    def test_horodatage_posterieur_a_l_expiration_ne_prouve_rien(self):
        short = TestPKI(signer_days=30)
        late_tsa = FakeTSA(short, clock=lambda: datetime.now(dt_timezone.utc) + timedelta(days=60))
        signed = xades.sign(self.xml, short.signer_obj(), level='T', tsa=late_tsa)
        result = xades.verify(signed, trusted_roots=[short.root])
        self.assertFalse(result.valid)
        self.assertTrue(any('hors validité' in e for e in result.errors))

    def test_niveau_lt_incorpore_certificats_et_ocsp(self):
        signed = self.sign(level='LT', tsa=FakeTSA(PKI), revocation=FakeRevocation(PKI))
        result = xades.verify(signed, trusted_roots=[PKI.root])
        self.assertTrue(result.valid, result.errors)
        self.assertEqual((result.level, result.revocation), ('LT', 'good'))

    def test_niveau_lta_puis_renouvellement(self):
        tsa = FakeTSA(PKI)
        signed = self.sign(level='LTA', tsa=tsa, revocation=FakeRevocation(PKI))
        renewed = xades.augment(signed, 'LTA', tsa=tsa, renew_archive=True)
        result = xades.verify(renewed, trusted_roots=[PKI.root])
        self.assertTrue(result.valid, result.errors)
        self.assertEqual(len(result.archive_timestamps), 2)
        tampered = renewed.replace(b'Prestation 1', b'Prestation X', 1)
        self.assertFalse(xades.verify(tampered, trusted_roots=[PKI.root]).valid)

    def test_certificat_revoque_bloque_le_niveau_lt(self):
        with self.assertRaisesMessage(xades.XadesError, 'révoqué'):
            self.sign(level='LT', tsa=FakeTSA(PKI), revocation=FakeRevocation(PKI, revoked=[PKI.signer]))

    def test_verification_par_xmlsec1(self):
        """Se vérifier soi-même ne prouve rien : un outil tiers doit valider."""
        if not shutil.which('xmlsec1'):
            self.skipTest('xmlsec1 non installé')
        with tempfile.TemporaryDirectory() as tmp:
            for level in ('B', 'LTA'):
                path = Path(tmp) / f'{level}.xml'
                path.write_bytes(self.sign(level=level, tsa=FakeTSA(PKI), revocation=FakeRevocation(PKI)))
                root_pem = Path(tmp) / 'root.pem'
                root_pem.write_bytes(PKI.root.public_bytes(serialization.Encoding.PEM))
                proc = subprocess.run(  # nosec B603 B607 - outil de test, arguments fixes
                    ['xmlsec1', '--verify', '--trusted-pem', str(root_pem),
                     '--id-attr:Id', 'http://uri.etsi.org/01903/v1.3.2#:SignedProperties', str(path)],
                    capture_output=True, text=True, timeout=60)
                self.assertEqual(proc.returncode, 0, f'{level}: {proc.stderr}')
                self.assertIn('OK', proc.stdout + proc.stderr)


# ---------------------------------------------------------------------------
# 7.4 — Dépôt TTN (client simulé)
# ---------------------------------------------------------------------------

class FakeTTN:
    """TTN scriptable : enregistre les dépôts, rejoue des pannes et des verdicts."""

    def __init__(self, save_errors=(), consult_items=None):
        self.save_errors = list(save_errors)
        self.saved = []
        self.consult_items = consult_items or []
        self.consults = 0

    def save_efact(self, signed_xml):
        self.saved.append(signed_xml)
        if self.save_errors:
            raise self.save_errors.pop(0)
        return '4242'

    def consult_efact(self, document_number=None, submission_id=None):
        self.consults += 1
        return self.consult_items


def ttn_validated_item(signed_xml, number, reference='TTN-2026-0001'):
    root = parse(signed_xml)
    ref = etree.Element('RefTtnVal')
    etree.SubElement(ref, 'ReferenceTTN', refID='I-88').text = reference
    qr = base64.b64encode(b'\x89PNG\r\n\x1a\nFAKE').decode()
    etree.SubElement(ref, 'ReferenceCEV').text = qr
    root.find(f'{DS}Signature').addprevious(ref)
    return ttn.ConsultItem(document_number=number, submission_id='4242', generated_ref=reference,
                           xml_content=etree.tostring(root, xml_declaration=True, encoding='UTF-8'))


class DepotTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = make_company()
        cls.client_co = make_client(cls.company)
        cls.config = EInvoiceConfig.objects.create(company=cls.company, is_enabled=True, environment='test',
                                                   ttn_login='user', ttn_password='pw')
        service.install_pkcs12(cls.config, PKI.pkcs12('secret'), 'secret')

    def setUp(self):
        self.invoice = make_invoice(self.company, self.client_co)

    def submit(self, client, **kwargs):
        prepared = service.prepare(self.invoice)
        return service.submit(self.invoice.pk, expected_hash=prepared.sha256, client=client,
                              revocation=FakeRevocation(PKI), **kwargs)

    def test_cycle_nominal_signature_depot_validation_qr(self):
        fake = FakeTTN()
        invoice, outcome = self.submit(fake)
        self.assertEqual(outcome, 'submitted')
        invoice.refresh_from_db()
        self.assertEqual((invoice.ttn_status, invoice.ttn_submission_id), ('pending', '4242'))
        signed = EInvoiceDocument.objects.get(invoice=invoice, kind='signed')
        self.assertEqual(fake.saved, [signed.content.encode()])

        fake.consult_items = [ttn_validated_item(fake.saved[0], invoice.invoice_number)]
        invoice, outcome = service.refresh(invoice.pk, client=fake)
        invoice.refresh_from_db()
        self.assertEqual(outcome, 'validated')
        self.assertEqual(invoice.ttn_reference, 'TTN-2026-0001')
        self.assertTrue(EInvoiceDocument.objects.filter(invoice=invoice, kind='ttn').exists())
        self.assertTrue(xades.verify(invoice.teif_xml.encode(), trusted_roots=[PKI.root]).valid)

        from apps.billing.services import InvoiceService
        context = InvoiceService.build_pdf_context(invoice)
        self.assertTrue(context['ttn_qr'].startswith('data:image/png;base64,'))
        kinds = list(EInvoiceEvent.objects.filter(invoice=invoice).values_list('kind', flat=True))
        self.assertIn('signed', kinds)
        self.assertIn('submitted', kinds)
        self.assertIn('validated', kinds)

    def test_pdf_porte_la_reference_et_le_qr_ttn(self):
        import fitz

        from apps.billing.services import InvoiceService
        fake = FakeTTN()
        self.submit(fake)
        import io
        import qrcode
        from qrcode.image.pil import PilImage
        buf = io.BytesIO()
        qrcode.make('TTN QR', image_factory=PilImage).save(buf, format='PNG')
        item = ttn_validated_item(fake.saved[0], self.invoice.invoice_number, 'TTN-PDF-0042')
        root = parse(item.xml_content)
        root.find('RefTtnVal/ReferenceCEV').text = base64.b64encode(buf.getvalue()).decode()
        item.xml_content = etree.tostring(root, xml_declaration=True, encoding='UTF-8')
        fake.consult_items = [item]
        service.refresh(self.invoice.pk, client=fake)
        self.invoice.refresh_from_db()

        pdf, _ = InvoiceService.generate_pdf(self.invoice)
        document = fitz.open(stream=pdf, filetype='pdf')
        text = ''.join(page.get_text() for page in document)
        self.assertIn('TTN-PDF-0042', text)
        self.assertIn('El Fatoora', text)
        self.assertGreaterEqual(sum(len(page.get_images()) for page in document), 1)

    def test_facture_deposee_verrouillee(self):
        self.submit(FakeTTN())
        self.invoice.refresh_from_db()
        with self.assertRaises(ValidationError):
            InvoiceItem.objects.create(invoice=self.invoice, description='Ajout', quantity=1,
                                       unit_price=Decimal('5'))

    def test_apercu_perime_refuse(self):
        with self.assertRaisesMessage(service.EInvoiceError, "a changé depuis l'aperçu"):
            service.submit(self.invoice.pk, expected_hash='0' * 64, client=FakeTTN(),
                           revocation=FakeRevocation(PKI))
        self.assertFalse(EInvoiceDocument.objects.filter(invoice=self.invoice).exists())

    def test_rejet_ttn_motif_conserve_puis_nouvelle_signature(self):
        invoice, outcome = self.submit(FakeTTN(save_errors=[ttn.TTNRejected('Matricule client inconnu')]))
        invoice.refresh_from_db()
        self.assertEqual(outcome, 'rejected')
        self.assertEqual(invoice.ttn_status, 'rejected')
        self.assertIn('Matricule client inconnu', invoice.ttn_rejection_reason)
        invoice, outcome = self.submit(FakeTTN())
        self.assertEqual(outcome, 'submitted')
        self.assertEqual(EInvoiceDocument.objects.filter(invoice=invoice, kind='signed').count(), 2)

    def test_delai_depasse_puis_document_retrouve_sans_doublon(self):
        """Timeout au dépôt alors que TTN avait reçu : on adopte, on ne redépose pas."""
        fake = FakeTTN(save_errors=[ttn.TTNUnavailable('ReadTimeout')])
        invoice, outcome = self.submit(fake)
        invoice.refresh_from_db()
        self.assertEqual((outcome, invoice.ttn_status), ('retry', 'submitting'))
        fake.consult_items = [ttn.ConsultItem(document_number=invoice.invoice_number)]
        invoice, outcome = service.deliver(invoice.pk, client=fake)
        invoice.refresh_from_db()
        self.assertEqual(outcome, 'adopted')
        self.assertEqual(invoice.ttn_status, 'pending')
        self.assertEqual(len(fake.saved), 1)

    def test_delai_depasse_puis_redepot_des_memes_octets(self):
        fake = FakeTTN(save_errors=[ttn.TTNUnavailable('ConnectionError')])
        self.submit(fake)
        _, outcome = service.deliver(self.invoice.pk, client=fake)
        self.assertEqual(outcome, 'submitted')
        self.assertEqual(len(fake.saved), 2)
        self.assertEqual(fake.saved[0], fake.saved[1])  # jamais de nouvelle signature
        self.assertEqual(EInvoiceDocument.objects.filter(invoice=self.invoice, kind='signed').count(), 1)

    def test_double_clic_refuse(self):
        self.submit(FakeTTN(save_errors=[ttn.TTNUnavailable('ReadTimeout')]))
        with self.assertRaisesMessage(service.EInvoiceError, 'déjà en cours'):
            self.submit(FakeTTN())

    def test_certificat_revoque_refus_de_signer(self):
        prepared = service.prepare(self.invoice)
        with self.assertRaisesMessage(service.EInvoiceError, 'révoqué'):
            service.submit(self.invoice.pk, expected_hash=prepared.sha256, client=FakeTTN(),
                           revocation=FakeRevocation(PKI, revoked=[PKI.signer]))
        self.assertTrue(EInvoiceEvent.objects.filter(invoice=self.invoice, kind='sign_failed').exists())

    def test_depot_en_lot_cachet_serveur(self):
        invoices = [make_invoice(self.company, self.client_co) for _ in range(3)]
        fake = FakeTTN()
        for invoice in invoices:
            _, outcome = service.submit(invoice.pk, client=fake, revocation=FakeRevocation(PKI))
            self.assertEqual(outcome, 'submitted')
        self.assertEqual(len(fake.saved), 3)

    def test_facture_volumineuse(self):
        big = make_invoice(self.company, self.client_co, lines=[
            {'description': f'Intervention de maintenance préventive n° {i} — site {i % 17}'}
            for i in range(300)])
        prepared = service.prepare(big)
        self.assertGreater(len(prepared.xml), 50 * 1024)
        self.assertTrue(prepared.ok, prepared.errors + prepared.differences)
        _, outcome = service.submit(big.pk, expected_hash=prepared.sha256, client=FakeTTN(),
                                    revocation=FakeRevocation(PKI))
        self.assertEqual(outcome, 'submitted')

    def test_copie_d_archive_lta(self):
        self.config.archive_level = 'LTA'
        self.config.save()
        prepared = service.prepare(self.invoice)
        service.submit(self.invoice.pk, expected_hash=prepared.sha256, client=FakeTTN(),
                       tsa=FakeTSA(PKI), revocation=FakeRevocation(PKI))
        archive = EInvoiceDocument.objects.get(invoice=self.invoice, kind='archive')
        self.assertEqual(archive.signature_level, 'LTA')
        result = xades.verify(archive.content.encode(), trusted_roots=[PKI.root])
        self.assertTrue(result.valid, result.errors)

    def test_simulation_de_bout_en_bout(self):
        company = make_company('Démo', tax_id='7777777ABM000')
        config = EInvoiceConfig.objects.create(company=company, is_enabled=True, environment='simulation')
        service.generate_demo_certificate(config)
        invoice = make_invoice(company, make_client(company))
        prepared = service.prepare(invoice)
        _, outcome = service.submit(invoice.pk, expected_hash=prepared.sha256)
        self.assertEqual(outcome, 'submitted')
        invoice, outcome = service.refresh(invoice.pk)
        invoice.refresh_from_db()
        self.assertEqual(outcome, 'validated')
        self.assertTrue(invoice.ttn_reference.startswith('SIMULATION-'))

    def test_certificat_de_demonstration_refuse_hors_simulation(self):
        company = make_company('Démo prod', tax_id='7777778ABM000')
        config = EInvoiceConfig.objects.create(company=company, is_enabled=True, environment='simulation')
        service.generate_demo_certificate(config)
        config.environment = 'test'
        config.save()
        invoice = make_invoice(company, make_client(company))
        with self.assertRaisesMessage(service.EInvoiceError, 'démonstration'):
            service.submit(invoice.pk, client=FakeTTN(), revocation=FakeRevocation(PKI))


class ArchiveImmuabiliteTests(TestCase):
    def setUp(self):
        company = make_company()
        self.invoice = make_invoice(company, make_client(company))
        self.doc = EInvoiceDocument.objects.create(company=company, invoice=self.invoice, kind='signed',
                                                   content='<TEIF/>')

    def test_empreinte_et_retention(self):
        self.assertTrue(self.doc.integrity_ok)
        self.assertGreaterEqual((self.doc.retain_until - date.today()).days, 3650)

    def test_modification_interdite(self):
        self.doc.content = '<TEIF>modifié</TEIF>'
        with self.assertRaises(ValidationError):
            self.doc.save()
        with self.assertRaises(ValidationError):
            EInvoiceDocument.objects.filter(pk=self.doc.pk).update(content='x')

    def test_suppression_interdite(self):
        with self.assertRaises(ValidationError):
            self.doc.delete()
        with self.assertRaises(ValidationError):
            EInvoiceDocument.objects.filter(pk=self.doc.pk).delete()


# ---------------------------------------------------------------------------
# API, permissions et isolation (7.5)
# ---------------------------------------------------------------------------

class EInvoiceAPITests(CompanyAPITestCase):
    BASE = '/api/v1/billing/einvoice/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        Company.objects.filter(pk=cls.company.pk).update(plan='professional', tax_id='1234567ABM000')
        Company.objects.filter(pk=cls.other_company.pk).update(plan='professional', tax_id='1234568ABM000')
        cls.company.refresh_from_db()
        cls.other_company.refresh_from_db()
        cls.contact = make_client(cls.company)
        cls.invoice = make_invoice(cls.company, cls.contact)
        cls.foreign_invoice = make_invoice(cls.other_company, make_client(cls.other_company))

    def enable_simulation(self):
        response = self.client.patch(f'{self.BASE}config/', {'is_enabled': True, 'environment': 'simulation'},
                                     format='json')
        self.assertEqual(response.status_code, 200, response.content)
        response = self.client.post(f'{self.BASE}config/certificate/', {'demo': True}, format='json')
        self.assertEqual(response.status_code, 200, response.content)

    def test_config_ne_renvoie_jamais_les_secrets(self):
        response = self.client.patch(f'{self.BASE}config/', {'ttn_login': 'societe', 'ttn_password': 'secret!'},
                                     format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertNotIn('secret!', response.content.decode())
        self.assertTrue(response.data['ttn_password_set'])

    def test_televersement_p12(self):
        upload = tempfile.NamedTemporaryFile(suffix='.p12')
        upload.write(PKI.pkcs12('motdepasse'))
        upload.seek(0)
        response = self.client.post(f'{self.BASE}config/certificate/', {'file': upload, 'password': 'motdepasse'},
                                    format='multipart')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIn('Societe Test SARL', response.data['certificate']['subject'])
        self.assertTrue(response.data['warnings'])  # PKI de test : pas une autorité TunTrust
        self.assertNotIn('pkcs12_data', response.data)

    def test_mauvais_mot_de_passe_p12(self):
        upload = tempfile.NamedTemporaryFile(suffix='.p12')
        upload.write(PKI.pkcs12('bon'))
        upload.seek(0)
        response = self.client.post(f'{self.BASE}config/certificate/', {'file': upload, 'password': 'faux'},
                                    format='multipart')
        self.assertEqual(response.status_code, 400)

    def test_apercu_puis_depot(self):
        self.enable_simulation()
        preview = self.client.get(f'{self.BASE}invoices/{self.invoice.pk}/preview/')
        self.assertEqual(preview.status_code, 200, preview.content)
        self.assertTrue(preview.data['ok'])
        response = self.client.post(f'{self.BASE}invoices/{self.invoice.pk}/submit/', {}, format='json')
        self.assertEqual(response.status_code, 400)  # aperçu non confirmé
        response = self.client.post(f'{self.BASE}invoices/{self.invoice.pk}/submit/',
                                    {'document_hash': preview.data['document_hash']}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data['status'], 'pending')
        response = self.client.post(f'{self.BASE}invoices/{self.invoice.pk}/refresh/')
        self.assertEqual(response.data['status'], 'validated')
        doc = response.data['documents'][0]
        download = self.client.get(f'{self.BASE}invoices/{self.invoice.pk}/documents/{doc["id"]}/')
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download['X-Content-SHA256'], doc['sha256'])
        verify = self.client.get(f'{self.BASE}invoices/{self.invoice.pk}/documents/{doc["id"]}/verify/')
        self.assertTrue(verify.data['integrity_ok'])

    def test_facture_d_une_autre_societe_inaccessible(self):
        for suffix in ('', 'preview/'):
            response = self.client.get(f'{self.BASE}invoices/{self.foreign_invoice.pk}/{suffix}')
            self.assertEqual(response.status_code, 404, suffix)
        response = self.client.post(f'{self.BASE}invoices/{self.foreign_invoice.pk}/submit/',
                                    {'document_hash': 'x'}, format='json')
        self.assertEqual(response.status_code, 404)

    def test_lot_ignore_les_factures_des_autres_societes(self):
        self.enable_simulation()
        response = self.client.post(f'{self.BASE}batch-submit/',
                                    {'invoice_ids': [self.foreign_invoice.pk]}, format='json')
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.data['queued'], 0)

    def test_reglage_reserve_aux_administrateurs(self):
        from apps.users.models import User, UserCompanyRole
        user = User.objects.create_user(username='comptable', email='c@example.com', password='pw',
                                        default_company=self.company)
        UserCompanyRole.objects.create(user=user, company=self.company, role='manager', is_active=True,
                                       can_view_financials=True)
        self.client.force_authenticate(user)
        self.assertEqual(self.client.get(f'{self.BASE}config/').status_code, 200)
        self.assertEqual(self.client.patch(f'{self.BASE}config/', {'is_enabled': True},
                                           format='json').status_code, 403)

    def test_fonctionnalite_soumise_a_l_abonnement(self):
        Company.objects.filter(pk=self.company.pk).update(plan='starter')
        from django.core.cache import cache
        cache.clear()
        self.assertEqual(self.client.get(f'{self.BASE}config/').status_code, 403)


# ---------------------------------------------------------------------------
# DigiGo — signature à distance (flux en deux temps)
# ---------------------------------------------------------------------------

import json as _json
import time as _time
from unittest import mock

from cryptography.hazmat.primitives import hashes as _hashes
from cryptography.hazmat.primitives.asymmetric import padding as _padding
from cryptography.hazmat.primitives.asymmetric.utils import Prehashed

from apps.billing.einvoice import digigo, formats
from apps.billing.einvoice.testing import make_certificate

JWT_KEY = __import__('cryptography.hazmat.primitives.asymmetric.rsa', fromlist=['x']).generate_private_key(
    public_exponent=65537, key_size=2048)
JWT_CERT = make_certificate('admin.tunsign (test)', JWT_KEY, PKI.root, PKI.root_key)
JWT_PEM = JWT_CERT.public_bytes(serialization.Encoding.PEM).decode()


def make_jwt(sub, jti='code-123', azp='client-test', exp_in=300, key=JWT_KEY):
    enc = lambda d: base64.urlsafe_b64encode(_json.dumps(d).encode()).rstrip(b'=').decode()  # noqa: E731
    head, body = enc({'alg': 'RS256'}), enc({'sub': sub, 'jti': jti, 'azp': azp, 'iss': 'Digigo',
                                             'exp': int(_time.time()) + exp_in})
    sig = key.sign(f'{head}.{body}'.encode(), _padding.PKCS1v15(), _hashes.SHA256())
    return f'{head}.{body}.{base64.urlsafe_b64encode(sig).rstrip(b"=").decode()}'


class FakeDigigo:
    """Service DigiGo simulé : la clé du porteur signe l'empreinte comme TunTrust."""

    def __init__(self):
        self.digests = None
        self.codes = []

    def certificate_chain(self, credential_id):
        return [PKI.signer, PKI.root]

    def authorize_url(self, credential_id, redirect_uri, digests):
        self.digests = digests
        return f'https://digigo.test/oauth2/authorize?credentialId={credential_id}'

    def token(self, code, redirect_uri):
        self.codes.append(code)
        return 'sad-1'

    def sign_hash(self, credential_id, sad, digests):
        assert digests == self.digests, 'empreinte différente de celle autorisée'
        return [PKI.signer_key.sign(d, _padding.PKCS1v15(), Prehashed(_hashes.SHA256())) for d in digests]


class DigigoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = make_company('Société DigiGo', tax_id='5555555ABM000')
        cls.client_co = make_client(cls.company)
        cls.config = EInvoiceConfig.objects.create(
            company=cls.company, is_enabled=True, environment='test', signer_type='digigo',
            digigo_client_id='client-test', digigo_client_secret='secret', digigo_credential_id='gerant@societe.tn',
            digigo_redirect_uri='https://app.mizan.tn/billing/einvoice/digigo', digigo_jwt_certificate=JWT_PEM)

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.invoice = make_invoice(self.company, self.client_co)
        self.fake = FakeDigigo()
        patcher = mock.patch.object(service, 'digigo_client_for', return_value=self.fake)
        patcher.start()
        self.addCleanup(patcher.stop)

    def start(self):
        prepared = service.prepare(self.invoice)
        with self.assertRaises(service.RemoteAuthorizationRequired) as ctx:
            service.submit(self.invoice.pk, expected_hash=prepared.sha256, revocation=FakeRevocation(PKI))
        return ctx.exception.url

    def test_flux_complet_autorisation_signature_depot(self):
        url = self.start()
        self.assertIn('digigo.test/oauth2/authorize', url)
        self.assertFalse(EInvoiceDocument.objects.filter(invoice=self.invoice).exists())  # rien avant l'accord
        ttn_fake = FakeTTN()
        invoice, outcome = service.complete_remote_signing(
            self.company, None, make_jwt('gerant@societe.tn'), ttn_client=ttn_fake)
        self.assertEqual(outcome, 'submitted')
        self.assertEqual(self.fake.codes, ['code-123'])  # jti échangé contre le sad
        signed = EInvoiceDocument.objects.get(invoice=invoice, kind='signed').content.encode()
        result = xades.verify(signed, trusted_roots=[PKI.root])
        self.assertTrue(result.valid, result.errors)
        self.assertEqual(validate_teif(signed, signed=True).errors, [])
        self.assertIn('DigiGo', EInvoiceEvent.objects.get(invoice=invoice, kind='signed').message)

    def test_jeton_forge_refuse(self):
        self.start()
        other_key = __import__('cryptography.hazmat.primitives.asymmetric.rsa', fromlist=['x']).generate_private_key(
            public_exponent=65537, key_size=2048)
        with self.assertRaisesMessage(service.EInvoiceError, 'invalide'):
            service.complete_remote_signing(self.company, None, make_jwt('gerant@societe.tn', key=other_key))

    def test_jeton_expire_ou_d_un_autre_integrateur(self):
        self.start()
        with self.assertRaisesMessage(service.EInvoiceError, 'expirée'):
            service.complete_remote_signing(self.company, None, make_jwt('gerant@societe.tn', exp_in=-10))
        with self.assertRaisesMessage(service.EInvoiceError, 'autre intégrateur'):
            service.complete_remote_signing(self.company, None, make_jwt('gerant@societe.tn', azp='intrus'))

    def test_sans_session_en_attente(self):
        with self.assertRaisesMessage(service.EInvoiceError, 'Aucune signature DigiGo en attente'):
            service.complete_remote_signing(self.company, None, make_jwt('gerant@societe.tn'))

    def test_facture_modifiee_pendant_l_autorisation(self):
        self.start()
        Invoice.objects.filter(pk=self.invoice.pk).update(notes='Ajout après l’aperçu')
        with self.assertRaisesMessage(service.EInvoiceError, "a changé pendant l'autorisation"):
            service.complete_remote_signing(self.company, None, make_jwt('gerant@societe.tn'), ttn_client=FakeTTN())
        self.assertFalse(EInvoiceDocument.objects.filter(invoice=self.invoice).exists())

    def test_lot_refuse_avec_digigo(self):
        from rest_framework.test import APIClient
        from apps.core.tests.crud_base import make_admin
        client = APIClient()
        client.force_authenticate(make_admin(self.company, 'admin_digigo'))
        client.credentials(HTTP_X_COMPANY_ID=str(self.company.id))
        response = client.post('/api/v1/billing/einvoice/batch-submit/', {'invoice_ids': [self.invoice.pk]},
                               format='json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('cachet serveur', response.data['error'])


class DigigoClientTests(TestCase):
    """Requêtes HTTP conformes à la documentation d'intégration DigiGo (AD/GRC/01 v01.5)."""

    def test_url_d_autorisation(self):
        client = digigo.DigigoClient('694b650c', 'secret')
        url = client.authorize_url('foulen@certification.tn', 'https://app/retour', [b'\x01' * 32])
        self.assertTrue(url.startswith('https://digigo.tuntrust.tn/tunsign-proxy-webapp/oauth2/authorize?'))
        for part in ('responseType=code', 'scope=credential', 'numSignatures=1', 'clientId=694b650c',  # gitleaks:allow
                     'credentialId=foulen%40certification.tn', 'redirectUri=https%3A%2F%2Fapp%2Fretour'):
            self.assertIn(part, url)

    def test_sign_hash_et_certificats(self):
        client = digigo.DigigoClient('694b650c', 'secret')
        responses = {
            'credentials/info': {'certificates': [
                {'encodedCertificate': base64.b64encode(PKI.signer.public_bytes(serialization.Encoding.DER)).decode()},
                {'encodedCertificate': base64.b64encode(PKI.root.public_bytes(serialization.Encoding.DER)).decode()}]},
            'signHash': [{'algorithm': 'RSA_SHA256', 'value': base64.b64encode(b'SIG').decode()}],
            'oauth2/token': {'sad': 'sad-42', 'tokenType': 'SAD', 'expiresIn': 3600},
        }
        calls = []

        def fake_request(method, url, timeout, **kwargs):
            calls.append((method, url, kwargs))
            key = next(k for k in responses if k in url)
            return mock.Mock(status_code=200, json=lambda: responses[key])

        with mock.patch('apps.billing.einvoice.digigo.requests.request', side_effect=fake_request):
            chain = client.certificate_chain('foulen@certification.tn')
            sad = client.token('jti-1', 'https://app/retour')
            values = client.sign_hash('foulen@certification.tn', sad, [b'\x02' * 32])
        self.assertEqual([c.subject for c in chain], [PKI.signer.subject, PKI.root.subject])
        self.assertEqual((sad, values), ('sad-42', [b'SIG']))
        self.assertTrue(calls[0][1].endswith('/services/v1/credentials/info/694b650c/foulen@certification.tn/chain'))
        self.assertTrue(calls[1][1].endswith('/services/v1/oauth2/token/694b650c/authorization_code/secret/jti-1'))
        self.assertTrue(calls[2][1].endswith('/signatures/signHash/694b650c/foulen@certification.tn/sad-42/SHA256/RSA'))
        self.assertEqual(calls[2][2]['json'], [base64.b64encode(b'\x02' * 32).decode()])


# ---------------------------------------------------------------------------
# B6 — CAdES, ASiC-S, PAdES
# ---------------------------------------------------------------------------

class FormatsTests(TestCase):
    DATA = 'Contrat de maintenance annuel — Société Test'.encode()

    def test_cades_b_et_t(self):
        for level in ('B', 'T'):
            p7s = formats.sign_cades(self.DATA, PKI.signer_obj(), level, FakeTSA(PKI))
            result = formats.verify_cades(self.DATA, p7s, [PKI.root])
            self.assertTrue(result.valid, result.errors)
            self.assertEqual(result.level, level)
        self.assertFalse(formats.verify_cades(self.DATA + b'!', p7s, [PKI.root]).valid)

    def test_cades_verifie_par_openssl(self):
        """Vérificateur tiers : OpenSSL doit valider notre CMS détaché."""
        if not shutil.which('openssl'):
            self.skipTest('openssl absent')
        with tempfile.TemporaryDirectory() as tmp:
            data, sig, root = Path(tmp) / 'doc.txt', Path(tmp) / 'doc.p7s', Path(tmp) / 'root.pem'
            data.write_bytes(self.DATA)
            sig.write_bytes(formats.sign_cades(self.DATA, PKI.signer_obj(), 'B'))
            root.write_bytes(PKI.root.public_bytes(serialization.Encoding.PEM))
            proc = subprocess.run(  # nosec B603 B607 - outil de test, arguments fixes
                ['openssl', 'cms', '-verify', '-binary', '-inform', 'DER', '-in', str(sig), '-content', str(data),
                 '-CAfile', str(root), '-purpose', 'any', '-out', '/dev/null'],
                capture_output=True, text=True, timeout=60)
            self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_asic_s(self):
        container = formats.sign_asic_s('contrat.txt', self.DATA, PKI.signer_obj())
        import zipfile as _zip
        archive = _zip.ZipFile(__import__('io').BytesIO(container))
        self.assertEqual(archive.namelist()[0], 'mimetype')
        self.assertEqual(archive.getinfo('mimetype').compress_type, _zip.ZIP_STORED)
        result = formats.verify_asic_s(container, [PKI.root])
        self.assertTrue(result.valid, result.errors)
        self.assertEqual(result.document_name, 'contrat.txt')

    def test_pades_tous_niveaux_sur_le_pdf_de_facture(self):
        company = make_company('PAdES', tax_id='6666666ABM000')
        config = EInvoiceConfig.objects.create(company=company, is_enabled=True, environment='test')
        service.install_pkcs12(config, PKI.pkcs12('pw'), 'pw')
        invoice = make_invoice(company, make_client(company))
        for level in ('B', 'T', 'LT', 'LTA'):
            config.signature_level = level
            config.save()
            pdf, filename = service.signed_invoice_pdf(invoice, tsa=FakeTSA(PKI), revocation=FakeRevocation(PKI),
                                                       trusted_roots=[PKI.root])
            self.assertTrue(filename.endswith('_signe.pdf'))
            result = formats.verify_pades(pdf, [PKI.root])
            self.assertTrue(result.valid, (level, result.errors))
            self.assertEqual(result.level, level)
        self.assertEqual(EInvoiceEvent.objects.filter(invoice=invoice, kind='pdf_signed').count(), 4)
        tampered = pdf.replace(b'/Reason', b'/Reasoo', 1)
        self.assertFalse(formats.verify_pades(tampered, [PKI.root]).valid)

    def test_detection_automatique_du_format(self):
        company = make_company('Vérif', tax_id='6666667ABM000')
        EInvoiceConfig.objects.create(company=company, is_enabled=True)
        container = formats.sign_asic_s('a.txt', self.DATA, PKI.signer_obj())
        with mock.patch('apps.billing.einvoice.xades.load_trusted_roots', return_value=[PKI.root]):
            self.assertEqual(service.verify_any(company, 'a.asics', container)['format'], 'ASiC-S')
            p7s = formats.sign_cades(self.DATA, PKI.signer_obj())
            self.assertTrue(service.verify_any(company, 'a.txt', self.DATA, p7s)['valid'])
        self.assertTrue(EInvoiceEvent.objects.filter(company=company, kind='document_verified').exists())


class FormatsAPITests(CompanyAPITestCase):
    BASE = '/api/v1/billing/einvoice/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        Company.objects.filter(pk=cls.company.pk).update(plan='professional', tax_id='1234567ABM000')
        cls.company.refresh_from_db()
        cls.config = EInvoiceConfig.objects.create(company=cls.company, is_enabled=True, environment='simulation')
        service.install_pkcs12(cls.config, PKI.pkcs12('pw'), 'pw')
        cls.invoice = make_invoice(cls.company, make_client(cls.company))

    def upload(self, name, content):
        from django.core.files.uploadedfile import SimpleUploadedFile
        return SimpleUploadedFile(name, content)

    def test_signer_puis_verifier_un_document(self):
        response = self.client.post(f'{self.BASE}documents/sign/', {
            'file': self.upload('contrat.pdf.txt', b'contenu'), 'format': 'asic'}, format='multipart')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response['Content-Type'], 'application/vnd.etsi.asic-s+zip')
        with mock.patch('apps.billing.einvoice.xades.load_trusted_roots', return_value=[PKI.root]):
            verify = self.client.post(f'{self.BASE}documents/verify/', {
                'file': self.upload('contrat.asics', response.content)}, format='multipart')
        self.assertEqual(verify.status_code, 200, verify.content)
        self.assertTrue(verify.data['valid'], verify.data)

    def test_pdf_signe_de_la_facture(self):
        response = self.client.get(f'{self.BASE}invoices/{self.invoice.pk}/signed-pdf/')
        self.assertEqual(response.status_code, 200, response.content[:300])
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertIn(b'/ByteRange', response.content)


class ResetDatabaseGuardTests(TestCase):
    def setUp(self):
        from apps.core.tests.crud_base import make_admin
        self.company = make_company('Archive', tax_id='8888888ABM000')
        make_admin(self.company, 'admin@exemple.tn')
        self.invoice = make_invoice(self.company, make_client(self.company))

    def test_remise_a_zero_refusee_si_archive_legale(self):
        from django.core.management import CommandError, call_command
        EInvoiceConfig.objects.create(company=self.company, is_enabled=True, environment='production')
        EInvoiceDocument.objects.create(company=self.company, invoice=self.invoice, kind='signed', content='<TEIF/>')
        with self.assertRaisesMessage(CommandError, 'conservation légale'):
            call_command('reset_database', '--confirm', '--keep-user', 'admin@exemple.tn')
        self.assertTrue(Invoice.objects.filter(pk=self.invoice.pk).exists())

    def test_documents_de_simulation_purges(self):
        import io as _io
        from django.core.management import call_command
        # Facture brouillon : une facture numérotée est protégée par apps/core/retention.py,
        # indépendamment de la facture électronique.
        Invoice.objects.filter(pk=self.invoice.pk).update(status='draft', invoice_number=None)
        EInvoiceConfig.objects.create(company=self.company, is_enabled=True, environment='simulation')
        doc = EInvoiceDocument.objects.create(company=self.company, invoice=self.invoice, kind='signed',
                                              content='<TEIF/>')
        self.assertEqual(doc.environment, 'simulation')
        service.log_event(self.invoice, 'signed', 'test', document=doc)
        call_command('reset_database', '--confirm', '--keep-user', 'admin@exemple.tn', stdout=_io.StringIO())
        self.assertFalse(EInvoiceDocument._base_manager.exists())
        self.assertFalse(Invoice.objects.filter(pk=self.invoice.pk).exists())


class ArchiveExportTests(TestCase):
    def test_export_puis_verification_hors_base(self):
        import io as _io
        import zipfile as _zip
        from django.core.management import CommandError, call_command
        company = make_company('Export', tax_id='9999999ABM000')
        invoice = make_invoice(company, make_client(company))
        signed = xades.sign(generate_teif_bytes(invoice), PKI.signer_obj())
        EInvoiceDocument.objects.create(company=company, invoice=invoice, kind='signed', content=signed.decode())
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / 'archive.zip')
            call_command('export_einvoice_archive', '-o', path, stdout=_io.StringIO())
            with mock.patch('apps.billing.einvoice.xades.load_trusted_roots', return_value=[PKI.root]):
                call_command('export_einvoice_archive', '--verify', path, stdout=_io.StringIO())
            # Une archive altérée est détectée.
            with _zip.ZipFile(path) as src:
                items = {n: src.read(n) for n in src.namelist()}
            name = next(n for n in items if n.endswith('.xml'))
            items[name] = items[name].replace(b'Prestation 1', b'Prestation X')
            altered = str(Path(tmp) / 'altered.zip')
            with _zip.ZipFile(altered, 'w') as dst:
                for n, data in items.items():
                    dst.writestr(n, data)
            with self.assertRaises(CommandError):
                call_command('export_einvoice_archive', '--verify', altered, stdout=_io.StringIO(),
                             stderr=_io.StringIO())
