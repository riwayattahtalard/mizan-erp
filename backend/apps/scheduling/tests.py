# backend/apps/scheduling/tests.py
"""Tests CRUD de l'API planning (rendez-vous/passages) + isolation tenant."""
from apps.core.tests.crud_base import CompanyAPITestCase
from apps.contacts.models import Contact
from apps.scheduling.models import Appointment


class AppointmentCRUDTests(CompanyAPITestCase):
    BASE = '/api/v1/scheduling/appointments/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.contact = Contact.objects.create(company=cls.company, name='Client Passage')

    def test_appointment_crud_lifecycle(self):
        # Date lointaine pour éviter l'auto-annulation des passages dépassés
        # déclenchée par l'action list.
        self.assert_crud_lifecycle(
            self.BASE,
            create_payload={
                'agent': self.user.id,
                'client': self.contact.id,
                'date': '2030-06-15',
                'start_time': '09:00',
                'status': 'planned',
                'notes': 'Passage mensuel',
            },
            update_payload={'notes': 'Passage mensuel reporté', 'start_time': '10:30:00'},
        )

    def test_appointment_created_in_request_company(self):
        response = self.client.post(self.BASE, {
            'agent': self.user.id,
            'client': self.contact.id,
            'date': '2030-07-01',
            'start_time': '08:00',
        }, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        appointment = Appointment.objects.get(pk=response.data['id'])
        self.assertEqual(appointment.company_id, self.company.id)

    def test_appointment_tenant_isolation(self):
        foreign_contact = Contact.objects.create(company=self.other_company, name='Client B')
        foreign = Appointment.objects.create(
            company=self.other_company, agent=self.other_user, client=foreign_contact,
            date='2030-06-15', start_time='09:00',
        )
        self.assert_tenant_isolated(self.BASE, foreign.id)
