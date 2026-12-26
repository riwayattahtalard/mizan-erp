# backend/apps/accounting/tests/test_coherence_modules.py
"""
Cohérence entre les modules de gestion et le grand livre.

Chaque test de ce fichier couvre une divergence constatée à l'audit comptable :
un chiffre que deux modules donnaient différemment, ou un flux métier qui
n'arrivait pas jusqu'à l'écriture. Ce sont des erreurs restées invisibles
longtemps précisément parce qu'aucun test ne comparait les deux sources — d'où
ce fichier, qui les compare.
"""
from datetime import date
from decimal import Decimal

from django.test import TestCase

from apps.accounting.chart_of_accounts import TUNISIAN_CHART, class_of, is_reconcile
from apps.accounting.models import JournalEntry, LedgerAccount
from apps.accounting.services import fec, posting, reports
from apps.articles.models import Article, Category
from apps.billing.models import Invoice, InvoiceItem, Payment
from apps.companies.models import Company
from apps.contacts.models import Contact
from apps.core.models import Currency
from apps.core.money import get_tnd_currency

ZERO = Decimal('0.000')


def seed_accounts(company):
    for code, name, statement in TUNISIAN_CHART:
        LedgerAccount.objects.get_or_create(
            company=company, code=code,
            defaults={'name': name, 'statement': statement, 'account_class': class_of(code),
                      'reconcile': is_reconcile(code)},
        )


class BaseComptaTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            name='COHERENCE', legal_name='COHERENCE SARL',
            registration_number='RC-COH', tax_id='TAX-COH',
        )
        seed_accounts(cls.company)
        cls.tnd = get_tnd_currency()
        cls.client_ = Contact.objects.create(company=cls.company, name='Client Cohérent')

    def facture(self, ht=Decimal('1000.000'), taux=Decimal('0.19'), timbre=Decimal('1.000'),
                jour=date(2026, 4, 10), type_document='invoice', origine=None,
                article=None, devise=None, cours=Decimal('1')):
        invoice = Invoice.objects.create(
            company=self.company, contact=self.client_, currency=devise or self.tnd,
            exchange_rate=cours, document_type=type_document, reversed_invoice=origine,
            invoice_date=jour, due_date=jour, status='open', stamp_duty=timbre,
        )
        InvoiceItem.objects.create(
            invoice=invoice, article=article, description='Ligne', quantity=1,
            unit_price=ht, tax_rate=taux,
        )
        return Invoice.objects.get(pk=invoice.pk)


class AvoirsDansLesEtatsTests(BaseComptaTestCase):
    """
    Un avoir vient en diminution, jamais en addition.

    C'était l'erreur la plus coûteuse : les états issus des factures ne
    filtraient que les brouillons et les annulées, si bien qu'une facture
    soldée par son avoir affichait deux fois son chiffre d'affaires et deux
    fois sa TVA. La déclaration partait fausse dans le sens qui coûte cher.
    """

    def test_une_facture_annulee_par_avoir_ne_laisse_ni_ca_ni_tva(self):
        facture = self.facture()
        self.facture(type_document='credit_note', timbre=ZERO, origine=facture)

        declaration = reports.vat_declaration(self.company, 2026, 4)
        self.assertEqual(declaration['vat_collected'], ZERO)

        mois = reports.revenue_by_month(self.company, 2026)
        avril = next(m for m in mois['months'] if m['month'] == 4)
        self.assertEqual(avril['ht'], ZERO)

        par_client = reports.revenue_by_partner(
            self.company, date(2026, 1, 1), date(2026, 12, 31))
        self.assertEqual(par_client['totals']['ht'], ZERO)

    def test_le_journal_des_ventes_porte_l_avoir_en_negatif(self):
        facture = self.facture()
        self.facture(type_document='credit_note', timbre=ZERO, origine=facture)

        journal = reports.sales_journal(
            self.company, date(2026, 1, 1), date(2026, 12, 31))
        self.assertEqual(journal['totals']['ht'], ZERO)
        avoir = next(r for r in journal['rows'] if r['document_type'] == 'credit_note')
        self.assertEqual(avoir['ht'], Decimal('-1000.000'))

    def test_un_avoir_n_est_pas_une_creance_a_recouvrer(self):
        facture = self.facture()
        self.facture(type_document='credit_note', timbre=ZERO, origine=facture)

        encours = reports.unpaid_invoices(self.company)
        # La facture est soldée par l'avoir, et l'avoir ne se réclame à personne.
        self.assertEqual(encours['totals']['remaining'], ZERO)


