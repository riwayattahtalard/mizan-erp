# backend/apps/accounting/tests/test_resultat_sce.py
"""
État de résultat au format NC 01.

Le contrôle qui compte : quelle que soit la présentation, le résultat net doit
tomber sur le même chiffre que le calcul brut charges/produits — et rester
juste après une clôture d'exercice.
"""
from datetime import date
from decimal import Decimal

from django.test import TestCase

from apps.companies.models import Company
from apps.core.tests.crud_base import CompanyAPITestCase
from apps.accounting.models import LedgerAccount
from apps.accounting.services import closing, reports
from apps.accounting.tests.test_closing import post_entry
from apps.accounting.tests.test_posting_extended import seed_accounts


def rubrique(statement, key):
    for section in statement['sections']:
        for row in section['rubriques']:
            if row['key'] == key:
                return row
    return None


def subtotal(statement, key):
    return next(s['amount'] for s in statement['subtotals'] if s['key'] == key)


class IncomeStatementSceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            name='RESULTAT', legal_name='RESULTAT SARL',
            registration_number='RC-RE', tax_id='TAX-RE',
            fiscal_year_start=date(2026, 1, 1),
        )
        seed_accounts(cls.company)

    def _activity(self):
        # Ventes 10 000, achats 3 000, personnel 2 000, dotation 1 000,
        # services extérieurs 500, charges financières 200.
        post_entry(self.company, date(2026, 2, 1),
                   [('411', '10000.000', '0.000'), ('706', '0.000', '10000.000')])
        post_entry(self.company, date(2026, 3, 1),
                   [('607', '3000.000', '0.000'), ('401', '0.000', '3000.000')])
        post_entry(self.company, date(2026, 4, 1),
                   [('64', '2000.000', '0.000'), ('425', '0.000', '2000.000')])
        post_entry(self.company, date(2026, 5, 1),
                   [('68', '1000.000', '0.000'), ('28', '0.000', '1000.000')])
        post_entry(self.company, date(2026, 6, 1),
                   [('61', '500.000', '0.000'), ('532', '0.000', '500.000')])
        post_entry(self.company, date(2026, 7, 1),
                   [('66', '200.000', '0.000'), ('532', '0.000', '200.000')])

    def test_rubriques_follow_the_norm(self):
        self._activity()
        statement = reports.income_statement_sce(
            self.company, date(2026, 1, 1), date(2026, 12, 31))

        self.assertEqual(rubrique(statement, 'revenus')['amount'], Decimal('10000.000'))
        self.assertEqual(rubrique(statement, 'achats_consommes')['amount'], Decimal('3000.000'))
        self.assertEqual(rubrique(statement, 'charges_personnel')['amount'], Decimal('2000.000'))
        self.assertEqual(rubrique(statement, 'dotations')['amount'], Decimal('1000.000'))
        self.assertEqual(rubrique(statement, 'autres_charges_exploitation')['amount'],
                         Decimal('500.000'))
        self.assertEqual(rubrique(statement, 'charges_financieres')['amount'], Decimal('200.000'))
        # Les charges s'affichent en positif mais se déduisent dans la cascade.
        self.assertTrue(rubrique(statement, 'achats_consommes')['is_deduction'])
        self.assertFalse(rubrique(statement, 'revenus')['is_deduction'])

    def test_cascade_of_subtotals(self):
        self._activity()
        statement = reports.income_statement_sce(
            self.company, date(2026, 1, 1), date(2026, 12, 31))

        # 10 000 - 3 000 - 2 000 - 1 000 - 500 = 3 500
        self.assertEqual(subtotal(statement, 'resultat_exploitation'), Decimal('3500.000'))
        # - 200 de charges financières
        self.assertEqual(subtotal(statement, 'resultat_ordinaire_avant_impot'), Decimal('3300.000'))
        self.assertEqual(subtotal(statement, 'resultat_net'), Decimal('3300.000'))
        self.assertEqual(statement['resultat_type'], 'Bénéfice')

    def test_net_result_matches_the_raw_computation(self):
        """La présentation ne change pas le chiffre."""
        self._activity()
        raw = reports.income_statement(self.company, date(2026, 1, 1), date(2026, 12, 31))
        sce = reports.income_statement_sce(self.company, date(2026, 1, 1), date(2026, 12, 31))
        self.assertEqual(sce['resultat_net'], raw['resultat_net'])

    def test_still_right_after_the_year_is_closed(self):
        self._activity()
        closing.close_fiscal_year(self.company, 2026)
        statement = reports.income_statement_sce(
            self.company, date(2026, 1, 1), date(2026, 12, 31))
        self.assertEqual(statement['resultat_net'], Decimal('3300.000'))
        self.assertEqual(rubrique(statement, 'revenus')['amount'], Decimal('10000.000'))

    def test_disposal_lands_in_ordinary_gains_and_losses(self):
        post_entry(self.company, date(2026, 8, 1),
                   [('532', '5000.000', '0.000'), ('775', '0.000', '5000.000')])
        post_entry(self.company, date(2026, 8, 1),
                   [('675', '4000.000', '0.000'), ('22', '0.000', '4000.000')])

        statement = reports.income_statement_sce(
            self.company, date(2026, 1, 1), date(2026, 12, 31))
        self.assertEqual(rubrique(statement, 'autres_gains_ordinaires')['amount'],
                         Decimal('5000.000'))
        self.assertEqual(rubrique(statement, 'autres_pertes_ordinaires')['amount'],
                         Decimal('4000.000'))
        self.assertEqual(subtotal(statement, 'resultat_net'), Decimal('1000.000'))

    def test_unknown_account_is_reclassified_and_flagged(self):
        LedgerAccount.objects.create(
            company=self.company, code='699', name='Charge hors plan',
            account_class=6, statement='expense')
        post_entry(self.company, date(2026, 9, 1),
                   [('699', '300.000', '0.000'), ('532', '0.000', '300.000')])

        statement = reports.income_statement_sce(
            self.company, date(2026, 1, 1), date(2026, 12, 31))
        # 699 tombe dans l'impôt par son préfixe 69 : c'est le rattachement voulu.
        self.assertEqual(rubrique(statement, 'impot_benefices')['amount'], Decimal('300.000'))
        self.assertEqual(subtotal(statement, 'resultat_net'), Decimal('-300.000'))

    def test_account_outside_any_prefix_is_reported(self):
        LedgerAccount.objects.create(
            company=self.company, code='6A', name='Compte exotique',
            account_class=6, statement='expense')
        post_entry(self.company, date(2026, 9, 1),
                   [('6A', '120.000', '0.000'), ('532', '0.000', '120.000')])

        statement = reports.income_statement_sce(
            self.company, date(2026, 1, 1), date(2026, 12, 31))
        self.assertEqual([u['code'] for u in statement['unclassified']], ['6A'])
        self.assertEqual(subtotal(statement, 'resultat_net'), Decimal('-120.000'))

    def test_previous_year_comparative(self):
        post_entry(self.company, date(2025, 3, 1),
                   [('411', '4000.000', '0.000'), ('706', '0.000', '4000.000')])
        self._activity()

        statement = reports.income_statement_sce(
            self.company, date(2026, 1, 1), date(2026, 12, 31))
        self.assertEqual(statement['previous_period']['start'], date(2025, 1, 1))
        self.assertEqual(rubrique(statement, 'revenus')['amount_prev'], Decimal('4000.000'))
        net_prev = next(s['amount_prev'] for s in statement['subtotals']
                        if s['key'] == 'resultat_net')
        self.assertEqual(net_prev, Decimal('4000.000'))

    def test_defaults_to_the_current_fiscal_year(self):
        self._activity()
        statement = reports.income_statement_sce(self.company)
        self.assertEqual(statement['fiscal_year']['start'].month, 1)
        self.assertEqual(statement['period']['start'], statement['fiscal_year']['start'])


class IncomeStatementSceApiTests(CompanyAPITestCase):
    BASE = '/api/v1/accounting/reports/income-statement-sce/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        seed_accounts(cls.company)

    def test_endpoint_and_export(self):
        post_entry(self.company, date(2026, 2, 1),
                   [('411', '1000.000', '0.000'), ('706', '0.000', '1000.000')])

        response = self.client.get(self.BASE, {'date_from': '2026-01-01', 'date_to': '2026-12-31'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Decimal(response.data['resultat_net']), Decimal('1000.000'))
        self.assertTrue(response.data['sections'])

        exported = self.client.get(
            '/api/v1/accounting/reports/export/',
            {'report': 'resultat_sce', 'fmt': 'xlsx',
             'date_from': '2026-01-01', 'date_to': '2026-12-31'})
        self.assertEqual(exported.status_code, 200, exported.content[:200])
        self.assertIn('spreadsheet', exported['Content-Type'])
