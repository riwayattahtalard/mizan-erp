"""
Tests for the Tunisian accounting engine: balanced postings and report math.
"""
from datetime import date
from decimal import Decimal

from django.test import TestCase

from apps.companies.models import Company
from apps.contacts.models import Contact
from apps.core.money import get_tnd_currency, to_millime
from apps.billing.models import Invoice, InvoiceItem, Payment
from apps.accounting.models import LedgerAccount, JournalEntry, JournalEntryLine
from apps.accounting.chart_of_accounts import TUNISIAN_CHART, class_of, is_reconcile
from apps.accounting.services import posting
from apps.accounting.services import reports


def seed_accounts(company):
    for code, name, statement in TUNISIAN_CHART:
        LedgerAccount.objects.get_or_create(
            company=company, code=code,
            defaults={'name': name, 'statement': statement, 'account_class': class_of(code),
                      'reconcile': is_reconcile(code)},
        )


def post_entry(company, entry_date, lines, label='Écriture de test'):
    """Passe une écriture manuelle équilibrée. ``lines`` = [(code, débit, crédit, partenaire)]."""
    entry = JournalEntry.objects.create(
        company=company, journal='OD', date=entry_date, label=label, is_posted=True)
    for code, debit, credit, *rest in lines:
        JournalEntryLine.objects.create(
            entry=entry, account=LedgerAccount.objects.get(company=company, code=code),
            label=label, debit=Decimal(debit), credit=Decimal(credit),
            partner=rest[0] if rest else None,
        )
    return entry


def rubrique(bilan, side, key):
    """Rubrique ``key`` du côté ``side`` ('actif'/'passif'), ou None si absente."""
    for section in bilan[side]['sections']:
        for row in section['rubriques']:
            if row['key'] == key:
                return row
    return None


class AccountingEngineTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            name='ACME', legal_name='ACME SARL',
            registration_number='RC-ACME', tax_id='TAX-ACME',
        )
        seed_accounts(cls.company)
        cls.tnd = get_tnd_currency()
        cls.contact = Contact.objects.create(company=cls.company, name='Client Test')

        # Invoice: HT 1000, TVA 19% = 190, timbre 1.000 -> TTC 1191.000
        cls.invoice = Invoice.objects.create(
            company=cls.company, contact=cls.contact, currency=cls.tnd,
            invoice_number='F-0001', invoice_date=date(2026, 1, 15), due_date=date(2026, 2, 15),
            status='open',
            subtotal_ht=Decimal('1000.000'), total_tax=Decimal('190.000'),
            fodec_amount=Decimal('0.000'), stamp_duty=Decimal('1.000'),
            total_amount=Decimal('1191.000'),
        )
        InvoiceItem.objects.create(
            invoice=cls.invoice, description='Service', quantity=1,
            unit_price=Decimal('1000.000'), tax_rate=Decimal('0.19'),
            tax_amount=Decimal('190.000'), line_total=Decimal('1000.000'),
        )

    def test_invoice_posts_balanced_entry(self):
        entry = posting.post_invoice(self.invoice)
        self.assertIsNotNone(entry)
        self.assertTrue(entry.is_balanced)
        self.assertEqual(entry.total_debit, Decimal('1191.000'))
        # 411 débité du TTC, 706 crédité du HT (ligne sans article = prestation),
        # 4367 de la TVA, 4369 du timbre.
        codes = {l.account.code: (l.debit, l.credit) for l in entry.lines.all()}
        self.assertEqual(codes['411'][0], Decimal('1191.000'))
        self.assertEqual(codes['706'][1], Decimal('1000.000'))
        self.assertEqual(codes['4367'][1], Decimal('190.000'))
        self.assertEqual(codes['4369'][1], Decimal('1.000'))

    def test_draft_invoice_not_posted(self):
        self.invoice.status = 'draft'
        self.invoice.save()
        self.assertIsNone(posting.post_invoice(self.invoice))
        self.assertFalse(JournalEntry.objects.filter(source_invoice=self.invoice).exists())

    def test_payment_posts_treasury_entry(self):
        payment = Payment.objects.create(
            company=self.company, invoice=self.invoice, contact=self.contact,
            currency=self.tnd, payment_number='P-0001', amount=Decimal('500.000'),
            payment_method='bank_transfer', status='completed', payment_date=date(2026, 1, 20),
        )
        entry = posting.post_payment(payment)
        self.assertTrue(entry.is_balanced)
        codes = {l.account.code: (l.debit, l.credit) for l in entry.lines.all()}
        self.assertEqual(codes['532'][0], Decimal('500.000'))  # bank debited
        self.assertEqual(codes['411'][1], Decimal('500.000'))  # client credited

    def test_vat_declaration(self):
        decl = reports.vat_declaration(self.company, 2026, 1)
        self.assertEqual(decl['invoice_count'], 1)
        self.assertEqual(decl['vat_collected'], Decimal('190.000'))
        self.assertEqual(decl['stamp_duty'], Decimal('1.000'))
        self.assertEqual(decl['total_ttc'], Decimal('1191.000'))
        self.assertEqual(decl['vat_due'], Decimal('190.000'))

    def test_trial_balance_is_balanced(self):
        posting.post_invoice(self.invoice)
        tb = reports.trial_balance(self.company, date(2026, 1, 1), date(2026, 12, 31))
        self.assertTrue(tb['totals']['is_balanced'])
        self.assertEqual(tb['totals']['debit'], tb['totals']['credit'])

    def test_balance_sheet_ties_out(self):
        posting.post_invoice(self.invoice)
        bs = reports.balance_sheet(self.company, date(2026, 12, 31))
        self.assertTrue(bs['is_balanced'])
        self.assertEqual(bs['ecart'], Decimal('0.000'))
        self.assertEqual(bs['total_actif'], bs['total_passif'])
        # La facture TTC 1191 se lit en créance client, le résultat au passif.
        self.assertEqual(rubrique(bs, 'actif', 'clients')['net'], Decimal('1191.000'))
        self.assertEqual(rubrique(bs, 'passif', 'resultat_exercice')['net'], Decimal('1000.000'))

    def test_income_statement_profit(self):
        posting.post_invoice(self.invoice)
        inc = reports.income_statement(self.company, date(2026, 1, 1), date(2026, 12, 31))
        self.assertEqual(inc['total_produits'], Decimal('1000.000'))
        self.assertEqual(inc['resultat_net'], Decimal('1000.000'))
        self.assertEqual(inc['resultat_type'], 'Bénéfice')


