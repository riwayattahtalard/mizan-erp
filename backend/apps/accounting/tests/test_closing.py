# backend/apps/accounting/tests/test_closing.py
"""
Clôture d'exercice, grand livre externe et export d'échange.

Le point délicat : après une clôture, les classes 6 et 7 sont soldées. L'état de
résultat de l'exercice clôturé doit malgré tout montrer l'activité, et le bilan
doit continuer d'afficher le résultat dans sa rubrique — ni à zéro, ni compté
deux fois.
"""
from datetime import date
from decimal import Decimal

from django.test import TestCase

from apps.companies.models import Company
from apps.contacts.models import Contact
from apps.core.money import get_tnd_currency
from apps.core.tests.crud_base import CompanyAPITestCase
from apps.accounting.models import JournalEntry, JournalEntryLine, LedgerAccount
from apps.accounting.services import closing, reports
from apps.accounting.tests.test_posting_extended import seed_accounts, entry_codes


def post_entry(company, entry_date, lines, label='Écriture'):
    entry = JournalEntry.objects.create(
        company=company, journal='OD', date=entry_date, label=label, is_posted=True)
    for code, debit, credit in lines:
        JournalEntryLine.objects.create(
            entry=entry, account=LedgerAccount.objects.get(company=company, code=code),
            label=label, debit=Decimal(debit), credit=Decimal(credit))
    return entry


def rubrique(bilan, side, key):
    for section in bilan[side]['sections']:
        for row in section['rubriques']:
            if row['key'] == key:
                return row
    return None


class FiscalYearClosingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            name='CLOTURE', legal_name='CLOTURE SARL',
            registration_number='RC-CL', tax_id='TAX-CL',
            fiscal_year_start=date(2026, 1, 1),
        )
        seed_accounts(cls.company)

    def _activity_2026(self):
        # Vente 1 000 encaissée, charge 400 payée : bénéfice de 600.
        post_entry(self.company, date(2026, 3, 1),
                   [('532', '1000.000', '0.000'), ('706', '0.000', '1000.000')])
        post_entry(self.company, date(2026, 4, 1),
                   [('61', '400.000', '0.000'), ('532', '0.000', '400.000')])

    def test_preview_computes_the_result_without_writing(self):
        self._activity_2026()
        preview = closing.closing_preview(self.company, 2026)
        self.assertEqual(preview['resultat'], Decimal('600.000'))
        self.assertEqual(preview['resultat_type'], 'Bénéfice')
        self.assertEqual(preview['accounts_to_close'], 2)
        self.assertFalse(preview['is_closed'])
        self.assertEqual(JournalEntry.objects.filter(is_closing=True).count(), 0)

    def test_closing_zeroes_the_management_accounts(self):
        self._activity_2026()
        entry, resultat = closing.close_fiscal_year(self.company, 2026)

        self.assertEqual(resultat, Decimal('600.000'))
        self.assertTrue(entry.is_balanced)
        self.assertTrue(entry.is_closing)
        self.assertEqual(entry.date, date(2026, 12, 31))

        codes = entry_codes(entry)
        self.assertEqual(codes['706'][0], Decimal('1000.000'))   # produit débité
        self.assertEqual(codes['61'][1], Decimal('400.000'))     # charge créditée
        self.assertEqual(codes['120'][1], Decimal('600.000'))    # résultat au passif

        # Après clôture, la balance des classes 6 et 7 est à zéro.
        trial = reports.trial_balance(self.company, date(2026, 1, 1), date(2026, 12, 31))
        gestion = [r for r in trial['rows'] if r['code'] in ('61', '706')]
        self.assertEqual(len(gestion), 2)
        for row in gestion:
            self.assertEqual(row['balance_debit'], Decimal('0.000'))
            self.assertEqual(row['balance_credit'], Decimal('0.000'))

    def test_closing_locks_the_period(self):
        self._activity_2026()
        closing.close_fiscal_year(self.company, 2026)
        self.company.refresh_from_db()
        self.assertEqual(self.company.accounting_lock_date, date(2026, 12, 31))

    def test_income_statement_still_shows_the_closed_year(self):
        """L'écriture de clôture ne doit pas vider l'état de résultat."""
        self._activity_2026()
        closing.close_fiscal_year(self.company, 2026)

        income = reports.income_statement(self.company, date(2026, 1, 1), date(2026, 12, 31))
        self.assertEqual(income['total_produits'], Decimal('1000.000'))
        self.assertEqual(income['total_charges'], Decimal('400.000'))
        self.assertEqual(income['resultat_net'], Decimal('600.000'))

    def test_balance_sheet_of_the_closed_year_is_unchanged(self):
        """Le résultat reste dans sa rubrique, sans double comptage."""
        self._activity_2026()
        before = reports.balance_sheet(self.company, date(2026, 12, 31))
        closing.close_fiscal_year(self.company, 2026)
        after = reports.balance_sheet(self.company, date(2026, 12, 31))

        self.assertEqual(after['resultat_exercice'], Decimal('600.000'))
        self.assertEqual(rubrique(after, 'passif', 'resultat_exercice')['net'], Decimal('600.000'))
        self.assertIsNone(rubrique(after, 'passif', 'resultats_reportes'))
        self.assertTrue(after['is_balanced'])
        # Le bilan est identique avant et après clôture : c'est le but.
        self.assertEqual(after['total_actif'], before['total_actif'])
        self.assertEqual(after['total_passif'], before['total_passif'])

    def test_next_year_sees_the_result_as_carried_forward(self):
        self._activity_2026()
        closing.close_fiscal_year(self.company, 2026)
        self.company.accounting_lock_date = None      # pour pouvoir écrire en 2027
        self.company.save(update_fields=['accounting_lock_date'])
        post_entry(self.company, date(2027, 5, 1),
                   [('532', '300.000', '0.000'), ('706', '0.000', '300.000')])

        bilan = reports.balance_sheet(self.company, date(2027, 12, 31))
        self.assertEqual(bilan['resultat_exercice'], Decimal('300.000'))
        self.assertEqual(rubrique(bilan, 'passif', 'resultats_reportes')['net'], Decimal('600.000'))
        self.assertTrue(bilan['is_balanced'])

    def test_no_opening_entry_is_generated(self):
        """Le grand livre est continu : une reprise des soldes doublerait le bilan."""
        self._activity_2026()
        closing.close_fiscal_year(self.company, 2026)
        self.assertEqual(
            JournalEntry.objects.filter(company=self.company, date=date(2027, 1, 1)).count(), 0)

    def test_closing_twice_is_refused(self):
        self._activity_2026()
        closing.close_fiscal_year(self.company, 2026)
        with self.assertRaises(closing.ClosingError):
            closing.close_fiscal_year(self.company, 2026)

    def test_closing_an_empty_year_is_refused(self):
        with self.assertRaises(closing.ClosingError):
            closing.close_fiscal_year(self.company, 2026)

    def test_closing_a_locked_period_is_refused(self):
        self._activity_2026()
        self.company.accounting_lock_date = date(2026, 6, 30)
        self.company.save(update_fields=['accounting_lock_date'])
        with self.assertRaises(closing.ClosingError):
            closing.close_fiscal_year(self.company, 2026)

    def test_reopening_removes_the_entry_and_moves_the_lock_back(self):
        self._activity_2026()
        closing.close_fiscal_year(self.company, 2026)

        removed = closing.reopen_fiscal_year(self.company, 2026)
        self.assertEqual(removed, 1)
        self.company.refresh_from_db()
        self.assertEqual(self.company.accounting_lock_date, date(2025, 12, 31))
        self.assertFalse(closing.is_closed(self.company, 2026))

        # Et l'exercice redevient clôturable.
        _entry, resultat = closing.close_fiscal_year(self.company, 2026)
        self.assertEqual(resultat, Decimal('600.000'))

    def test_loss_is_carried_to_the_result_account_on_the_debit_side(self):
        post_entry(self.company, date(2026, 3, 1),
                   [('61', '900.000', '0.000'), ('532', '0.000', '900.000')])
        entry, resultat = closing.close_fiscal_year(self.company, 2026)
        self.assertEqual(resultat, Decimal('-900.000'))
        self.assertEqual(entry_codes(entry)['120'][0], Decimal('900.000'))

        bilan = reports.balance_sheet(self.company, date(2026, 12, 31))
        self.assertEqual(bilan['resultat_exercice'], Decimal('-900.000'))
        self.assertTrue(bilan['is_balanced'])


