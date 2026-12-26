# backend/apps/accounting/tests/test_isolation_societes.py
"""
Étanchéité entre sociétés sur tous les calculs.

Chaque société tient sa comptabilité, son stock et ses numérotations pour elle
seule. C'est la garantie la plus coûteuse à perdre : une fuite ne se voit pas à
l'écran — les totaux restent plausibles — et se découvre au moment où un client
lit le chiffre d'affaires d'un autre dans sa propre déclaration.

Le montage est volontairement piégeux : **deux sociétés, les mêmes montants,
les mêmes dates, les mêmes noms de tiers**. Si un filtre de société manquait
quelque part, les totaux doubleraient au lieu de rester à leur valeur.
"""
from datetime import date
from decimal import Decimal

from django.test import TestCase

from apps.accounting.chart_of_accounts import TUNISIAN_CHART, class_of, is_reconcile
from apps.accounting.models import JournalEntry, LedgerAccount
from apps.accounting.services import reports, stock_valuation
from apps.articles.models import Article
from apps.billing.models import Invoice, InvoiceItem, Payment
from apps.companies.models import Company
from apps.contacts.models import Contact
from apps.core.money import get_tnd_currency
from apps.inventory.models import StockMove, Warehouse
from apps.purchasing.models import PurchaseInvoice, PurchaseInvoiceItem

ZERO = Decimal('0.000')
JOUR = date(2026, 6, 15)


class Societe:
    """Une société complète : plan comptable, dépôt, tiers, et son activité."""

    def __init__(self, nom):
        self.company = Company.objects.create(
            name=nom, legal_name=f'{nom} SARL',
            registration_number=f'RC-{nom}', tax_id=f'TAX-{nom}')
        for code, label, statement in TUNISIAN_CHART:
            LedgerAccount.objects.get_or_create(
                company=self.company, code=code,
                defaults={'name': label, 'statement': statement,
                          'account_class': class_of(code), 'reconcile': is_reconcile(code)})
        self.depot = Warehouse.objects.create(company=self.company, name='Dépôt')
        # Noms de tiers identiques d'une société à l'autre : un rapprochement
        # par libellé plutôt que par société se ferait prendre ici.
        self.client = Contact.objects.create(company=self.company, name='Client Commun')
        self.fournisseur = Contact.objects.create(
            company=self.company, name='Fournisseur Commun', is_supplier=True)
        self.article = Article.objects.create(
            company=self.company, name='Marchandise', article_type='stockable_product',
            sale_price=Decimal('20.000'), cost=Decimal('10.000'))

    def facturer(self, ht=Decimal('1000.000'), jour=JOUR, quantite=1):
        facture = Invoice.objects.create(
            company=self.company, contact=self.client, currency=get_tnd_currency(),
            invoice_date=jour, due_date=jour, status='open', stamp_duty=Decimal('1.000'))
        InvoiceItem.objects.create(
            invoice=facture, article=self.article, description='Vente',
            quantity=quantite, unit_price=ht, tax_rate=Decimal('0.19'))
        return Invoice.objects.get(pk=facture.pk)

    def acheter(self, quantite=10, cout=Decimal('10.000'), jour=JOUR):
        achat = PurchaseInvoice.objects.create(
            company=self.company, supplier=self.fournisseur,
            invoice_number='FA-001', invoice_date=jour)
        PurchaseInvoiceItem.objects.create(
            purchase_invoice=achat, article=self.article, description='Achat',
            quantity=quantite, unit_cost=cout, tax_rate=Decimal('0.19'))
        return PurchaseInvoice.objects.get(pk=achat.pk)

    def encaisser(self, facture, montant, jour=JOUR):
        return Payment.objects.create(
            company=self.company, invoice=facture, contact=self.client,
            currency=get_tnd_currency(), amount=montant, payment_method='bank_transfer',
            status='completed', payment_date=jour)


