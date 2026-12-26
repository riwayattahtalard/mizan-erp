# backend/apps/inventory/tests_documents.py
"""
Le stock suit les factures.

Avant, il ne bougeait que par la caisse et par les inventaires saisis à la
main : une société qui achetait et revendait sur facture voyait un stock figé,
une valorisation CUMP sans matière, et un bilan où les stocks restaient à zéro.
Ces tests vérifient que l'achat entre, que la vente sort, et que la
valorisation comptable qui en dépend suit.
"""
from datetime import date
from decimal import Decimal

from django.test import TestCase

from apps.accounting.chart_of_accounts import TUNISIAN_CHART, class_of, is_reconcile
from apps.accounting.models import LedgerAccount
from apps.accounting.services import stock_valuation
from apps.articles.models import Article
from apps.billing.models import Invoice, InvoiceItem
from apps.companies.models import Company
from apps.contacts.models import Contact
from apps.core.money import get_tnd_currency
from apps.inventory.models import StockMove, Warehouse
from apps.purchasing.models import PurchaseInvoice, PurchaseInvoiceItem

ZERO = Decimal('0.000')


class StockDepuisLesFacturesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            name='NEGOCE', legal_name='NEGOCE SARL',
            registration_number='RC-NEG', tax_id='TAX-NEG',
        )
        for code, name, statement in TUNISIAN_CHART:
            LedgerAccount.objects.get_or_create(
                company=cls.company, code=code,
                defaults={'name': name, 'statement': statement,
                          'account_class': class_of(code), 'reconcile': is_reconcile(code)})
        cls.tnd = get_tnd_currency()
        cls.depot = Warehouse.objects.create(company=cls.company, name='Magasin')
        cls.client_ = Contact.objects.create(company=cls.company, name='Client')
        cls.fournisseur = Contact.objects.create(
            company=cls.company, name='Fournisseur', is_supplier=True)
        cls.marchandise = Article.objects.create(
            company=cls.company, name='Ciment', article_type='stockable_product',
            sale_price=Decimal('20.000'), cost=Decimal('10.000'))
        cls.prestation = Article.objects.create(
            company=cls.company, name='Pose', article_type='service',
            sale_price=Decimal('50.000'))

    def acheter(self, quantite=10, cout=Decimal('10.000'), numero='FA-1'):
        facture = PurchaseInvoice.objects.create(
            company=self.company, supplier=self.fournisseur,
            invoice_number=numero, invoice_date=date(2026, 5, 2))
        PurchaseInvoiceItem.objects.create(
            purchase_invoice=facture, article=self.marchandise, description='Ciment',
            quantity=quantite, unit_cost=cout, tax_rate=Decimal('0.19'))
        return PurchaseInvoice.objects.get(pk=facture.pk)

    def vendre(self, quantite=3, article=None, jour=date(2026, 5, 10),
               type_document='invoice', origine=None):
        facture = Invoice.objects.create(
            company=self.company, contact=self.client_, currency=self.tnd,
            document_type=type_document, reversed_invoice=origine,
            invoice_date=jour, due_date=jour, status='open', stamp_duty=ZERO)
        InvoiceItem.objects.create(
            invoice=facture, article=article or self.marchandise, description='Vente',
            quantity=quantite, unit_price=Decimal('20.000'), tax_rate=Decimal('0.19'))
        return Invoice.objects.get(pk=facture.pk)

    def quantite_en_stock(self):
        rows = stock_valuation.stock_value(self.company, date(2026, 12, 31))['rows']
        return rows[0]['quantity'] if rows else ZERO

    # -- entrées ---------------------------------------------------------- #

    def test_une_facture_d_achat_entre_la_marchandise_en_stock(self):
        facture = self.acheter(quantite=10)
        mouvements = StockMove.objects.filter(source_purchase_invoice=facture)
        self.assertEqual(mouvements.count(), 1)
        mouvement = mouvements.get()
        self.assertEqual(mouvement.move_type, 'in')
        self.assertEqual(mouvement.quantity, Decimal('10.000'))
        self.assertEqual(mouvement.unit_cost, Decimal('10.000'))
        self.assertEqual(mouvement.warehouse, self.depot)

    def test_l_entree_porte_son_cout_et_alimente_le_cump(self):
        self.acheter(quantite=10, cout=Decimal('10.000'), numero='FA-1')
        self.acheter(quantite=10, cout=Decimal('20.000'), numero='FA-2')
        valorisation = stock_valuation.stock_value(self.company, date(2026, 12, 31))
        self.assertEqual(valorisation['total'], Decimal('300.000'))
        self.assertEqual(valorisation['rows'][0]['unit_cost'], Decimal('15.000'))

    def test_une_facture_d_achat_annulee_reprend_son_entree(self):
        facture = self.acheter()
        facture.status = 'cancelled'
        facture.save()
        self.assertFalse(StockMove.objects.filter(source_purchase_invoice=facture).exists())

    # -- sorties ----------------------------------------------------------- #

    def test_une_facture_de_vente_sort_la_marchandise(self):
        self.acheter(quantite=10)
        facture = self.vendre(quantite=3)
        mouvement = StockMove.objects.get(source_invoice=facture)
        self.assertEqual(mouvement.move_type, 'out')
        self.assertEqual(mouvement.quantity, Decimal('3.000'))
        self.assertEqual(self.quantite_en_stock(), Decimal('7.000'))

    def test_une_prestation_ne_bouge_aucun_stock(self):
        facture = self.vendre(quantite=2, article=self.prestation)
        self.assertFalse(StockMove.objects.filter(source_invoice=facture).exists())

    def test_un_brouillon_ne_sort_rien(self):
        self.acheter(quantite=10)
        facture = self.vendre(quantite=3)
        facture.status = 'draft'
        facture.save()
        self.assertFalse(StockMove.objects.filter(source_invoice=facture).exists())
        self.assertEqual(self.quantite_en_stock(), Decimal('10.000'))

    def test_un_avoir_remet_la_marchandise_en_stock(self):
        self.acheter(quantite=10)
        vente = self.vendre(quantite=3)
        self.vendre(quantite=3, jour=date(2026, 5, 12),
                    type_document='credit_note', origine=vente)
        # La sortie de la facture reste, la reprise de l'avoir la compense.
        self.assertEqual(self.quantite_en_stock(), Decimal('10.000'))

    def test_corriger_une_ligne_ne_cumule_pas_les_mouvements(self):
        self.acheter(quantite=10)
        facture = self.vendre(quantite=3)
        ligne = facture.line_items.get()
        ligne.quantity = Decimal('5')
        ligne.save()

        mouvements = StockMove.objects.filter(source_invoice=facture)
        self.assertEqual(mouvements.count(), 1)
        self.assertEqual(mouvements.get().quantity, Decimal('5.000'))
        self.assertEqual(self.quantite_en_stock(), Decimal('5.000'))

    # -- lien avec la comptabilité ----------------------------------------- #

    def test_la_variation_de_stock_a_enfin_une_matiere_a_comptabiliser(self):
        """
        Sans mouvement, l'écriture 37/603 de clôture portait sur du vide et le
        résultat restait minoré de tout ce qui dormait en magasin.
        """
        self.acheter(quantite=10, cout=Decimal('10.000'))
        self.vendre(quantite=3)

        apercu = stock_valuation.variation_preview(self.company, 2026)
        self.assertEqual(apercu['closing'], Decimal('70.000'))
        self.assertEqual(apercu['variation'], Decimal('70.000'))
        self.assertEqual(apercu['direction'], 'stockage')

    def test_sans_depot_la_facture_passe_sans_mouvement(self):
        """Une société qui ne tient pas de dépôt ne suit pas de stock."""
        Warehouse.objects.filter(company=self.company).update(is_active=False)
        facture = self.vendre(quantite=3)
        self.assertFalse(StockMove.objects.filter(source_invoice=facture).exists())
