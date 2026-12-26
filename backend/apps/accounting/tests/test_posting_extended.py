# backend/apps/accounting/tests/test_posting_extended.py
"""
Les trois chantiers qui rendent la comptabilité exploitable par un comptable :

1. le cycle achats, la paie et les notes de frais arrivent au grand livre ;
2. les écritures manuelles (OD) sont saisissables ;
3. une période verrouillée ne bouge plus.
"""
from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.test import TestCase

from apps.companies.models import Company
from apps.contacts.models import Contact
from apps.core.money import get_tnd_currency
from apps.core.tests.crud_base import CompanyAPITestCase
from apps.accounting.chart_of_accounts import TUNISIAN_CHART, class_of, is_reconcile
from apps.accounting.models import LedgerAccount, JournalEntry, JournalEntryLine
from apps.accounting.services import posting, reports
from apps.purchasing.models import PurchaseInvoice, PurchaseInvoiceItem, SupplierPayment


def seed_accounts(company):
    for code, name, statement in TUNISIAN_CHART:
        LedgerAccount.objects.get_or_create(
            company=company, code=code,
            defaults={'name': name, 'statement': statement, 'account_class': class_of(code),
                      'reconcile': is_reconcile(code)},
        )


def entry_codes(entry):
    """{code: (débit, crédit)} d'une écriture, pour des assertions lisibles."""
    return {line.account.code: (line.debit, line.credit) for line in entry.lines.all()}


class PurchaseCyclePostingTests(TestCase):
    """Le grand livre voit enfin les achats."""

    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            name='ACHATS', legal_name='ACHATS SARL',
            registration_number='RC-ACH', tax_id='TAX-ACH',
        )
        seed_accounts(cls.company)
        cls.supplier = Contact.objects.create(
            company=cls.company, name='Fournisseur Alpha', is_supplier=True)

    def _make_purchase(self, unit_cost=Decimal('1000.000'), tax_rate=Decimal('0.19')):
        invoice = PurchaseInvoice.objects.create(
            company=self.company, supplier=self.supplier,
            invoice_number='FA-001', invoice_date=date(2026, 3, 10),
        )
        PurchaseInvoiceItem.objects.create(
            purchase_invoice=invoice, description='Produits', quantity=1,
            unit_cost=unit_cost, tax_rate=tax_rate,
        )
        return PurchaseInvoice.objects.get(pk=invoice.pk)

    def test_purchase_invoice_is_posted_automatically(self):
        invoice = self._make_purchase()
        entry = JournalEntry.objects.get(source_purchase_invoice=invoice)
        self.assertEqual(entry.journal, 'AC')
        self.assertTrue(entry.is_balanced)

        codes = entry_codes(entry)
        self.assertEqual(codes['61'][0], Decimal('1000.000'))    # charge HT (sans article)
        self.assertEqual(codes['4366'][0], Decimal('190.000'))   # TVA déductible
        self.assertEqual(codes['401'][1], Decimal('1190.000'))   # dette fournisseur TTC

    def test_purchase_invoice_carries_the_supplier_on_the_payable_line(self):
        invoice = self._make_purchase()
        entry = JournalEntry.objects.get(source_purchase_invoice=invoice)
        payable = entry.lines.get(account__code='401')
        self.assertEqual(payable.partner_id, self.supplier.id)
        # Sans partenaire, le livre des tiers resterait vide.
        ledger = reports.partner_ledger(self.company, date(2026, 1, 1), date(2026, 12, 31))
        self.assertIn(self.supplier.name, [row['partner'] for row in ledger['rows']])

    def test_adding_a_line_repost_the_entry(self):
        invoice = self._make_purchase()
        PurchaseInvoiceItem.objects.create(
            purchase_invoice=invoice, description='Complément', quantity=1,
            unit_cost=Decimal('500.000'), tax_rate=Decimal('0.19'),
        )
        entry = JournalEntry.objects.get(source_purchase_invoice=invoice)
        self.assertEqual(entry_codes(entry)['401'][1], Decimal('1785.000'))

    def test_supplier_payment_with_withholding(self):
        invoice = self._make_purchase()
        payment = SupplierPayment.objects.create(
            company=self.company, supplier=self.supplier, purchase_invoice=invoice,
            amount=Decimal('1190.000'), withholding_amount=Decimal('11.900'),
            payment_method='bank_transfer', payment_date=date(2026, 4, 5),
        )
        entry = JournalEntry.objects.get(source_supplier_payment=payment)
        self.assertTrue(entry.is_balanced)

        codes = entry_codes(entry)
        self.assertEqual(codes['401'][0], Decimal('1190.000'))   # dette soldée en totalité
        self.assertEqual(codes['532'][1], Decimal('1178.100'))   # net versé
        self.assertEqual(codes['4362'][1], Decimal('11.900'))    # RS à reverser au Trésor

    def test_cancelled_purchase_invoice_drops_its_entry(self):
        invoice = self._make_purchase()
        self.assertTrue(JournalEntry.objects.filter(source_purchase_invoice=invoice).exists())
        invoice.status = 'cancelled'
        invoice.save()
        self.assertFalse(JournalEntry.objects.filter(source_purchase_invoice=invoice).exists())

    def test_trial_balance_is_balanced_with_purchases(self):
        self._make_purchase()
        trial = reports.trial_balance(self.company, date(2026, 1, 1), date(2026, 12, 31))
        self.assertTrue(trial['totals']['is_balanced'])


