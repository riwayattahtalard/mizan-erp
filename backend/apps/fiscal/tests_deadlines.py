# backend/apps/fiscal/tests_deadlines.py
"""Tests du calendrier des échéances légales (apps.fiscal.deadlines)."""
from datetime import date, datetime, timezone as dt_timezone

from django.test import TestCase

from apps.companies.models import Company
from apps.fiscal.deadlines import upcoming_obligations
from apps.fiscal.models import ObligationFiling


def _obligation(result, code, period_key):
    for item in result['obligations']:
        if item['code'] == code and item['period_key'] == period_key:
            return item
    return None


class FiscalDeadlinesTests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(
            name='Test SARL', legal_name='Test SARL',
            registration_number='RC-1', tax_id='1234567/A/M/000',
        )
        # Dossier ouvert bien avant la fenêtre testée : le plancher historique
        # ne doit pas masquer les échéances.
        Company.objects.filter(pk=self.company.pk).update(
            created_at=datetime(2024, 1, 1, tzinfo=dt_timezone.utc)
        )
        self.company.refresh_from_db()

    def test_monthly_deadline_is_the_28th_for_a_company(self):
        result = upcoming_obligations(
            self.company, as_of=date(2026, 7, 20), with_amounts=False,
        )
        june = _obligation(result, 'monthly_tax', '2026-06')
        self.assertEqual(june['due_date'], '2026-07-28')
        self.assertEqual(june['status'], 'upcoming')
        self.assertEqual(june['days_left'], 8)

    def test_monthly_deadline_is_the_15th_for_an_individual(self):
        self.company.taxpayer_type = 'physique'
        self.company.save(update_fields=['taxpayer_type'])
        result = upcoming_obligations(
            self.company, as_of=date(2026, 7, 10), with_amounts=False,
        )
        self.assertEqual(_obligation(result, 'monthly_tax', '2026-06')['due_date'], '2026-07-15')

    def test_urgent_then_overdue(self):
        # J-3 : urgent.
        result = upcoming_obligations(self.company, as_of=date(2026, 7, 25), with_amounts=False)
        self.assertEqual(_obligation(result, 'monthly_tax', '2026-06')['status'], 'urgent')
        # Lendemain de la date limite : en retard.
        result = upcoming_obligations(self.company, as_of=date(2026, 7, 29), with_amounts=False)
        item = _obligation(result, 'monthly_tax', '2026-06')
        self.assertEqual(item['status'], 'overdue')
        self.assertEqual(item['days_left'], -1)
        self.assertFalse(result['summary']['is_compliant'])

    def test_marking_a_filing_clears_the_alert(self):
        before = upcoming_obligations(self.company, as_of=date(2026, 7, 29), with_amounts=False)
        self.assertEqual(_obligation(before, 'monthly_tax', '2026-06')['status'], 'overdue')

        ObligationFiling.objects.create(
            company=self.company, code='monthly_tax', period_key='2026-06',
            due_date=date(2026, 7, 28), filed_at=date(2026, 7, 26),
        )
        after = upcoming_obligations(self.company, as_of=date(2026, 7, 29), with_amounts=False)
        item = _obligation(after, 'monthly_tax', '2026-06')
        self.assertEqual(item['status'], 'filed')
        self.assertEqual(item['filed_at'], '2026-07-26')
        self.assertEqual(after['summary']['overdue'], before['summary']['overdue'] - 1)

    def test_a_company_up_to_date_is_flagged_compliant(self):
        as_of = date(2026, 7, 29)
        pending = upcoming_obligations(self.company, as_of=as_of, with_amounts=False)
        for item in pending['obligations']:
            if item['status'] == 'overdue':
                ObligationFiling.objects.create(
                    company=self.company, code=item['code'], period_key=item['period_key'],
                    due_date=date.fromisoformat(item['due_date']), filed_at=as_of,
                )
        result = upcoming_obligations(self.company, as_of=as_of, with_amounts=False)
        self.assertEqual(result['summary']['overdue'], 0)
        self.assertTrue(result['summary']['is_compliant'])

    def test_filing_of_another_company_is_not_visible(self):
        other = Company.objects.create(
            name='Autre', legal_name='Autre', registration_number='RC-2', tax_id='7654321/B/M/000',
        )
        ObligationFiling.objects.create(
            company=other, code='monthly_tax', period_key='2026-06',
            due_date=date(2026, 7, 28), filed_at=date(2026, 7, 26),
        )
        result = upcoming_obligations(self.company, as_of=date(2026, 7, 29), with_amounts=False)
        self.assertEqual(_obligation(result, 'monthly_tax', '2026-06')['status'], 'overdue')

    def test_cnss_and_employer_declaration_depend_on_having_employees(self):
        result = upcoming_obligations(self.company, as_of=date(2026, 7, 10), with_amounts=False)
        self.assertIsNotNone(_obligation(result, 'cnss', '2026-T2'))

        self.company.has_employees = False
        self.company.save(update_fields=['has_employees'])
        result = upcoming_obligations(self.company, as_of=date(2026, 7, 10), with_amounts=False)
        self.assertIsNone(_obligation(result, 'cnss', '2026-T2'))
        codes = {item['code'] for item in result['obligations']}
        self.assertNotIn('employer_declaration', codes)

    def test_cnss_quarterly_due_15_days_after_quarter_end(self):
        result = upcoming_obligations(self.company, as_of=date(2026, 7, 1), with_amounts=False)
        self.assertEqual(_obligation(result, 'cnss', '2026-T2')['due_date'], '2026-07-15')

    def test_advance_payment_deadlines(self):
        result = upcoming_obligations(self.company, as_of=date(2026, 6, 1), with_amounts=False)
        self.assertEqual(_obligation(result, 'advance_payment', '2026-A1')['due_date'], '2026-06-25')

    def test_tej_rs_due_at_end_of_following_month(self):
        result = upcoming_obligations(self.company, as_of=date(2026, 7, 10), with_amounts=False)
        self.assertEqual(_obligation(result, 'tej_rs', '2026-06')['due_date'], '2026-07-31')
        # Obligation entrée en vigueur au 1ᵉʳ janvier 2026 : rien avant.
        result = upcoming_obligations(self.company, as_of=date(2026, 1, 20), with_amounts=False)
        self.assertIsNone(_obligation(result, 'tej_rs', '2025-12'))

    def test_history_floor_at_company_creation(self):
        Company.objects.filter(pk=self.company.pk).update(
            created_at=datetime(2026, 7, 1, tzinfo=dt_timezone.utc)
        )
        self.company.refresh_from_db()
        result = upcoming_obligations(self.company, as_of=date(2026, 7, 29), with_amounts=False)
        # Le dossier a été ouvert le 1ᵉʳ juillet : les échéances de mai et juin
        # ne sont pas réclamées.
        self.assertIsNone(_obligation(result, 'monthly_tax', '2026-04'))
        self.assertIsNotNone(_obligation(result, 'monthly_tax', '2026-06'))

    def test_amount_is_computed_for_the_monthly_declaration(self):
        result = upcoming_obligations(self.company, as_of=date(2026, 7, 20), with_amounts=True)
        june = _obligation(result, 'monthly_tax', '2026-06')
        # Société sans facture : montant calculé, égal à zéro (et pas « inconnu »).
        self.assertEqual(june['amount_source'], 'computed')
        self.assertEqual(june['amount'], 0)
        # Les obligations assises sur la paie restent sans montant.
        self.assertIsNone(_obligation(result, 'cnss', '2026-T2')['amount'])

    def test_overdue_items_are_listed_first(self):
        result = upcoming_obligations(self.company, as_of=date(2026, 7, 29), with_amounts=False)
        statuses = [item['status'] for item in result['obligations']]
        self.assertEqual(statuses, sorted(statuses, key=lambda s: {
            'overdue': 0, 'urgent': 1, 'upcoming': 2, 'filed': 3}[s]))
