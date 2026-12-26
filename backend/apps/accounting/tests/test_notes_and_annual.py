# backend/apps/accounting/tests/test_notes_and_annual.py
"""
Notes aux états financiers, valorisation des stocks et déclarations annuelles.

Deux exigences se recoupent ici : les notes doivent dire la même chose que les
états financiers (sinon elles les contredisent), et la variation de stock doit
faire apparaître au bilan ce qui dort en magasin.
"""
from datetime import date
from decimal import Decimal

from django.test import TestCase

from apps.companies.models import Company
from apps.contacts.models import Contact
from apps.core.tests.crud_base import CompanyAPITestCase
from apps.accounting.models import FixedAsset, JournalEntry
from apps.accounting.services import (
    annual_tax, assets as asset_services, notes_sce, reports, stock_valuation,
)
from apps.accounting.tests.test_closing import post_entry
from apps.accounting.tests.test_posting_extended import seed_accounts, entry_codes


def note(payload, key):
    return next(n for n in payload['notes'] if n['key'] == key)


class StockValuationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            name='STOCK', legal_name='STOCK SARL',
            registration_number='RC-ST', tax_id='TAX-ST',
            fiscal_year_start=date(2026, 1, 1),
        )
        seed_accounts(cls.company)

    def _article(self, name='Détergent'):
        from apps.articles.models import Article

        return Article.objects.create(company=self.company, name=name)

    def _warehouse(self):
        from apps.inventory.models import Warehouse

        return Warehouse.objects.get_or_create(
            company=self.company, name='Principal', defaults={'code': 'P1'})[0]

    def _move(self, article, move_type, quantity, unit_cost=None, day=date(2026, 1, 10)):
        from apps.inventory.models import StockMove

        return StockMove.objects.create(
            company=self.company, article=article, warehouse=self._warehouse(),
            move_type=move_type, quantity=Decimal(str(quantity)),
            unit_cost=Decimal(str(unit_cost)) if unit_cost is not None else None,
            date=day)

    def test_cump_is_weighted_across_entries(self):
        article = self._article()
        self._move(article, 'in', 10, 10, date(2026, 1, 5))    # 100 DT
        self._move(article, 'in', 10, 20, date(2026, 1, 10))   # 200 DT -> CUMP 15

        value = stock_valuation.stock_value(self.company, date(2026, 12, 31))
        self.assertEqual(value['total'], Decimal('300.000'))
        self.assertEqual(value['rows'][0]['unit_cost'], Decimal('15.000'))
        self.assertEqual(value['rows'][0]['quantity'], Decimal('20.000'))

    def test_outflows_are_valued_at_the_average_cost(self):
        article = self._article()
        self._move(article, 'in', 10, 10, date(2026, 1, 5))
        self._move(article, 'in', 10, 20, date(2026, 1, 10))
        self._move(article, 'out', 5, day=date(2026, 2, 1))    # 5 × 15 = 75

        value = stock_valuation.stock_value(self.company, date(2026, 12, 31))
        self.assertEqual(value['total'], Decimal('225.000'))
        self.assertEqual(value['rows'][0]['unit_cost'], Decimal('15.000'))

    def test_valuation_is_dated(self):
        article = self._article()
        self._move(article, 'in', 10, 10, date(2026, 1, 5))
        self._move(article, 'in', 10, 10, date(2027, 1, 5))
        self.assertEqual(
            stock_valuation.stock_value(self.company, date(2026, 12, 31))['total'],
            Decimal('100.000'))

    def test_transfers_do_not_change_the_total(self):
        article = self._article()
        self._move(article, 'in', 10, 10, date(2026, 1, 5))
        self._move(article, 'transfer', 4, day=date(2026, 2, 1))
        self.assertEqual(
            stock_valuation.stock_value(self.company, date(2026, 12, 31))['total'],
            Decimal('100.000'))

    def test_variation_entry_puts_the_stock_on_the_balance_sheet(self):
        article = self._article()
        self._move(article, 'in', 10, 50, date(2026, 3, 1))    # 500 DT achetés
        post_entry(self.company, date(2026, 3, 1),
                   [('607', '500.000', '0.000'), ('532', '0.000', '500.000')])

        preview = stock_valuation.variation_preview(self.company, 2026)
        self.assertEqual(preview['opening'], Decimal('0.000'))
        self.assertEqual(preview['closing'], Decimal('500.000'))
        self.assertEqual(preview['direction'], 'stockage')

        entry, variation = stock_valuation.post_stock_variation(self.company, 2026)
        self.assertEqual(variation, Decimal('500.000'))
        codes = entry_codes(entry)
        self.assertEqual(codes['37'][0], Decimal('500.000'))    # stock à l'actif
        self.assertEqual(codes['603'][1], Decimal('500.000'))   # charge annulée

        # L'achat n'écrase plus le résultat : il est en stock.
        income = reports.income_statement(self.company, date(2026, 1, 1), date(2026, 12, 31))
        self.assertEqual(income['resultat_net'], Decimal('0.000'))

    def test_destocking_reverses_the_entry(self):
        article = self._article()
        self._move(article, 'in', 10, 50, date(2025, 3, 1))
        self._move(article, 'out', 6, day=date(2026, 3, 1))

        entry, variation = stock_valuation.post_stock_variation(self.company, 2026)
        self.assertEqual(variation, Decimal('-300.000'))
        codes = entry_codes(entry)
        self.assertEqual(codes['603'][0], Decimal('300.000'))
        self.assertEqual(codes['37'][1], Decimal('300.000'))

    def test_posting_twice_is_refused(self):
        article = self._article()
        self._move(article, 'in', 10, 50, date(2026, 3, 1))
        stock_valuation.post_stock_variation(self.company, 2026)
        with self.assertRaises(stock_valuation.StockValuationError):
            stock_valuation.post_stock_variation(self.company, 2026)

    def test_no_variation_is_refused(self):
        with self.assertRaises(stock_valuation.StockValuationError):
            stock_valuation.post_stock_variation(self.company, 2026)


class FinancialNotesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            name='NOTES', legal_name='NOTES SARL',
            registration_number='RC-NO', tax_id='TAX-NO',
            fiscal_year_start=date(2026, 1, 1),
        )
        seed_accounts(cls.company)
        cls.client_contact = Contact.objects.create(company=cls.company, name='Client Note')

    def test_all_notes_are_produced(self):
        payload = notes_sce.build(self.company, date(2026, 1, 1), date(2026, 12, 31))
        keys = [n['key'] for n in payload['notes']]
        self.assertEqual(keys, [
            'methodes', 'immobilisations', 'stocks', 'creances', 'dettes_fournisseurs',
            'capitaux_propres', 'etat_personnel', 'revenus', 'personnel',
            'engagements', 'evenements_posterieurs',
        ])

    def test_fixed_asset_note_reports_movements(self):
        accounts = asset_services.default_accounts(self.company)
        asset = FixedAsset.objects.create(
            company=self.company, name='Camionnette', reference='VEH-1',
            acquisition_date=date(2026, 1, 1), in_service_date=date(2026, 1, 1),
            acquisition_cost=Decimal('12000.000'), duration_years=5, **accounts)
        asset_services.build_schedule(asset)
        asset_services.post_depreciation(self.company, 2026)

        immo = note(notes_sce.build(self.company, date(2026, 1, 1), date(2026, 12, 31)),
                    'immobilisations')
        row = immo['rows'][0]
        self.assertEqual(row['gross_opening'], Decimal('0.000'))
        self.assertEqual(row['acquisitions'], Decimal('12000.000'))
        self.assertEqual(row['depreciation_charge'], Decimal('2400.000'))
        self.assertEqual(row['net_closing'], Decimal('9600.000'))
        self.assertEqual(immo['totals']['net_closing'], Decimal('9600.000'))

    def test_revenue_note_matches_the_income_statement(self):
        post_entry(self.company, date(2026, 3, 1),
                   [('411', '5000.000', '0.000'), ('706', '0.000', '5000.000')])
        payload = notes_sce.build(self.company, date(2026, 1, 1), date(2026, 12, 31))
        income = reports.income_statement(self.company, date(2026, 1, 1), date(2026, 12, 31))
        self.assertEqual(note(payload, 'revenus')['totals']['amount'], income['total_produits'])

    def test_equity_note_shows_opening_and_closing(self):
        post_entry(self.company, date(2025, 1, 1),
                   [('532', '20000.000', '0.000'), ('101', '0.000', '20000.000')])
        post_entry(self.company, date(2026, 6, 1),
                   [('532', '5000.000', '0.000'), ('101', '0.000', '5000.000')])

        equity = note(notes_sce.build(self.company, date(2026, 1, 1), date(2026, 12, 31)),
                      'capitaux_propres')
        row = next(r for r in equity['rows'] if r['code'] == '101')
        self.assertEqual(row['opening'], Decimal('20000.000'))
        self.assertEqual(row['movement'], Decimal('5000.000'))
        self.assertEqual(row['closing'], Decimal('25000.000'))

    def test_manual_notes_are_flagged_not_invented(self):
        payload = notes_sce.build(self.company, date(2026, 1, 1), date(2026, 12, 31))
        for key in ('engagements', 'evenements_posterieurs'):
            self.assertEqual(note(payload, key)['kind'], 'manual')


class AnnualTaxTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            name='ANNUEL', legal_name='ANNUEL SARL',
            registration_number='RC-AN', tax_id='TAX-AN',
            fiscal_year_start=date(2026, 1, 1),
        )
        seed_accounts(cls.company)
        cls.supplier = Contact.objects.create(
            company=cls.company, name='Fournisseur RS', is_supplier=True)

    def test_instalments_are_thirty_percent_of_the_estimated_tax(self):
        # Bénéfice 2026 de 10 000 -> IS estimé 1 500 -> acompte 450.
        post_entry(self.company, date(2026, 5, 1),
                   [('411', '10000.000', '0.000'), ('706', '0.000', '10000.000')])

        result = annual_tax.provisional_instalments(self.company, 2027)
        self.assertEqual(result['base_year'], 2026)
        self.assertEqual(result['accounting_result'], Decimal('10000.000'))
        self.assertEqual(result['estimated_tax'], Decimal('1500.000'))
        self.assertEqual(len(result['instalments']), 3)
        self.assertEqual(result['instalments'][0]['amount'], Decimal('450.000'))
        self.assertEqual(result['instalments'][0]['due_date'], date(2027, 6, 25))
        self.assertEqual(result['total'], Decimal('1350.000'))
        self.assertTrue(result['is_estimate'])

    def test_a_loss_produces_no_instalment(self):
        post_entry(self.company, date(2026, 5, 1),
                   [('61', '4000.000', '0.000'), ('532', '0.000', '4000.000')])
        result = annual_tax.provisional_instalments(self.company, 2027)
        self.assertEqual(result['estimated_tax'], Decimal('0.000'))
        self.assertEqual(result['total'], Decimal('0.000'))

    def test_company_tax_rate_is_used(self):
        self.company.corporate_tax_rate = Decimal('35.00')
        self.company.save(update_fields=['corporate_tax_rate'])
        post_entry(self.company, date(2026, 5, 1),
                   [('411', '10000.000', '0.000'), ('706', '0.000', '10000.000')])
        result = annual_tax.provisional_instalments(self.company, 2027)
        self.assertEqual(result['estimated_tax'], Decimal('3500.000'))

    def test_employer_declaration_sums_supplier_withholdings(self):
        from apps.purchasing.models import PurchaseInvoice, SupplierPayment

        invoice = PurchaseInvoice.objects.create(
            company=self.company, supplier=self.supplier,
            invoice_number='FA-1', invoice_date=date(2026, 2, 1))
        SupplierPayment.objects.create(
            company=self.company, supplier=self.supplier, purchase_invoice=invoice,
            amount=Decimal('1000.000'), withholding_amount=Decimal('15.000'),
            payment_date=date(2026, 3, 1))

        declaration = annual_tax.employer_declaration(self.company, 2026)
        self.assertEqual(len(declaration['suppliers']), 1)
        self.assertEqual(declaration['suppliers'][0]['withheld'], Decimal('15.000'))
        self.assertEqual(declaration['grand_total_withheld'], Decimal('15.000'))