class PayrollPostingTests(TestCase):
    """La paie du mois arrive au grand livre à la clôture, pas avant."""

    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            name='PAIE', legal_name='PAIE SARL',
            registration_number='RC-PAIE', tax_id='TAX-PAIE',
        )
        seed_accounts(cls.company)

    def _make_period_with_payslip(self):
        from apps.hr.models import Employee, PayrollPeriod, Payslip

        employee = Employee.objects.create(
            company=self.company, first_name='Ali', last_name='Ben Salah',
            hire_date=date(2024, 1, 1), base_salary=Decimal('1000.000'),
        )
        period = PayrollPeriod.objects.create(
            company=self.company, year=2026, month=5, payment_date=date(2026, 5, 31))
        Payslip.objects.create(
            company=self.company, period=period, employee=employee,
            gross_salary=Decimal('1000.000'),
            employee_contributions=Decimal('91.800'),
            employer_contributions=Decimal('165.700'),
            income_tax=Decimal('50.000'),
            net_salary=Decimal('858.200'),
            total_cost=Decimal('1165.700'),
        )
        return period

    def test_open_period_is_not_posted(self):
        period = self._make_period_with_payslip()
        self.assertFalse(JournalEntry.objects.filter(source_payroll_period=period).exists())

    def test_closed_period_posts_the_payroll_entry(self):
        period = self._make_period_with_payslip()
        period.status = 'closed'
        period.save()

        entry = JournalEntry.objects.get(source_payroll_period=period)
        self.assertTrue(entry.is_balanced)
        codes = entry_codes(entry)
        self.assertEqual(codes['64'][0], Decimal('1165.700'))    # brut + charges patronales
        self.assertEqual(codes['425'][1], Decimal('858.200'))    # net à payer
        self.assertEqual(codes['432'][1], Decimal('257.500'))    # CNSS salariale + patronale
        self.assertEqual(codes['4362'][1], Decimal('50.000'))    # IRPP retenu

    def test_reopening_the_period_removes_the_entry(self):
        period = self._make_period_with_payslip()
        period.status = 'closed'
        period.save()
        period.status = 'open'
        period.save()
        self.assertFalse(JournalEntry.objects.filter(source_payroll_period=period).exists())