class ExternalLedgerTests(TestCase):
    """Quand le grand livre vient d'ailleurs, l'application n'écrit pas par-dessus."""

    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            name='EXTERNE', legal_name='EXTERNE SARL',
            registration_number='RC-EX', tax_id='TAX-EX', external_ledger=True,
        )
        seed_accounts(cls.company)
        cls.tnd = get_tnd_currency()
        cls.contact = Contact.objects.create(company=cls.company, name='Client')

    def test_no_automatic_posting(self):
        from apps.billing.models import Invoice, InvoiceItem

        invoice = Invoice.objects.create(
            company=self.company, contact=self.contact, currency=self.tnd,
            invoice_date=date(2026, 3, 1), due_date=date(2026, 4, 1), status='open')
        InvoiceItem.objects.create(
            invoice=invoice, description='Prestation', quantity=1,
            unit_price=Decimal('100.000'), tax_rate=Decimal('0.19'))

        self.assertFalse(JournalEntry.objects.filter(source_invoice=invoice).exists())

    def test_closing_is_refused(self):
        with self.assertRaises(closing.ClosingError):
            closing.close_fiscal_year(self.company, 2026)


class ClosingApiTests(CompanyAPITestCase):
    BASE = '/api/v1/accounting/closing/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        seed_accounts(cls.company)

    def _activity(self):
        post_entry(self.company, date(2026, 3, 1),
                   [('532', '500.000', '0.000'), ('706', '0.000', '500.000')])

    def test_preview_then_close_then_reopen(self):
        self._activity()

        preview = self.client.get(f'{self.BASE}?year=2026')
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(Decimal(preview.data['resultat']), Decimal('500.000'))

        closed = self.client.post(self.BASE, {'year': 2026}, format='json')
        self.assertEqual(closed.status_code, 201, closed.content)
        self.assertEqual(Decimal(closed.data['resultat']), Decimal('500.000'))
        self.assertEqual(str(closed.data['accounting_lock_date']), '2026-12-31')

        again = self.client.post(self.BASE, {'year': 2026}, format='json')
        self.assertEqual(again.status_code, 400)

        reopened = self.client.delete(f'{self.BASE}?year=2026')
        self.assertEqual(reopened.status_code, 200, reopened.content)
        self.assertEqual(reopened.data['removed'], 1)

    def test_sync_is_refused_on_an_external_ledger(self):
        self.company.external_ledger = True
        self.company.save(update_fields=['external_ledger'])
        response = self.client.post('/api/v1/accounting/sync/')
        self.assertEqual(response.status_code, 400)
        self.assertIn('externe', response.data['error'])


class JournalExportTests(CompanyAPITestCase):
    """Le format d'échange que reprendra le logiciel du cabinet."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        seed_accounts(cls.company)
        cls.tnd = get_tnd_currency()
        cls.contact = Contact.objects.create(company=cls.company, name='Client Export')

    def test_one_row_per_movement_with_everything_needed(self):
        from apps.billing.models import Invoice, InvoiceItem

        invoice = Invoice.objects.create(
            company=self.company, contact=self.contact, currency=self.tnd,
            invoice_date=date(2026, 3, 1), due_date=date(2026, 4, 1), status='open')
        InvoiceItem.objects.create(
            invoice=invoice, description='Prestation', quantity=1,
            unit_price=Decimal('100.000'), tax_rate=Decimal('0.19'))

        export = reports.journal_export(self.company, date(2026, 1, 1), date(2026, 12, 31))
        self.assertTrue(export['totals']['is_balanced'])
        self.assertEqual(export['totals']['debit'], export['totals']['credit'])

        client_line = next(r for r in export['rows'] if r['account_code'] == '411')
        self.assertEqual(client_line['journal'], 'VT')
        self.assertEqual(client_line['partner'], self.contact.get_display_name())
        self.assertEqual(client_line['debit'], Decimal('120.000'))   # 100 HT + 19 TVA + 1 timbre
        self.assertEqual(client_line['date'], date(2026, 3, 1))
        self.assertTrue(client_line['entry_number'])

    def test_export_endpoint_returns_a_spreadsheet(self):
        post_entry(self.company, date(2026, 3, 1),
                   [('532', '500.000', '0.000'), ('706', '0.000', '500.000')])
        response = self.client.get(
            '/api/v1/accounting/reports/export/',
            {'report': 'entries', 'fmt': 'xlsx', 'date_from': '2026-01-01', 'date_to': '2026-12-31'})
        self.assertEqual(response.status_code, 200, response.content[:200])
        self.assertIn('spreadsheet', response['Content-Type'])