class BilanSCETests(TestCase):
    """Bilan au format SCE : bornage du résultat, rubriques, reclassements."""

    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            name='BILAN SARL', legal_name='BILAN SARL',
            registration_number='RC-BIL', tax_id='TAX-BIL',
            fiscal_year_start=date(2026, 1, 1),
        )
        seed_accounts(cls.company)
        cls.client_a = Contact.objects.create(company=cls.company, name='Client A')
        cls.client_b = Contact.objects.create(company=cls.company, name='Client B')

    def test_result_is_bounded_to_the_fiscal_year(self):
        """Le résultat affiché est celui de l'exercice, pas le cumul depuis l'origine."""
        # Exercice 2026 : bénéfice de 1 000. Exercice 2027 : bénéfice de 400.
        post_entry(self.company, date(2026, 3, 10),
                   [('411', '1000.000', '0.000', self.client_a), ('706', '0.000', '1000.000')])
        post_entry(self.company, date(2027, 3, 10),
                   [('411', '400.000', '0.000', self.client_a), ('706', '0.000', '400.000')])

        bs = reports.balance_sheet(self.company, date(2027, 12, 31))
        self.assertEqual(bs['fiscal_year']['start'], date(2027, 1, 1))
        self.assertEqual(bs['resultat_exercice'], Decimal('400.000'))
        self.assertEqual(rubrique(bs, 'passif', 'resultat_exercice')['net'], Decimal('400.000'))
        # Le bénéfice 2026 bascule en résultats reportés, il n'est plus dans le résultat.
        self.assertEqual(rubrique(bs, 'passif', 'resultats_reportes')['net'], Decimal('1000.000'))
        self.assertTrue(bs['is_balanced'])

    def test_previous_year_comparative(self):
        post_entry(self.company, date(2026, 3, 10),
                   [('411', '1000.000', '0.000', self.client_a), ('706', '0.000', '1000.000')])
        post_entry(self.company, date(2027, 3, 10),
                   [('411', '400.000', '0.000', self.client_a), ('706', '0.000', '400.000')])

        bs = reports.balance_sheet(self.company, date(2027, 12, 31))
        self.assertEqual(bs['previous_as_of'], date(2026, 12, 31))
        self.assertEqual(bs['total_actif'], Decimal('1400.000'))
        self.assertEqual(bs['total_actif_prev'], Decimal('1000.000'))
        self.assertEqual(rubrique(bs, 'actif', 'clients')['net_prev'], Decimal('1000.000'))

    def test_credit_client_is_reclassified_to_liabilities(self):
        """Un client créditeur (avance reçue) figure au passif, pas en négatif à l'actif."""
        post_entry(self.company, date(2026, 3, 10),
                   [('411', '1000.000', '0.000', self.client_a), ('706', '0.000', '1000.000')])
        # Avance encaissée du client B : banque débitée, client B créditeur.
        post_entry(self.company, date(2026, 4, 5),
                   [('532', '300.000', '0.000'), ('411', '0.000', '300.000', self.client_b)])

        bs = reports.balance_sheet(self.company, date(2026, 12, 31))
        self.assertEqual(rubrique(bs, 'actif', 'clients')['net'], Decimal('1000.000'))
        self.assertEqual(rubrique(bs, 'passif', 'autres_passifs_courants')['net'], Decimal('300.000'))
        self.assertTrue(bs['is_balanced'])

    def test_depreciation_lands_in_the_amortisation_column(self):
        """Les amortissements viennent en déduction de l'actif brut, jamais au passif."""
        post_entry(self.company, date(2026, 1, 5),
                   [('22', '5000.000', '0.000'), ('532', '0.000', '5000.000')])
        post_entry(self.company, date(2026, 12, 31),
                   [('68', '500.000', '0.000'), ('28', '0.000', '500.000')])

        bs = reports.balance_sheet(self.company, date(2026, 12, 31))
        immo = rubrique(bs, 'actif', 'immo_corporelles')
        self.assertEqual(immo['brut'], Decimal('5000.000'))
        self.assertEqual(immo['amortissements'], Decimal('500.000'))
        self.assertEqual(immo['net'], Decimal('4500.000'))
        self.assertIsNone(rubrique(bs, 'passif', 'autres_passifs_courants'))
        self.assertTrue(bs['is_balanced'])

    def test_credit_bank_becomes_overdraft(self):
        post_entry(self.company, date(2026, 2, 1),
                   [('61', '800.000', '0.000'), ('532', '0.000', '800.000')])
        bs = reports.balance_sheet(self.company, date(2026, 12, 31))
        self.assertIsNone(rubrique(bs, 'actif', 'liquidites'))
        self.assertEqual(rubrique(bs, 'passif', 'concours_bancaires')['net'], Decimal('800.000'))
        self.assertTrue(bs['is_balanced'])

    def test_unknown_account_is_reclassified_not_dropped(self):
        """Un compte hors plan connu est reclassé et signalé, sans casser l'équilibre."""
        LedgerAccount.objects.create(
            company=self.company, code='478', name='Compte d\'attente',
            account_class=4, statement='asset')
        post_entry(self.company, date(2026, 5, 5),
                   [('478', '250.000', '0.000'), ('532', '0.000', '250.000')])

        bs = reports.balance_sheet(self.company, date(2026, 12, 31))
        self.assertTrue(bs['is_balanced'])
        self.assertEqual(rubrique(bs, 'actif', 'autres_actifs_courants')['net'], Decimal('250.000'))

    def test_account_outside_the_chart_is_flagged(self):
        LedgerAccount.objects.create(
            company=self.company, code='999', name='Compte hors plan',
            account_class=9, statement='')
        post_entry(self.company, date(2026, 5, 5),
                   [('999', '120.000', '0.000'), ('532', '0.000', '120.000')])

        bs = reports.balance_sheet(self.company, date(2026, 12, 31))
        self.assertTrue(bs['is_balanced'])
        self.assertEqual([u['code'] for u in bs['unclassified']], ['999'])

    def test_posted_result_account_is_not_double_counted(self):
        """Une écriture de clôture sur le 120 n'ajoute pas un second résultat."""
        post_entry(self.company, date(2026, 3, 10),
                   [('411', '1000.000', '0.000', self.client_a), ('706', '0.000', '1000.000')])
        # Clôture 2026 : solde des produits vers le compte de résultat.
        post_entry(self.company, date(2026, 12, 31),
                   [('706', '1000.000', '0.000'), ('120', '0.000', '1000.000')])

        bs = reports.balance_sheet(self.company, date(2026, 12, 31))
        self.assertTrue(bs['is_balanced'])
        self.assertEqual(bs['total_passif'], Decimal('1000.000'))

    def test_shifted_fiscal_year(self):
        """Exercice décalé : les bornes suivent la date anniversaire de la société."""
        self.company.fiscal_year_start = date(2024, 7, 1)
        self.company.save(update_fields=['fiscal_year_start'])
        post_entry(self.company, date(2026, 5, 10),
                   [('411', '600.000', '0.000', self.client_a), ('706', '0.000', '600.000')])
        post_entry(self.company, date(2026, 9, 10),
                   [('411', '200.000', '0.000', self.client_a), ('706', '0.000', '200.000')])

        bs = reports.balance_sheet(self.company, date(2026, 12, 31))
        self.assertEqual(bs['fiscal_year']['start'], date(2026, 7, 1))
        self.assertEqual(bs['fiscal_year']['end'], date(2027, 6, 30))
        self.assertEqual(bs['resultat_exercice'], Decimal('200.000'))
        self.assertEqual(rubrique(bs, 'passif', 'resultats_reportes')['net'], Decimal('600.000'))

    def test_declared_fiscal_year_wins(self):
        from apps.fiscal.models import FiscalYear
        FiscalYear.objects.create(
            company=self.company, name='2026', start_date=date(2026, 4, 1),
            end_date=date(2027, 3, 31), is_current=True)
        post_entry(self.company, date(2026, 2, 10),
                   [('411', '100.000', '0.000', self.client_a), ('706', '0.000', '100.000')])
        post_entry(self.company, date(2026, 6, 10),
                   [('411', '300.000', '0.000', self.client_a), ('706', '0.000', '300.000')])

        bs = reports.balance_sheet(self.company, date(2026, 12, 31))
        self.assertEqual(bs['fiscal_year']['label'], '2026')
        self.assertEqual(bs['resultat_exercice'], Decimal('300.000'))

    def test_unposted_entries_are_ignored(self):
        entry = post_entry(self.company, date(2026, 3, 10),
                           [('411', '1000.000', '0.000', self.client_a), ('706', '0.000', '1000.000')])
        entry.is_posted = False
        entry.save(update_fields=['is_posted'])
        bs = reports.balance_sheet(self.company, date(2026, 12, 31))
        self.assertEqual(bs['total_actif'], Decimal('0.000'))
        self.assertTrue(bs['is_balanced'])


class MoneyTests(TestCase):
    def test_millime_rounding(self):
        self.assertEqual(to_millime('1.2345'), Decimal('1.235'))
        self.assertEqual(to_millime(None), Decimal('0.000'))

    def test_format_tnd(self):
        from apps.core.money import format_tnd
        self.assertEqual(format_tnd(Decimal('1234.567')), '1 234,567 DT')
        self.assertEqual(format_tnd(Decimal('-50')), '-50,000 DT')