class ExpensePostingTests(TestCase):
    """Une note de frais validée est une charge ; en attente, ce n'est qu'une demande."""

    @classmethod
    def setUpTestData(cls):
        from apps.users.models import User

        cls.company = Company.objects.create(
            name='FRAIS', legal_name='FRAIS SARL',
            registration_number='RC-FR', tax_id='TAX-FR',
        )
        seed_accounts(cls.company)
        cls.user = User.objects.create_user(
            username='agent-frais', email='agent@example.com', password='pw',
            default_company=cls.company)

    def _make_expense(self, status='approved', payment_method='personal'):
        from apps.projects.models import Expense, ExpenseCategory

        category, _ = ExpenseCategory.objects.get_or_create(
            company=self.company, code='CARB', defaults={'name': 'Carburant'})
        return Expense.objects.create(
            company=self.company, user=self.user, category=category,
            date=date(2026, 6, 12), description='Plein',
            amount_ht=Decimal('100.000'), tax_amount=Decimal('19.000'),
            amount_ttc=Decimal('119.000'),
            payment_method=payment_method, status=status,
        )

    def test_submitted_expense_is_not_posted(self):
        expense = self._make_expense(status='submitted')
        self.assertFalse(JournalEntry.objects.filter(source_expense=expense).exists())

    def test_approved_personal_expense_is_a_debt_to_the_employee(self):
        expense = self._make_expense()
        entry = JournalEntry.objects.get(source_expense=expense)
        self.assertEqual(entry.journal, 'OD')
        codes = entry_codes(entry)
        self.assertEqual(codes['62'][0], Decimal('100.000'))
        self.assertEqual(codes['4366'][0], Decimal('19.000'))
        self.assertEqual(codes['4257'][1], Decimal('119.000'))

    def test_company_card_expense_hits_the_bank(self):
        expense = self._make_expense(payment_method='company_card')
        entry = JournalEntry.objects.get(source_expense=expense)
        self.assertEqual(entry.journal, 'BQ')
        self.assertEqual(entry_codes(entry)['532'][1], Decimal('119.000'))

    def test_rejected_expense_loses_its_entry(self):
        expense = self._make_expense()
        expense.status = 'rejected'
        expense.save()
        self.assertFalse(JournalEntry.objects.filter(source_expense=expense).exists())


