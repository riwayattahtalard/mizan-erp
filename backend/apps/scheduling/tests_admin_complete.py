# backend/apps/scheduling/tests_admin_complete.py
"""Clôture des passages depuis le web (sans application mobile des équipes)."""
from datetime import date, time, timedelta

from django.utils import timezone

from apps.contacts.models import Contact
from apps.core.tests.crud_base import CompanyAPITestCase
from apps.scheduling.models import Appointment
from apps.scheduling.tasks import cancel_overdue_appointments as nightly_cancel
from apps.users.models import User, UserCompanyRole


class AdminCompleteTests(CompanyAPITestCase):
    BASE = '/api/v1/scheduling/appointments/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.contact = Contact.objects.create(company=cls.company, name='Client')

    def _appt(self, **kw):
        defaults = dict(company=self.company, agent=self.user, client=self.contact,
                        date=date(2030, 5, 6), start_time=time(9, 0), end_time=time(10, 30))
        defaults.update(kw)
        return Appointment.objects.create(**defaults)

    def test_validate_with_products(self):
        appt = self._appt()
        r = self.client.post(f'{self.BASE}{appt.id}/admin_validate/', {
            'check_in': '09:15', 'check_out': '11:00',
            'products': [{'article_name': 'Gel', 'quantity': 2}],
        }, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        appt.refresh_from_db()
        self.assertEqual(appt.status, 'done')
        self.assertEqual(appt.actual_duration_minutes, 105)
        self.assertEqual([p.article_name for p in appt.products_used.all()], ['Gel'])

    def test_bulk_validate_at_planned_hours(self):
        a = self._appt()
        b = self._appt(end_time=None, status='cancelled')
        done = self._appt(status='done')
        foreign_contact = Contact.objects.create(company=self.other_company, name='X')
        foreign = Appointment.objects.create(company=self.other_company, agent=self.other_user,
                                             client=foreign_contact, date=date(2030, 5, 6), start_time=time(9, 0))
        r = self.client.post(f'{self.BASE}admin_validate_bulk/',
                             {'ids': [a.id, b.id, done.id, foreign.id]}, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.data['done'], r.data['skipped']), (2, 1))
        a.refresh_from_db(); b.refresh_from_db(); foreign.refresh_from_db()
        self.assertEqual((a.status, a.actual_duration_minutes), ('done', 90))
        self.assertEqual((b.status, b.actual_duration_minutes), ('done', 60))   # début + 1 h
        self.assertEqual(foreign.status, 'planned')

    def test_bulk_keeps_real_check_in(self):
        tz = timezone.get_current_timezone()
        real_in = timezone.make_aware(timezone.datetime(2030, 5, 6, 9, 40), tz)
        appt = self._appt(status='in_progress', check_in_at=real_in)
        self.client.post(f'{self.BASE}admin_validate_bulk/', {'ids': [appt.id]}, format='json')
        appt.refresh_from_db()
        self.assertEqual(appt.check_in_at, real_in)
        self.assertEqual(appt.actual_duration_minutes, 50)

    def test_bulk_refused_to_agent_role(self):
        agent = User.objects.create_user(username='eq', password='pw', default_company=self.company)
        UserCompanyRole.objects.create(user=agent, company=self.company, role='agent', is_active=True)
        self.client.force_authenticate(agent)
        appt = self._appt(agent=agent)
        r = self.client.post(f'{self.BASE}admin_validate_bulk/', {'ids': [appt.id]}, format='json')
        self.assertEqual(r.status_code, 403)

    # ---- Annulation automatique ----------------------------------------

    def test_auto_cancel_keeps_notes(self):
        appt = self._appt(date=timezone.now().date() - timedelta(days=2), notes='Code portail 1234')
        nightly_cancel()
        appt.refresh_from_db()
        self.assertEqual(appt.status, 'cancelled')
        self.assertTrue(appt.notes.startswith('Code portail 1234\nAuto-annulé'))

    def test_auto_cancel_can_be_disabled(self):
        r = self.client.put('/api/v1/scheduling/settings/', {'auto_cancel_overdue': False}, format='json')
        self.assertEqual((r.status_code, r.data['auto_cancel_overdue']), (200, False))
        appt = self._appt(date=timezone.now().date() - timedelta(days=2))
        nightly_cancel()
        self.client.get(self.BASE)   # l'annulation « paresseuse » de la liste aussi
        appt.refresh_from_db()
        self.assertEqual(appt.status, 'planned')