class IsolationDesCalculsTests(TestCase):
    """Deux sociétés, activité rigoureusement identique, résultats séparés."""

    @classmethod
    def setUpTestData(cls):
        cls.a = Societe('ALPHA')
        cls.b = Societe('BETA')
        for societe in (cls.a, cls.b):
            societe.acheter(quantite=10)
            societe.facture = societe.facturer()
            societe.encaisser(societe.facture, Decimal('500.000'))

    # -- comptabilité ------------------------------------------------------ #

    def test_la_declaration_de_tva_ne_voit_que_sa_societe(self):
        for societe in (self.a, self.b):
            declaration = reports.vat_declaration(societe.company, 2026, 6)
            self.assertEqual(declaration['vat_collected'], Decimal('190.000'))
            self.assertEqual(declaration['invoice_count'], 1)
            self.assertTrue(declaration['controle']['is_coherent'])

    def test_le_chiffre_d_affaires_ne_cumule_pas_les_societes(self):
        for societe in (self.a, self.b):
            mois = reports.revenue_by_month(societe.company, 2026)
            juin = next(m for m in mois['months'] if m['month'] == 6)
            self.assertEqual(juin['ht'], Decimal('1000.000'))

            par_client = reports.revenue_by_partner(
                societe.company, date(2026, 1, 1), date(2026, 12, 31))
            self.assertEqual(par_client['totals']['ht'], Decimal('1000.000'))
            self.assertEqual(len(par_client['rows']), 1)

    def test_le_journal_des_ventes_ne_liste_que_ses_factures(self):
        for societe in (self.a, self.b):
            journal = reports.sales_journal(
                societe.company, date(2026, 1, 1), date(2026, 12, 31))
            self.assertEqual(len(journal['rows']), 1)
            self.assertEqual(journal['totals']['ttc'], Decimal('1191.000'))

    def test_la_balance_et_le_grand_livre_restent_cloisonnes(self):
        for societe in (self.a, self.b):
            balance = reports.trial_balance(
                societe.company, date(2026, 1, 1), date(2026, 12, 31))
            self.assertTrue(balance['totals']['is_balanced'])
            soldes = {r['code']: r for r in balance['rows']}
            self.assertEqual(soldes['707']['credit'], Decimal('1000.000'))
            self.assertEqual(soldes['532']['debit'], Decimal('500.000'))

    def test_l_encours_client_ne_melange_pas_les_societes(self):
        for societe in (self.a, self.b):
            encours = reports.unpaid_invoices(societe.company)
            self.assertEqual(encours['totals']['count'], 1)
            self.assertEqual(encours['totals']['remaining'], Decimal('691.000'))

    def test_la_balance_agee_ne_voit_que_ses_tiers(self):
        """
        Elle couvre les deux collectifs — clients (41x) et fournisseurs (40x) —
        mais uniquement ceux de la société. Les tiers portent volontairement le
        même nom d'une société à l'autre : c'est l'identifiant qui doit trancher.
        """
        for societe in (self.a, self.b):
            agee = reports.aged_balance(societe.company, date(2026, 12, 31))
            attendus = {societe.client.id, societe.fournisseur.id}
            partenaires = {r['partner_id'] for r in agee['rows']}
            self.assertEqual(partenaires, attendus)

    # -- stock -------------------------------------------------------------- #

    def test_le_stock_d_une_societe_ne_valorise_pas_celui_de_l_autre(self):
        for societe in (self.a, self.b):
            valorisation = stock_valuation.stock_value(societe.company, date(2026, 12, 31))
            self.assertEqual(valorisation['total'], Decimal('90.000'))   # 10 achetés - 1 vendu
            self.assertEqual(valorisation['rows'][0]['quantity'], Decimal('9.000'))

    def test_les_mouvements_restent_dans_le_depot_de_leur_societe(self):
        for societe in (self.a, self.b):
            mouvements = StockMove.objects.filter(company=societe.company)
            self.assertEqual(mouvements.count(), 2)               # une entrée, une sortie
            self.assertEqual({m.warehouse_id for m in mouvements}, {societe.depot.id})

    def test_le_depot_par_defaut_est_celui_de_la_societe(self):
        self.assertEqual(Warehouse.default_for(self.a.company), self.a.depot)
        self.assertEqual(Warehouse.default_for(self.b.company), self.b.depot)

    # -- numérotations ------------------------------------------------------ #

    def test_chaque_societe_tient_sa_propre_serie_de_factures(self):
        """
        Les deux séries démarrent à 1. Une série commune ferait démarrer la
        seconde société au numéro où la première s'est arrêtée, et chacune
        creuserait des trous dans la série de l'autre — une numérotation
        discontinue est un motif de rejet en contrôle fiscal.
        """
        self.assertEqual(self.a.facture.invoice_number, self.b.facture.invoice_number)
        self.assertTrue(self.a.facture.invoice_number.endswith('000001'))

    def test_chaque_societe_tient_sa_propre_serie_de_pieces_comptables(self):
        for societe in (self.a, self.b):
            piece = JournalEntry.objects.get(source_invoice=societe.facture)
            self.assertEqual(piece.entry_number, 'VT-2026-0001')

    # -- rapprochement bancaire --------------------------------------------- #

    def test_le_rapprochement_ne_propose_jamais_le_reglement_d_une_autre_societe(self):
        from apps.accounting.models import BankStatement, BankStatementLine
        from apps.accounting.services import bank_reconciliation as reco

        releve = BankStatement.objects.create(company=self.a.company, label='Relevé ALPHA')
        ligne = BankStatementLine.objects.create(
            statement=releve, date=JOUR, label='Virement', amount=Decimal('500.000'))

        # Les deux sociétés ont un encaissement de 500,000 le même jour.
        candidats = list(reco.candidate_payments(ligne))
        self.assertEqual(len(candidats), 1)
        self.assertEqual(candidats[0].company_id, self.a.company.id)

        # Un seul candidat : le lettrage automatique doit donc trancher, et bien
        # sur la société du relevé.
        self.assertEqual(reco.auto_match(releve), 1)
        ligne.refresh_from_db()
        self.assertEqual(ligne.matched_payment.company_id, self.a.company.id)
