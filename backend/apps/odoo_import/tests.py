"""Import Odoo : correspondances, réparation en place des données importées,
lettrage et état des impayés par équipe (PV)."""
from datetime import date
from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase

from apps.accounting import chart_of_accounts as coa
from apps.accounting.management.commands import post_company_journal  # noqa: F401
from apps.accounting.models import JournalEntry, JournalEntryLine
from apps.accounting.services import posting, reports
from apps.accounting.services.lettering import letter_company
from apps.accounting.tests.test_coherence_modules import seed_accounts
from apps.billing.models import Invoice, InvoiceItem, Payment
from apps.companies.models import Company
from apps.contacts.models import Contact
from apps.core.money import get_tnd_currency
from apps.odoo_import.mapping import payment_method_for_journal, withholding_rate_from_journal
from apps.odoo_import.models import OdooRef

D = Decimal
ZERO = D('0.000')


class MappingTests(TestCase):
    def test_journaux_odoo_vers_modes_de_paiement(self):
        self.assertEqual(payment_method_for_journal('Espèces (TND)'), 'cash')
        self.assertEqual(payment_method_for_journal('Chèque (TND)'), 'check')
        self.assertEqual(payment_method_for_journal('Traite (TND)'), 'traite')
        self.assertEqual(payment_method_for_journal('Virement (TND)'), 'bank_transfer')
        self.assertEqual(payment_method_for_journal('Banque (TND)'), 'bank_transfer')
        self.assertEqual(payment_method_for_journal('Retenue à la source sur marché 1.5% (TND)'), 'other')
        self.assertEqual(withholding_rate_from_journal('Retenue à la source sur marché 1.5% (TND)'), D('1.5'))


class ImportedDataTestCase(TestCase):
    """Reproduit l'état laissé par l'ancien import : TVA + timbre dans
    ``total_tax``, écritures en masse sans tiers ni lettrage."""

    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(name='REPARE', registration_number='RC-R', tax_id='TX-R')
        seed_accounts(cls.company)
        cls.client_ = Contact.objects.create(company=cls.company, name='Client Odoo', is_customer=True)

    def setUp(self):
        posting.AUTO_POST_ENABLED = False
        self.addCleanup(setattr, posting, 'AUTO_POST_ENABLED', True)

    def imported_invoice(self, odoo_id, ht=D('100.000'), vat=D('19.000'), stamp=D('1.000'), paid=True,
                         day=date(2026, 3, 2)):
        ttc = ht + vat + stamp
        inv = Invoice.objects.create(
            company=self.company, contact=self.client_, currency=get_tnd_currency(),
            invoice_number=f'26/{odoo_id:06d}', invoice_date=day, due_date=day, status='open')
        InvoiceItem.objects.create(invoice=inv, description='L', quantity=1, unit_price=ht,
                                   tax_rate=D('0.19'))
        OdooRef.objects.create(company=self.company, odoo_model='account.invoice', odoo_id=odoo_id,
                               target_model='billing.Invoice', target_id=inv.pk)
        if paid:
            pay = Payment.objects.create(
                company=self.company, invoice=inv, contact=self.client_, currency=get_tnd_currency(),
                payment_number=f'PAY{odoo_id}', amount=ttc, payment_date=day,
                payment_method='bank_transfer', status='completed')
            OdooRef.objects.create(company=self.company, odoo_model='account.payment', odoo_id=odoo_id,
                                   target_model='billing.Payment', target_id=pay.pk)
        # Montants tels que l'ancien import les écrivait (après tout recalcul).
        Invoice.objects.filter(pk=inv.pk).update(
            subtotal_ht=ht, total_tax=vat + stamp, stamp_duty=ZERO, total_amount=ttc,
            paid_amount=ttc if paid else ZERO, remaining_amount=ZERO if paid else ttc,
            status='paid' if paid else 'open')
        return Invoice.objects.get(pk=inv.pk)

    def bulk_post(self):
        call_command('post_company_journal', '--company', str(self.company.id), stdout=StringIO())
        # Ancien état : la comptabilisation en masse ne posait pas le tiers.
        JournalEntryLine.objects.filter(entry__company=self.company).update(partner=None)

    def repair(self, odoo=None):
        out = StringIO()
        if odoo is None:
            call_command('repair_odoo_import', '--company', str(self.company.id), '--skip-odoo', stdout=out)
        else:
            with patch('apps.odoo_import.management.commands.repair_odoo_import.Command._odoo_data',
                       return_value=odoo):
                call_command('repair_odoo_import', '--company', str(self.company.id),
                             '--url', 'x', '--db', 'x', '--user', 'x', '--password', 'x', stdout=out)
        return out.getvalue()

    def account_balance(self, code):
        lines = JournalEntryLine.objects.filter(entry__company=self.company, account__code=code)
        return sum((l.credit - l.debit for l in lines), ZERO)