class AccountingReportsApiTests(CompanyAPITestCase):
    """Les nouveaux états répondent et s'exportent."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        seed_accounts(cls.company)

    def test_notes_endpoint(self):
        post_entry(self.company, date(2026, 3, 1),
                   [('411', '1000.000', '0.000'), ('706', '0.000', '1000.000')])
        response = self.client.get('/api/v1/accounting/reports/notes/',
                                   {'date_from': '2026-01-01', 'date_to': '2026-12-31'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data['notes']), 11)

    def test_provisional_instalments_endpoint(self):
        response = self.client.get('/api/v1/accounting/reports/provisional-instalments/',
                                   {'year': 2027})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data['is_estimate'])

    def test_employer_declaration_endpoint(self):
        response = self.client.get('/api/v1/accounting/reports/employer-declaration/',
                                   {'year': 2026})
        self.assertEqual(response.status_code, 200)
        self.assertIn('suppliers', response.data)

    def test_stock_variation_endpoint(self):
        response = self.client.get('/api/v1/accounting/stock-variation/', {'year': 2026})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Decimal(response.data['variation']), Decimal('0.000'))
        # Rien à comptabiliser : refus explicite plutôt qu'écriture vide.
        posted = self.client.post('/api/v1/accounting/stock-variation/', {'year': 2026},
                                  format='json')
        self.assertEqual(posted.status_code, 400)


class EntryNumberTests(TestCase):
    """Le numéro de pièce identifie une écriture : il ne se répète pas."""

    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            name='PIECE', legal_name='PIECE SARL',
            registration_number='RC-PI', tax_id='TAX-PI')
        seed_accounts(cls.company)

    def test_deleting_an_entry_never_causes_a_collision(self):
        """
        Le cas que l'ancienne numérotation ratait : supprimer une pièce du
        milieu faisait retomber le compteur sur un numéro déjà pris.
        """
        from apps.accounting.services import posting

        created = []
        for day in (1, 2, 3):
            number = posting.next_manual_entry_number(self.company, date(2026, 5, day))
            created.append(JournalEntry.objects.create(
                company=self.company, journal='OD', entry_number=number,
                date=date(2026, 5, day), label=f'Pièce {day}'))
        self.assertEqual([e.entry_number for e in created],
                         ['OD-2026-0001', 'OD-2026-0002', 'OD-2026-0003'])

        created[1].delete()          # on supprime la pièce du milieu
        following = posting.next_manual_entry_number(self.company, date(2026, 5, 4))
        existing = set(JournalEntry.objects.values_list('entry_number', flat=True))
        self.assertNotIn(following, existing)
        self.assertEqual(following, 'OD-2026-0004')

    def test_duplicate_number_is_rejected_by_the_database(self):
        from django.db import IntegrityError

        JournalEntry.objects.create(company=self.company, journal='OD',
                                    entry_number='OD-2026-0001', date=date(2026, 5, 1), label='A')
        with self.assertRaises(IntegrityError):
            JournalEntry.objects.create(company=self.company, journal='OD',
                                        entry_number='OD-2026-0001', date=date(2026, 5, 2),
                                        label='B')
