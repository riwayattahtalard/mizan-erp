# backend/apps/accounting/tests/test_deadlines_api.py
"""Tests REST du calendrier des échéances légales (/api/v1/accounting/deadlines/)."""
from datetime import date

from apps.core.tests.crud_base import CompanyAPITestCase
from apps.fiscal.models import ObligationFiling


class FiscalDeadlinesAPITests(CompanyAPITestCase):
    URL = '/api/v1/accounting/deadlines/'
    MARK_URL = '/api/v1/accounting/deadlines/mark/'

    def test_list_returns_obligations_and_summary(self):
        response = self.client.get(self.URL, {'amounts': '0'})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIn('obligations', response.data)
        self.assertIn('overdue', response.data['summary'])
        codes = {item['code'] for item in response.data['obligations']}
        self.assertIn('monthly_tax', codes)

    def test_anonymous_is_rejected(self):
        self.client.force_authenticate(None)
        self.assertIn(self.client.get(self.URL).status_code, (401, 403))

    def test_mark_then_unmark(self):
        payload = {
            'code': 'monthly_tax',
            'period_key': '2026-06',
            'due_date': '2026-07-28',
            'reference': 'QUIT-2026-06',
        }
        response = self.client.post(self.MARK_URL, payload, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(response.data['filed'])

        filing = ObligationFiling.objects.get(company=self.company, period_key='2026-06')
        self.assertEqual(filing.reference, 'QUIT-2026-06')
        self.assertEqual(filing.filed_by, self.user)

        response = self.client.post(
            self.MARK_URL, {**payload, 'filed': False}, format='json',
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(ObligationFiling.objects.filter(company=self.company).exists())

    def test_marking_twice_updates_instead_of_failing(self):
        payload = {'code': 'monthly_tax', 'period_key': '2026-06', 'due_date': '2026-07-28'}
        self.client.post(self.MARK_URL, payload, format='json')
        response = self.client.post(
            self.MARK_URL, {**payload, 'filed_at': '2026-07-27'}, format='json',
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(ObligationFiling.objects.filter(company=self.company).count(), 1)
        self.assertEqual(
            ObligationFiling.objects.get(company=self.company).filed_at, date(2026, 7, 27),
        )

    def test_unknown_code_is_rejected(self):
        response = self.client.post(self.MARK_URL, {
            'code': 'not_an_obligation', 'period_key': '2026-06', 'due_date': '2026-07-28',
        }, format='json')
        self.assertEqual(response.status_code, 400)

    def test_missing_due_date_is_rejected(self):
        response = self.client.post(self.MARK_URL, {
            'code': 'monthly_tax', 'period_key': '2026-06',
        }, format='json')
        self.assertEqual(response.status_code, 400)

    def test_filing_is_scoped_to_the_requesting_company(self):
        self.client.post(self.MARK_URL, {
            'code': 'monthly_tax', 'period_key': '2026-06', 'due_date': '2026-07-28',
        }, format='json')
        self.assertEqual(
            ObligationFiling.objects.filter(company=self.other_company).count(), 0,
        )