class DeclarationTvaDepuisLeGrandLivreTests(BaseComptaTestCase):
    """
    La déclaration se lit sur les comptes de taxe, pas sur les factures.

    C'est la seule source qui voit tout : les ventes sur facture, les avoirs et
    la recette du comptoir — dont les tickets ne sont pas des factures et
    échappaient entièrement à la déclaration.
    """

    def test_la_tva_declaree_est_celle_du_compte_4367(self):
        self.facture(ht=Decimal('1000.000'))
        declaration = reports.vat_declaration(self.company, 2026, 4)
        self.assertEqual(declaration['source'], 'grand livre')
        self.assertEqual(declaration['vat_collected'], Decimal('190.000'))
        self.assertTrue(declaration['controle']['is_coherent'])

    def test_le_timbre_declare_est_celui_du_compte_de_l_etat(self):
        self.facture()
        declaration = reports.vat_declaration(self.company, 2026, 4)
        self.assertEqual(declaration['stamp_duty'], Decimal('1.000'))

    def test_une_facture_non_comptabilisee_est_signalee_et_non_absorbee(self):
        facture = self.facture()
        JournalEntry.objects.filter(source_invoice=facture).delete()

        declaration = reports.vat_declaration(self.company, 2026, 4)
        self.assertEqual(declaration['vat_collected'], ZERO)
        self.assertFalse(declaration['controle']['is_coherent'])
        self.assertEqual(declaration['controle']['ecart'], Decimal('-190.000'))


class FodecDansLAssietteTvaTests(BaseComptaTestCase):
    """Le FODEC est compris dans la base d'imposition à la TVA."""

    def test_la_tva_porte_sur_le_ht_augmente_du_fodec(self):
        invoice = Invoice.objects.create(
            company=self.company, contact=self.client_, currency=self.tnd,
            invoice_date=date(2026, 4, 10), due_date=date(2026, 4, 10), status='open',
        )
        InvoiceItem.objects.create(
            invoice=invoice, description='Produit soumis au FODEC', quantity=1,
            unit_price=Decimal('1000.000'), tax_rate=Decimal('0.19'),
            apply_fodec=True, fodec_rate=Decimal('0.01'),
        )
        invoice = Invoice.objects.get(pk=invoice.pk)

        self.assertEqual(invoice.fodec_amount, Decimal('10.000'))
        # 19 % de 1 010, et non de 1 000.
        self.assertEqual(invoice.total_tax, Decimal('191.900'))
        self.assertEqual(invoice.total_amount, Decimal('1202.900'))


class VentilationDesProduitsTests(BaseComptaTestCase):
    """
    Le chiffre d'affaires se ventile par nature, et suit le paramétrage.

    Tout partait en 707 « Ventes de marchandises », y compris chez une
    entreprise qui ne vend que des services — et les comptes portés par les
    catégories du catalogue n'étaient lus par personne.
    """

    def _article(self, type_article, compte=None):
        categorie = None
        if compte is not None:
            categorie = Category.objects.create(
                company=self.company, name=f'Cat {compte}',
                income_account=LedgerAccount.objects.get(company=self.company, code=compte))
        return Article.objects.create(
            company=self.company, name=f'Article {type_article}',
            article_type=type_article, category=categorie)

    def test_une_prestation_va_en_706_une_marchandise_en_707(self):
        service = self.facture(article=self._article('service'), jour=date(2026, 4, 1))
        marchandise = self.facture(article=self._article('stockable_product'),
                                   jour=date(2026, 4, 2))

        codes_service = {l.account.code for l
                         in JournalEntry.objects.get(source_invoice=service).lines.all()}
        codes_marchandise = {l.account.code for l
                             in JournalEntry.objects.get(source_invoice=marchandise).lines.all()}
        self.assertIn('706', codes_service)
        self.assertIn('707', codes_marchandise)

    def test_le_compte_de_la_categorie_l_emporte(self):
        article = self._article('stockable_product', compte='75')
        facture = self.facture(article=article)

        entry = JournalEntry.objects.get(source_invoice=facture)
        credits = {l.account.code: l.credit for l in entry.lines.all()}
        self.assertEqual(credits['75'], Decimal('1000.000'))
        self.assertNotIn('707', credits)

    def test_la_ventilation_reste_equilibree_avec_plusieurs_natures(self):
        facture = self.facture(article=self._article('service'))
        InvoiceItem.objects.create(
            invoice=facture, article=self._article('stockable_product'),
            description='Marchandise', quantity=3,
            unit_price=Decimal('33.333'), tax_rate=Decimal('0.19'),
        )
        entry = JournalEntry.objects.get(source_invoice=Invoice.objects.get(pk=facture.pk))
        self.assertTrue(entry.is_balanced)
        credits = {l.account.code: l.credit for l in entry.lines.all()}
        self.assertEqual(credits['706'] + credits['707'],
                         Invoice.objects.get(pk=facture.pk).subtotal_ht)