class RepairTests(ImportedDataTestCase):
    def test_timbre_sorti_de_la_tva_facture_et_ecriture(self):
        inv = self.imported_invoice(1)
        self.bulk_post()
        self.assertEqual(self.account_balance(coa.ACC_VAT_COLLECTED), D('20.000'))  # gonflée
        self.repair()
        inv.refresh_from_db()
        self.assertEqual((inv.total_tax, inv.stamp_duty, inv.total_amount),
                         (D('19.000'), D('1.000'), D('120.000')))
        self.assertEqual(self.account_balance(coa.ACC_VAT_COLLECTED), D('19.000'))
        self.assertEqual(self.account_balance(coa.ACC_STAMP_DUTY), D('1.000'))
        for e in JournalEntry.objects.filter(company=self.company):
            self.assertTrue(e.is_balanced, e.entry_number)

    def test_tiers_et_lettrage_puis_idempotence(self):
        self.imported_invoice(1)                       # soldée
        open_inv = self.imported_invoice(2, paid=False)
        self.bulk_post()
        self.repair()
        clients = JournalEntryLine.objects.filter(entry__company=self.company, account__code=coa.ACC_CLIENTS)
        self.assertFalse(clients.filter(partner=None).exists())
        self.assertEqual(clients.filter(reconciled=True).count(), 2)   # facture 1 + son règlement
        aged = reports.aged_balance(self.company, date(2026, 12, 31))
        self.assertEqual(aged['totals']['total'], open_inv.total_amount)
        self.assertEqual(aged['totals']['d90_plus'], open_inv.total_amount)
        self.assertIn('0', self.repair().split('lettrées')[-1])  # seconde passe : rien
        self.assertEqual(self.account_balance(coa.ACC_STAMP_DUTY), D('2.000'))

    def test_reglements_relus_d_odoo(self):
        cash = self.imported_invoice(1)
        rs = self.imported_invoice(2)
        draft = self.imported_invoice(3)
        self.bulk_post()
        self.repair({
            'payments': {1: {'state': 'posted', 'journal': 'Espèces (TND)'},
                         2: {'state': 'reconciled', 'journal': 'Retenue à la source sur marché 1.5% (TND)'},
                         3: {'state': 'draft', 'journal': 'Banque (TND)'}},
            'invoice_teams': {1: 'Est', 2: 'Ouest', 3: 'Centre'},
            'partner_teams': {}, 'products': {}, 'sites': {},
        })
        p1, p2, p3 = (Payment.objects.get(invoice=i) for i in (cash, rs, draft))
        self.assertEqual(p1.payment_method, 'cash')
        e1 = JournalEntry.objects.get(source_payment=p1)
        self.assertEqual(e1.journal, 'CA')
        self.assertTrue(e1.lines.filter(account__code=coa.ACC_CASH).exists())
        self.assertEqual(p2.withholding_amount, p2.amount)
        self.assertTrue(JournalEntry.objects.get(source_payment=p2).lines
                        .filter(account__code=coa.ACC_WHT_SUFFERED, debit=p2.amount).exists())
        self.assertEqual(p3.status, 'cancelled')
        self.assertFalse(JournalEntry.objects.filter(source_payment=p3).exists())
        self.assertEqual(Invoice.objects.get(pk=cash.pk).sales_team, 'Est')

    def test_facture_fictive_de_paiement_sans_facture_annulee(self):
        ph = self.imported_invoice(7)
        Invoice.objects.filter(pk=ph.pk).update(notes='Paiement sans facture (import Odoo)')
        self.bulk_post()
        self.repair()
        self.assertEqual(Invoice.objects.get(pk=ph.pk).status, 'cancelled')
        self.assertFalse(JournalEntry.objects.filter(source_invoice=ph).exists())
        # Le paiement reste : une avance au crédit du client, plus un faux CA.
        self.assertEqual(self.account_balance(coa.ACC_CLIENTS), D('120.000'))
        self.assertEqual(self.account_balance(coa.ACC_SALES_GOODS), ZERO)