class ManualJournalEntryApiTests(CompanyAPITestCase):
    """La saisie d'opérations diverses : le geste de base du comptable."""

    BASE = '/api/v1/accounting/journal-entries/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        seed_accounts(cls.company)
        cls.tnd = get_tnd_currency()

    def _account(self, code):
        return LedgerAccount.objects.get(company=self.company, code=code).id

    def _payload(self, **overrides):
        payload = {
            'journal': 'OD',
            'date': '2026-07-31',
            'label': "Dotation aux amortissements",
            'reference': 'OD-AMORT',
            'lines': [
                {'account': self._account('68'), 'label': 'Dotation', 'debit': '500.000', 'credit': '0.000'},
                {'account': self._account('28'), 'label': 'Amortissement', 'debit': '0.000', 'credit': '500.000'},
            ],
        }
        payload.update(overrides)
        return payload

    def test_accountant_can_post_an_adjustment(self):
        response = self.client.post(self.BASE, self._payload(), format='json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertTrue(response.data['entry_number'].startswith('OD-2026-'))
        self.assertFalse(response.data['is_generated'])

        entry = JournalEntry.objects.get(pk=response.data['id'])
        self.assertTrue(entry.is_balanced)
        self.assertEqual(entry.company_id, self.company.id)
        self.assertEqual(entry.lines.count(), 2)

    def test_entry_and_lines_are_written_in_one_transaction(self):
        """
        Une écriture ne doit jamais exister sans ses lignes.

        ``ATOMIC_REQUESTS`` n'est pas activé : sans transaction explicite,
        l'en-tête était validé en base avant ses lignes, et le grand livre
        exposait une écriture **déséquilibrée** le temps que les lignes
        suivent — une balance fausse, exactement ce que la partie double doit
        rendre impossible. Un incident au mauvais moment la laissait ainsi
        pour de bon.

        On simule cet incident sur la deuxième ligne : rien ne doit subsister.
        """
        from unittest.mock import patch as mock_patch

        from apps.accounting.serializers import JournalEntrySerializer

        avant = JournalEntry.objects.count()
        vraie_ecriture = JournalEntrySerializer._write_lines

        def echouer_sur_la_seconde(self, entry, lines):
            vraie_ecriture(self, entry, lines[:1])
            raise RuntimeError('incident pendant l\'écriture des lignes')

        with mock_patch.object(JournalEntrySerializer, '_write_lines',
                               echouer_sur_la_seconde):
            with self.assertRaises(RuntimeError):
                self.client.post(self.BASE, self._payload(), format='json')

        self.assertEqual(JournalEntry.objects.count(), avant)
        self.assertFalse(
            JournalEntryLine.objects.filter(entry__company=self.company).exists())

    def test_unbalanced_entry_is_refused(self):
        payload = self._payload()
        payload['lines'][1]['credit'] = '400.000'
        response = self.client.post(self.BASE, payload, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('déséquilibrée', str(response.data).lower())

    def test_single_line_entry_is_refused(self):
        payload = self._payload()
        payload['lines'] = payload['lines'][:1]
        response = self.client.post(self.BASE, payload, format='json')
        self.assertEqual(response.status_code, 400)

    def test_line_cannot_be_debit_and_credit_at_once(self):
        payload = self._payload()
        payload['lines'][0]['credit'] = '500.000'
        payload['lines'][1]['debit'] = '500.000'
        response = self.client.post(self.BASE, payload, format='json')
        self.assertEqual(response.status_code, 400)

    def test_account_from_another_company_is_refused(self):
        seed_accounts(self.other_company)
        foreign = LedgerAccount.objects.get(company=self.other_company, code='68')
        payload = self._payload()
        payload['lines'][0]['account'] = foreign.id
        response = self.client.post(self.BASE, payload, format='json')
        self.assertEqual(response.status_code, 400)

    def test_manual_entry_can_be_edited_and_deleted(self):
        created = self.client.post(self.BASE, self._payload(), format='json')
        entry_id = created.data['id']

        patched = self.client.patch(f'{self.BASE}{entry_id}/', {'label': 'Dotation corrigée'},
                                    format='json')
        self.assertEqual(patched.status_code, 200, patched.content)
        self.assertEqual(patched.data['label'], 'Dotation corrigée')

        deleted = self.client.delete(f'{self.BASE}{entry_id}/')
        self.assertEqual(deleted.status_code, 204)

    def test_generated_entry_is_read_only(self):
        from apps.billing.models import Invoice, InvoiceItem

        contact = Contact.objects.create(company=self.company, name='Client')
        invoice = Invoice.objects.create(
            company=self.company, contact=contact, currency=self.tnd,
            invoice_date=date(2026, 7, 1), due_date=date(2026, 8, 1), status='open')
        InvoiceItem.objects.create(
            invoice=invoice, description='Prestation', quantity=1,
            unit_price=Decimal('100.000'), tax_rate=Decimal('0.19'))

        entry = JournalEntry.objects.get(source_invoice=invoice)
        patched = self.client.patch(f'{self.BASE}{entry.id}/', {'label': 'Bidouille'},
                                    format='json')
        self.assertEqual(patched.status_code, 400)
        self.assertEqual(self.client.delete(f'{self.BASE}{entry.id}/').status_code, 400)

    def test_tenant_isolation(self):
        foreign = JournalEntry.objects.create(
            company=self.other_company, journal='OD', date=date(2026, 7, 1), label='Étrangère')
        self.assertEqual(self.client.get(f'{self.BASE}{foreign.id}/').status_code, 404)


class AccountingLockTests(CompanyAPITestCase):
    """Ce qui est déclaré ne bouge plus."""

    BASE = '/api/v1/accounting/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        seed_accounts(cls.company)
        cls.tnd = get_tnd_currency()
        cls.contact = Contact.objects.create(company=cls.company, name='Client Verrou')

    def _lock(self, day):
        response = self.client.post(f'{self.BASE}lock/', {'lock_date': day}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.company.refresh_from_db()

    def _manual_payload(self, day):
        return {
            'journal': 'OD', 'date': day, 'label': 'Régularisation',
            'lines': [
                {'account': LedgerAccount.objects.get(company=self.company, code='68').id,
                 'debit': '10.000', 'credit': '0.000'},
                {'account': LedgerAccount.objects.get(company=self.company, code='28').id,
                 'debit': '0.000', 'credit': '10.000'},
            ],
        }

    def test_lock_date_round_trip(self):
        self.assertIsNone(self.client.get(f'{self.BASE}lock/').data['lock_date'])
        self._lock('2026-06-30')
        self.assertEqual(str(self.client.get(f'{self.BASE}lock/').data['lock_date']), '2026-06-30')
        self.client.post(f'{self.BASE}lock/', {'lock_date': None}, format='json')
        self.company.refresh_from_db()
        self.assertIsNone(self.company.accounting_lock_date)

    def test_entry_inside_the_locked_period_is_refused(self):
        self._lock('2026-06-30')
        response = self.client.post(f'{self.BASE}journal-entries/',
                                    self._manual_payload('2026-06-15'), format='json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('verrouillée', str(response.data).lower())

    def test_entry_after_the_lock_is_accepted(self):
        self._lock('2026-06-30')
        response = self.client.post(f'{self.BASE}journal-entries/',
                                    self._manual_payload('2026-07-01'), format='json')
        self.assertEqual(response.status_code, 201, response.content)

    def test_existing_entry_in_a_locked_period_cannot_be_touched(self):
        created = self.client.post(f'{self.BASE}journal-entries/',
                                   self._manual_payload('2026-06-15'), format='json')
        self.assertEqual(created.status_code, 201)
        self._lock('2026-06-30')

        entry_id = created.data['id']
        self.assertEqual(
            self.client.patch(f'{self.BASE}journal-entries/{entry_id}/',
                              {'label': 'Modifiée'}, format='json').status_code, 400)
        self.assertEqual(
            self.client.delete(f'{self.BASE}journal-entries/{entry_id}/').status_code, 400)
        self.assertTrue(JournalEntry.objects.filter(pk=entry_id).exists())

    def test_model_level_lock_cannot_be_bypassed(self):
        self.company.accounting_lock_date = date(2026, 6, 30)
        self.company.save(update_fields=['accounting_lock_date'])
        with self.assertRaises(ValidationError):
            JournalEntry.objects.create(
                company=self.company, journal='OD', date=date(2026, 6, 1), label='Contournement')

    def test_a_document_in_a_locked_period_does_not_break_the_business_flow(self):
        """La comptabilisation échoue en silence : la facture, elle, est enregistrée."""
        from apps.billing.models import Invoice, InvoiceItem

        self.company.accounting_lock_date = date(2026, 6, 30)
        self.company.save(update_fields=['accounting_lock_date'])

        invoice = Invoice.objects.create(
            company=self.company, contact=self.contact, currency=self.tnd,
            invoice_date=date(2026, 6, 10), due_date=date(2026, 7, 10), status='open')
        InvoiceItem.objects.create(
            invoice=invoice, description='Prestation', quantity=1,
            unit_price=Decimal('100.000'), tax_rate=Decimal('0.19'))

        self.assertTrue(Invoice.objects.filter(pk=invoice.pk).exists())
        self.assertFalse(JournalEntry.objects.filter(source_invoice=invoice).exists())

        # Et le diagnostic le signale au lieu de le laisser passer inaperçu.
        status_report = self.client.get(f'{self.BASE}journal-status/')
        rows = {row['key']: row['count'] for row in status_report.data['rows']}
        self.assertEqual(rows['invoices'], 1)
        self.assertEqual(str(status_report.data['accounting_lock_date']), '2026-06-30')


class AutoPostGuardsTests(TestCase):
    """Les deux façons de contourner la comptabilisation, et pourquoi elles sont fermées."""

    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            name='GARDE', legal_name='GARDE SARL',
            registration_number='RC-GA', tax_id='TAX-GA',
        )
        seed_accounts(cls.company)
        cls.supplier = Contact.objects.create(
            company=cls.company, name='Fournisseur', is_supplier=True)

    def _purchase(self, day=date(2026, 3, 10)):
        invoice = PurchaseInvoice.objects.create(
            company=self.company, supplier=self.supplier,
            invoice_number=f'FA-{day.isoformat()}', invoice_date=day)
        PurchaseInvoiceItem.objects.create(
            purchase_invoice=invoice, description='Achat', quantity=1,
            unit_cost=Decimal('100.000'), tax_rate=Decimal('0.19'))
        return invoice

    def test_bulk_import_does_not_generate_competing_entries(self):
        """L'import Odoo écrit ses propres écritures : l'app ne doit pas doubler."""
        with posting.auto_post_disabled():
            invoice = self._purchase()
        self.assertFalse(JournalEntry.objects.filter(source_purchase_invoice=invoice).exists())
        # L'interrupteur est bien rétabli en sortie du bloc.
        other = self._purchase(date(2026, 4, 10))
        self.assertTrue(JournalEntry.objects.filter(source_purchase_invoice=other).exists())

    def test_deleting_a_document_cannot_erase_a_locked_entry(self):
        """La cascade en base ne doit pas court-circuiter le verrou de période."""
        invoice = self._purchase()
        self.assertTrue(JournalEntry.objects.filter(source_purchase_invoice=invoice).exists())

        self.company.accounting_lock_date = date(2026, 3, 31)
        self.company.save(update_fields=['accounting_lock_date'])

        # Le refus casse la transaction de suppression : on l'isole, comme le
        # fait la couche API, pour pouvoir constater que rien n'a bougé.
        with self.assertRaises(ValidationError):
            with transaction.atomic():
                invoice.delete()
        self.assertTrue(PurchaseInvoice.objects.filter(pk=invoice.pk).exists())
        self.assertTrue(JournalEntry.objects.filter(source_purchase_invoice=invoice).exists())

    def test_api_refusal_is_explained_not_a_server_error(self):
        """Depuis l'API, le refus doit être un 400 lisible."""
        from apps.core.tests.crud_base import make_admin
        from rest_framework.test import APIClient

        invoice = self._purchase()
        self.company.accounting_lock_date = date(2026, 3, 31)
        self.company.save(update_fields=['accounting_lock_date'])

        client = APIClient()
        client.force_authenticate(user=make_admin(self.company, 'admin-verrou'))
        client.defaults['HTTP_X_COMPANY_ID'] = str(self.company.id)

        response = client.delete(f'/api/v1/purchasing/invoices/{invoice.id}/')
        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn('verrouillée', str(response.data).lower())

    def test_document_outside_the_lock_stays_deletable(self):
        self._purchase()
        recent = self._purchase(date(2026, 7, 10))
        self.company.accounting_lock_date = date(2026, 3, 31)
        self.company.save(update_fields=['accounting_lock_date'])

        recent.delete()
        self.assertFalse(PurchaseInvoice.objects.filter(pk=recent.pk).exists())


class JournalStatusTests(CompanyAPITestCase):
    """Le comptable doit savoir ce qui manque au grand livre."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.tnd = get_tnd_currency()
        cls.contact = Contact.objects.create(company=cls.company, name='Client Diag')

    def test_unposted_documents_are_reported_when_the_chart_is_missing(self):
        from apps.billing.models import Invoice, InvoiceItem

        invoice = Invoice.objects.create(
            company=self.company, contact=self.contact, currency=self.tnd,
            invoice_date=date(2026, 2, 1), due_date=date(2026, 3, 1), status='open')
        InvoiceItem.objects.create(
            invoice=invoice, description='Prestation', quantity=1,
            unit_price=Decimal('100.000'), tax_rate=Decimal('0.19'))

        response = self.client.get('/api/v1/accounting/journal-status/')
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data['chart_seeded'])
        self.assertEqual(response.data['total_unposted'], 1)

    def test_sync_recovers_everything_once_the_chart_exists(self):
        from apps.billing.models import Invoice, InvoiceItem

        invoice = Invoice.objects.create(
            company=self.company, contact=self.contact, currency=self.tnd,
            invoice_date=date(2026, 2, 1), due_date=date(2026, 3, 1), status='open')
        InvoiceItem.objects.create(
            invoice=invoice, description='Prestation', quantity=1,
            unit_price=Decimal('100.000'), tax_rate=Decimal('0.19'))

        seed_accounts(self.company)
        synced = self.client.post('/api/v1/accounting/sync/')
        self.assertEqual(synced.status_code, 200, synced.content)
        self.assertEqual(synced.data['posted_invoices'], 1)
        self.assertEqual(
            self.client.get('/api/v1/accounting/journal-status/').data['total_unposted'], 0)