class DeviseEtrangereTests(BaseComptaTestCase):
    """Le grand livre est tenu en dinars : une devise se convertit ou s'arrête."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.euro, _ = Currency.objects.get_or_create(
            code='EUR', defaults={'name': 'Euro', 'symbol': '€'})

    def test_une_facture_en_devise_est_portee_au_journal_en_dinars(self):
        facture = self.facture(ht=Decimal('1000.000'), timbre=ZERO,
                               devise=self.euro, cours=Decimal('3.400000'))
        entry = JournalEntry.objects.get(source_invoice=facture)
        credits = {l.account.code: l.credit for l in entry.lines.all()}
        self.assertEqual(credits['706'], Decimal('3400.000'))
        self.assertTrue(entry.is_balanced)

    def test_une_devise_sans_cours_n_est_pas_comptabilisee_au_pair(self):
        facture = self.facture(devise=self.euro, cours=Decimal('1'))
        with self.assertRaises(posting.ForeignCurrencyError):
            posting.post_invoice(facture, repost=True)

    def test_le_chiffre_d_affaires_est_agrege_en_dinars(self):
        self.facture(ht=Decimal('1000.000'), timbre=ZERO, jour=date(2026, 4, 1))
        self.facture(ht=Decimal('1000.000'), timbre=ZERO, jour=date(2026, 4, 2),
                     devise=self.euro, cours=Decimal('3.400000'))

        mois = reports.revenue_by_month(self.company, 2026)
        avril = next(m for m in mois['months'] if m['month'] == 4)
        self.assertEqual(avril['ht'], Decimal('4400.000'))


class FecTests(BaseComptaTestCase):
    """Le FEC compte en millimes, pas en centimes."""

    def test_les_montants_gardent_leurs_trois_decimales(self):
        self.facture(ht=Decimal('1000.500'), timbre=ZERO)
        lignes = fec.build_rows(self.company, date(2026, 1, 1), date(2026, 12, 31))
        montants = [l['Debit'] for l in lignes] + [l['Credit'] for l in lignes]
        self.assertTrue(all(m.count(',') == 1 and len(m.split(',')[1]) == 3
                            for m in montants))
        self.assertIn('1000,500', montants)

    def test_le_fichier_reste_equilibre_au_millime(self):
        self.facture(ht=Decimal('333.333'), timbre=ZERO)
        lignes = fec.build_rows(self.company, date(2026, 1, 1), date(2026, 12, 31))

        def somme(colonne):
            return sum(Decimal(l[colonne].replace(',', '.')) for l in lignes)

        self.assertEqual(somme('Debit'), somme('Credit'))


class NumerotationDesPiecesTests(BaseComptaTestCase):
    """Deux écritures ne partagent jamais un numéro de pièce."""

    def test_un_numero_deja_pris_fait_passer_au_suivant(self):
        self.facture(jour=date(2026, 4, 1))
        # Un numéro attribué hors séquence ne doit pas bloquer la suivante.
        posting.create_entry(self.company, 'VT', date(2026, 4, 2),
                             label='Écriture concurrente')
        entry = posting.create_entry(self.company, 'VT', date(2026, 4, 3),
                                     label='Écriture suivante')
        self.assertEqual(entry.entry_number, 'VT-2026-0003')
        self.assertEqual(
            JournalEntry.objects.filter(company=self.company, journal='VT').count(), 3)


class TimbreSurFactureDAchatTests(BaseComptaTestCase):
    """Le timbre supporté sur une facture reçue est une charge, pas un oubli."""

    def test_le_timbre_entre_dans_le_ttc_du_et_part_en_charge(self):
        from apps.purchasing.models import PurchaseInvoice, PurchaseInvoiceItem

        fournisseur = Contact.objects.create(
            company=self.company, name='Fournisseur', is_supplier=True)
        facture = PurchaseInvoice.objects.create(
            company=self.company, supplier=fournisseur, invoice_number='FA-9',
            invoice_date=date(2026, 4, 15), stamp_duty=Decimal('1.000'))
        PurchaseInvoiceItem.objects.create(
            purchase_invoice=facture, description='Fournitures', quantity=1,
            unit_cost=Decimal('100.000'), tax_rate=Decimal('0.19'))
        facture = PurchaseInvoice.objects.get(pk=facture.pk)

        self.assertEqual(facture.total_amount, Decimal('120.000'))
        entry = JournalEntry.objects.get(source_purchase_invoice=facture)
        self.assertTrue(entry.is_balanced)
        codes = {l.account.code: (l.debit, l.credit) for l in entry.lines.all()}
        # Le timbre est une charge d'impôts et taxes, jamais de la TVA récupérable.
        self.assertEqual(codes['63'][0], Decimal('1.000'))
        self.assertEqual(codes['4366'][0], Decimal('19.000'))
        self.assertEqual(codes['401'][1], Decimal('120.000'))


class RapprochementDesDecaissementsTests(BaseComptaTestCase):
    """Le relevé se solde des deux côtés, pas seulement des encaissements."""

    def _releve(self, montant, jour=date(2026, 4, 20)):
        from apps.accounting.models import BankStatement, BankStatementLine

        releve = BankStatement.objects.create(company=self.company, label='Relevé test')
        return releve, BankStatementLine.objects.create(
            statement=releve, date=jour, label='Opération', amount=montant)

    def test_un_debit_se_rapproche_du_reglement_fournisseur(self):
        from apps.accounting.services import bank_reconciliation as reco
        from apps.purchasing.models import PurchaseInvoice, PurchaseInvoiceItem, SupplierPayment

        fournisseur = Contact.objects.create(
            company=self.company, name='Fournisseur', is_supplier=True)
        achat = PurchaseInvoice.objects.create(
            company=self.company, supplier=fournisseur, invoice_number='FA-10',
            invoice_date=date(2026, 4, 15))
        PurchaseInvoiceItem.objects.create(
            purchase_invoice=achat, description='Achat', quantity=1,
            unit_cost=Decimal('1000.000'), tax_rate=Decimal('0'))
        reglement = SupplierPayment.objects.create(
            company=self.company, purchase_invoice=achat, supplier=fournisseur,
            amount=Decimal('1000.000'), payment_date=date(2026, 4, 20),
            payment_method='bank_transfer')

        releve, ligne = self._releve(Decimal('-1000.000'))
        self.assertEqual(reco.auto_match(releve), 1)
        ligne.refresh_from_db()
        self.assertEqual(ligne.status, 'matched')
        self.assertEqual(ligne.matched_supplier_payment_id, reglement.pk)
        self.assertEqual(ligne.matched_document, reglement)

    def test_le_rapprochement_porte_sur_le_net_verse_et_non_le_brut(self):
        """Avec une retenue à la source, la banque ne voit sortir que le net."""
        from apps.accounting.services import bank_reconciliation as reco
        from apps.purchasing.models import PurchaseInvoice, PurchaseInvoiceItem, SupplierPayment

        fournisseur = Contact.objects.create(
            company=self.company, name='Consultant', is_supplier=True)
        achat = PurchaseInvoice.objects.create(
            company=self.company, supplier=fournisseur, invoice_number='FA-11',
            invoice_date=date(2026, 4, 15))
        PurchaseInvoiceItem.objects.create(
            purchase_invoice=achat, description='Honoraires', quantity=1,
            unit_cost=Decimal('1000.000'), tax_rate=Decimal('0'))
        SupplierPayment.objects.create(
            company=self.company, purchase_invoice=achat, supplier=fournisseur,
            amount=Decimal('1000.000'), withholding_rate=Decimal('10'),
            payment_date=date(2026, 4, 20), payment_method='bank_transfer')

        releve, ligne = self._releve(Decimal('-900.000'))
        self.assertEqual(reco.auto_match(releve), 1)
        ligne.refresh_from_db()
        self.assertEqual(ligne.status, 'matched')

    def test_un_credit_reste_du_cote_des_encaissements(self):
        from apps.accounting.services import bank_reconciliation as reco

        facture = self.facture(timbre=ZERO)
        Payment.objects.create(
            company=self.company, invoice=facture, contact=self.client_,
            currency=self.tnd, amount=Decimal('1190.000'), payment_method='bank_transfer',
            status='completed', payment_date=date(2026, 4, 20))

        releve, ligne = self._releve(Decimal('1190.000'))
        self.assertEqual(reco.auto_match(releve), 1)
        ligne.refresh_from_db()
        self.assertIsNotNone(ligne.matched_payment_id)
        self.assertIsNone(ligne.matched_supplier_payment_id)


class ReglementEtDeclarationMensuelleTests(BaseComptaTestCase):
    """La déclaration mensuelle voit les deux volets de la retenue à la source."""

    def test_la_retenue_sur_salaires_entre_dans_le_total_a_payer(self):
        from apps.hr.models import Employee, PayrollPeriod, Payslip

        self.facture(timbre=ZERO)
        employe = Employee.objects.create(
            company=self.company, matricule='E-001',
            first_name='Salarié', last_name='Test', hire_date=date(2026, 1, 1))
        periode = PayrollPeriod.objects.create(company=self.company, year=2026, month=4)
        Payslip.objects.create(
            company=self.company, period=periode, employee=employe,
            gross_salary=Decimal('2000.000'), employee_contributions=Decimal('183.600'),
            employer_contributions=Decimal('400.000'), income_tax=Decimal('150.000'),
            net_salary=Decimal('1666.400'))

        declaration = reports.monthly_tax_declaration(self.company, 2026, 4)
        self.assertEqual(declaration['withholding_detail']['salaires'], Decimal('150.000'))
        self.assertEqual(declaration['withholding_operee'], Decimal('150.000'))
        self.assertEqual(declaration['cnss']['total'], Decimal('583.600'))


class EtatParMoisDetailTests(BaseComptaTestCase):
    """Le détail facture par facture reprend les colonnes du rapport mensuel
    d'Odoo et retombe exactement sur la synthèse du mois."""

    def test_colonnes_et_totaux_du_detail(self):
        self.client_.customer_code = '411100011'
        self.client_.save(update_fields=['customer_code'])
        facture = self.facture(ht=Decimal('300.000'))
        self.facture(ht=Decimal('500.000'), jour=date(2026, 5, 3))  # autre mois

        etat = reports.revenue_by_month(self.company, 2026, 4)
        self.assertEqual(etat['month'], 4)
        self.assertEqual(len(etat['invoices']), 1)
        ligne = etat['invoices'][0]
        self.assertEqual(ligne['number'], facture.invoice_number)
        self.assertEqual(ligne['account'], '411100011')
        self.assertEqual(ligne['partner'], 'Client Cohérent')
        self.assertEqual(ligne['ht'], Decimal('300.000'))
        self.assertEqual(ligne['tva'], Decimal('57.000'))
        self.assertEqual(ligne['stamp'], Decimal('1.000'))
        self.assertEqual(ligne['ttc'], Decimal('358.000'))
        self.assertEqual(ligne['ht'] + ligne['tva'] + ligne['stamp'], ligne['ttc'])

        avril = next(m for m in etat['months'] if m['month'] == 4)
        self.assertEqual(etat['invoice_totals']['ht'], avril['ht'])
        self.assertEqual(etat['invoice_totals']['ttc'], avril['ttc'])

        # Sans mois : le détail couvre toute l'année.
        annee = reports.revenue_by_month(self.company, 2026)
        self.assertEqual(len(annee['invoices']), 2)

    def test_avoir_en_negatif_dans_le_detail(self):
        facture = self.facture()
        self.facture(type_document='credit_note', timbre=ZERO, origine=facture)
        etat = reports.revenue_by_month(self.company, 2026, 4)
        self.assertEqual(etat['invoice_totals']['ht'], ZERO)
        self.assertEqual(sorted(l['ht'] for l in etat['invoices']),
                         [Decimal('-1000.000'), Decimal('1000.000')])

    def test_export_reprend_les_colonnes_odoo(self):
        from apps.accounting.services import export
        self.facture(ht=Decimal('300.000'))
        titre, tables = export.build_tables('rev_month', reports.revenue_by_month(self.company, 2026, 4))
        self.assertIn('avril 2026', titre)
        self.assertEqual(len(tables), 1)
        self.assertEqual(tables[0]['columns'], [
            'Numéro facture', 'Compte client', 'Client', 'Date facture', 'Montant HT',
            'Montant remise', 'Montant après remise', 'TVA', 'Timbre', 'Montant TTC'])
        self.assertEqual(tables[0]['rows'][-1][0], 'TOTAL (1 factures)')
        self.assertIsNotNone(export.to_xlsx(titre, tables))
