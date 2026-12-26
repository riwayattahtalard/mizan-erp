# backend/apps/scheduling/tests_planning_copy.py
"""Copie du planning d'un mois vers les mois suivants."""
from datetime import date, time

from apps.contacts.models import Contact
from apps.core.tests.crud_base import CompanyAPITestCase
from apps.scheduling.models import Appointment
from apps.scheduling.planning_copy import target_date
from apps.users.models import User, UserCompanyRole


class TargetDateTests(CompanyAPITestCase):
    # Janvier 2030 commence un mardi, février 2030 un vendredi (4 mardis).

    def test_same_weekday_same_rank(self):
        self.assertEqual(target_date(date(2030, 1, 8), date(2030, 2, 1)), date(2030, 2, 12))   # 2ᵉ mardi

    def test_fifth_occurrence_goes_to_last(self):
        self.assertEqual(target_date(date(2030, 1, 29), date(2030, 2, 1)), date(2030, 2, 26))  # 5ᵉ → dernier mardi

    def test_same_date_clamped(self):
        self.assertEqual(target_date(date(2030, 1, 31), date(2030, 2, 1), 'date'), date(2030, 2, 28))


class CopyPlanningTests(CompanyAPITestCase):
    URL = '/api/v1/scheduling/copy-planning/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.client_a = Contact.objects.create(company=cls.company, name='Client A')
        cls.team_b = User.objects.create_user(username='team_b', password='pw', default_company=cls.company)
        UserCompanyRole.objects.create(user=cls.team_b, company=cls.company, role='agent', is_active=True)

    def setUp(self):
        super().setUp()
        mk = lambda **kw: Appointment.objects.create(**{
            'company': self.company, 'agent': self.user, 'client': self.client_a,
            'start_time': time(9, 0), 'end_time': time(10, 0), **kw})
        self.a = mk(date=date(2030, 1, 8), status='done', check_in_at='2030-01-08T09:05Z',
                    notes='Code portail 42\nValidé manuellement par Admin le 08/01/2030 10:00.')
        self.b = mk(date=date(2030, 1, 29), agent=self.team_b)
        mk(date=date(2030, 1, 15), status='cancelled')

    def _post(self, **data):
        return self.client.post(self.URL, {'source_month': '2030-01', **data}, format='json')

    def test_copy_next_month(self):
        r = self._post()
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.data['source_count'], r.data['created']), (2, 2))
        feb = Appointment.objects.filter(company=self.company, date__month=2).order_by('date')
        self.assertEqual([x.date for x in feb], [date(2030, 2, 12), date(2030, 2, 26)])
        copy = feb[0]
        self.assertEqual((copy.status, copy.check_in_at, copy.notes), ('planned', None, 'Code portail 42'))
        self.assertEqual(copy.end_time, time(10, 0))

    def test_copy_until_december_is_idempotent(self):
        r = self._post(to_month='2030-12')
        self.assertEqual(len(r.data['months']), 11)
        self.assertEqual(r.data['created'], 22)
        again = self._post(to_month='2030-12')
        self.assertEqual((again.data['created'], again.data['skipped']), (0, 22))
        self.assertEqual(Appointment.objects.filter(company=self.company, date__year=2030).count(), 3 + 22)

    def test_dry_run_writes_nothing(self):
        r = self._post(to_month='2030-03', dry_run=True)
        self.assertEqual((r.data['created'], r.data['dry_run']), (4, True))
        self.assertFalse(Appointment.objects.filter(date__month__in=[2, 3]).exists())

    def test_single_team_and_date_mode(self):
        r = self._post(agent=self.team_b.id, mode='date')
        self.assertEqual(r.data['created'], 1)
        self.assertEqual(Appointment.objects.get(date__month=2).date, date(2030, 2, 28))

    def test_validation(self):
        self.assertEqual(self._post(to_month='2029-12').status_code, 400)
        self.assertEqual(self._post(to_month='2032-06').status_code, 400)   # > 24 mois
        self.assertEqual(self._post(mode='x').status_code, 400)
        self.assertEqual(self._post(agent=self.other_user.id).status_code, 400)

    def test_agent_role_refused(self):
        self.client.force_authenticate(self.team_b)
        self.assertEqual(self._post().status_code, 403)