class LiveLetteringTests(TestCase):
    """Le lettrage suit les règlements saisis dans Mizan."""

    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(name='LETTRE', registration_number='RC-L', tax_id='TX-L')
        seed_accounts(cls.company)
        cls.client_ = Contact.objects.create(company=cls.company, name='Client', is_customer=True)

    def test_reglement_complet_lettre_puis_annulation_delettre(self):
        inv = Invoice.objects.create(company=self.company, contact=self.client_, currency=get_tnd_currency(),
                                     invoice_date=date(2026, 5, 4), due_date=date(2026, 6, 3), status='open')
        InvoiceItem.objects.create(invoice=inv, description='L', quantity=1, unit_price=D('100.000'),
                                   tax_rate=D('0.19'))
        inv.refresh_from_db()

        def line():  # l'écriture de la facture est recréée à chaque règlement
            return JournalEntryLine.objects.get(entry__source_invoice=inv, account__code=coa.ACC_CLIENTS)
        self.assertEqual(line().due_date, date(2026, 6, 3))
        pay = Payment.objects.create(company=self.company, invoice=inv, contact=self.client_,
                                     currency=get_tnd_currency(), amount=inv.total_amount,
                                     payment_date=date(2026, 5, 20), status='completed')
        inv.refresh_from_db()
        self.assertEqual(inv.remaining_amount, ZERO)
        self.assertTrue(line().reconciled)
        pay.status = 'cancelled'
        pay.save()
        self.assertFalse(line().reconciled)


class UnpaidByTeamTests(ImportedDataTestCase):
    def test_impayes_ranges_par_equipe_de_la_facture(self):
        a = self.imported_invoice(1, paid=False)
        b = self.imported_invoice(2, paid=False)
        self.imported_invoice(3)  # soldée : absente
        Invoice.objects.filter(pk=a.pk).update(sales_team='Est', total_tax=D('19.000'), stamp_duty=D('1.000'))
        Invoice.objects.filter(pk=b.pk).update(sales_team='Ouest')
        data = reports.unpaid_by_team(self.company)
        self.assertEqual([t['team'] for t in data['rows']], ['Est', 'Ouest'])
        est_ = data['rows'][0]
        self.assertEqual((est_['count'], est_['remaining'], est_['tva'], est_['stamp']),
                         (1, D('120.000'), D('19.000'), D('1.000')))
        self.assertEqual(data['totals']['remaining'], D('240.000'))


class NumberingNewInvoiceTeamTests(ImportedDataTestCase):
    def test_nouvelle_facture_prend_l_equipe_du_client_ou_de_sa_derniere_facture(self):
        old = self.imported_invoice(1)
        Invoice.objects.filter(pk=old.pk).update(sales_team='Centre')
        posting.AUTO_POST_ENABLED = True
        inv = Invoice.objects.create(company=self.company, contact=self.client_, currency=get_tnd_currency(),
                                     invoice_date=date(2026, 12, 1), status='draft')
        self.assertEqual(inv.sales_team, 'Centre')
