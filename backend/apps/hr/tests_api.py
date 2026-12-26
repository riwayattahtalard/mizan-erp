# backend/apps/hr/tests_api.py
"""Tests REST du module RH.

L'essentiel porte sur le libre-service : un employé doit pouvoir pointer et
demander un congé, sans jamais atteindre les données d'un collègue ni celles
d'une autre société.
"""
from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone

from apps.core.tests.crud_base import CompanyAPITestCase, make_admin
from apps.hr.defaults import seed_payroll_defaults
from apps.hr.leave import seed_leave_types
from apps.hr.models import (
    AttendanceDay, AttendancePunch, Employee, LeaveRequest, LeaveType,
    PayrollPeriod, Payslip, WorkSchedule,
)


class HrAPITestCase(CompanyAPITestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        # La paie ouvre au palier « professional » : sans cela le gate
        # d'abonnement renvoie 403 (comportement vérifié par SubscriptionGateTests).
        cls.company.plan = 'professional'
        cls.company.save(update_fields=['plan'])
        cls.schedule = WorkSchedule.objects.create(
            company=cls.company, name='48 h', is_default=True,
            weekly_hours=Decimal('48.00'), days_per_week=6)
        cls.employee = Employee.objects.create(
            company=cls.company, matricule='E001', first_name='Ali',
            last_name='Ben Salah', hire_date=date(2024, 1, 15),
            base_salary=Decimal('1200.000'), user=cls.user)
        cls.autre_employe = Employee.objects.create(
            company=cls.company, matricule='E002', first_name='Autre',
            last_name='Collègue', hire_date=date(2024, 1, 15),
            base_salary=Decimal('900.000'))
        seed_leave_types(cls.company)
        seed_payroll_defaults(cls.company)
        cls.cp = LeaveType.objects.get(company=cls.company, code='CP')


class EmployeeAPITests(HrAPITestCase):
    BASE = '/api/v1/hr/employees/'

    def test_crud_lifecycle(self):
        self.assert_crud_lifecycle(
            self.BASE,
            create_payload={'matricule': 'E100', 'first_name': 'Nouveau',
                            'last_name': 'Salarié', 'hire_date': '2026-01-01',
                            'base_salary': '1000.000'},
            update_payload={'job_title': 'Chef d\'équipe'})

    def test_employees_of_another_company_are_invisible(self):
        Employee.objects.create(
            company=self.other_company, matricule='X001', first_name='Espion',
            last_name='Externe', hire_date=date(2025, 1, 1))
        response = self.client.get(self.BASE)
        noms = [e['last_name'] for e in self._results(response.data)]
        self.assertNotIn('Externe', noms)

    def test_departure_before_hire_is_rejected(self):
        response = self.client.post(self.BASE, {
            'matricule': 'E101', 'first_name': 'Erreur', 'last_name': 'Date',
            'hire_date': '2026-01-01', 'departure_date': '2025-01-01',
        }, format='json')
        self.assertEqual(response.status_code, 400)

    def test_balances_endpoint(self):
        response = self.client.get(f'{self.BASE}{self.employee.id}/balances/')
        self.assertEqual(response.status_code, 200, response.content)
        codes = {b['leave_type_name'] for b in response.data}
        self.assertTrue(codes)


class LeaveAPITests(HrAPITestCase):
    BASE = '/api/v1/hr/leave-requests/'

    def test_request_then_approve(self):
        response = self.client.post(self.BASE, {
            'employee': self.employee.id, 'leave_type': self.cp.id,
            'start_date': '2026-06-08', 'end_date': '2026-06-10',
        }, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        demande_id = response.data['id']
        self.assertEqual(response.data['status'], 'pending')
        self.assertEqual(Decimal(response.data['days_count']), Decimal('3.0'))

        response = self.client.post(f'{self.BASE}{demande_id}/approve/', {}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data['status'], 'approved')

        # Les journées ont bien été écrites : sans cela, l'employé perdrait sa paie.
        self.assertEqual(AttendanceDay.objects.filter(
            employee=self.employee, status='leave').count(), 3)

    def test_status_cannot_be_forced_on_creation(self):
        """Poser « approved » directement contournerait solde et journées."""
        response = self.client.post(self.BASE, {
            'employee': self.employee.id, 'leave_type': self.cp.id,
            'start_date': '2026-06-08', 'end_date': '2026-06-09',
            'status': 'approved',
        }, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.data['status'], 'pending')

    def test_insufficient_balance_returns_400(self):
        response = self.client.post(self.BASE, {
            'employee': self.employee.id, 'leave_type': self.cp.id,
            'start_date': '2026-01-05', 'end_date': '2026-12-20',
        }, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertNotIn('id', response.data)

    def test_the_certificate_requirement_travels_with_the_request(self):
        """Celui qui décide doit voir l'exigence sans connaître les codes.

        Sans ce champ, l'application le devinerait depuis une liste de codes en
        dur, qui ne survivrait pas au premier type de congé créé par un client.
        """
        maladie = LeaveType.objects.get(company=self.company, code='MAL')
        demande = LeaveRequest.objects.create(
            company=self.company, employee=self.employee, leave_type=maladie,
            start_date=date(2026, 6, 8), end_date=date(2026, 6, 9),
            days_count=Decimal('2'), status='pending')

        response = self.client.get(f'/api/v1/hr/leave-requests/{demande.id}/')
        self.assertTrue(response.data['leave_type_requires_certificate'])

    def test_sick_leave_without_certificate_cannot_be_approved(self):
        mal = LeaveType.objects.get(company=self.company, code='MAL')
        response = self.client.post(self.BASE, {
            'employee': self.employee.id, 'leave_type': mal.id,
            'start_date': '2026-06-08', 'end_date': '2026-06-12',
        }, format='json')
        demande_id = response.data['id']

        response = self.client.post(f'{self.BASE}{demande_id}/approve/', {}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('justificatif', response.data['error'].lower())


class PayrollAPITests(HrAPITestCase):
    def setUp(self):
        super().setUp()
        self.period = PayrollPeriod.objects.create(
            company=self.company, year=2026, month=6)
        for n in range(1, 27):
            AttendanceDay.objects.create(
                company=self.company, employee=self.employee, date=date(2026, 6, n),
                status='present', worked_minutes=480, is_paid=True)

    def test_calculate_period(self):
        response = self.client.post(
            f'/api/v1/hr/periods/{self.period.id}/calculate/', {}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertGreaterEqual(response.data['computed'], 1)
        self.assertTrue(Payslip.objects.filter(period=self.period).exists())

    def test_close_locks_payslips(self):
        self.client.post(f'/api/v1/hr/periods/{self.period.id}/calculate/', {}, format='json')
        response = self.client.post(
            f'/api/v1/hr/periods/{self.period.id}/close/', {}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data['status'], 'closed')
        self.assertTrue(Payslip.objects.filter(period=self.period, is_locked=True).exists())

    def test_close_without_payslips_returns_400(self):
        response = self.client.post(
            f'/api/v1/hr/periods/{self.period.id}/close/', {}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_payslip_amounts_are_read_only(self):
        """Un net écrit à la main ne découlerait plus de la paie."""
        self.client.post(f'/api/v1/hr/periods/{self.period.id}/calculate/', {}, format='json')
        bulletin = Payslip.objects.get(period=self.period, employee=self.employee)
        net = bulletin.net_salary

        response = self.client.patch(
            f'/api/v1/hr/payslips/{bulletin.id}/', {'net_salary': '9999.000'}, format='json')
        self.assertIn(response.status_code, (403, 405))
        bulletin.refresh_from_db()
        self.assertEqual(bulletin.net_salary, net)

    def test_totals_endpoint(self):
        self.client.post(f'/api/v1/hr/periods/{self.period.id}/calculate/', {}, format='json')
        response = self.client.get(f'/api/v1/hr/payslips/totals/?period={self.period.id}')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertGreater(Decimal(response.data['gross']), Decimal('0'))
        self.assertGreater(Decimal(response.data['total_cost']), Decimal(response.data['gross']))


class SelfServiceTests(HrAPITestCase):
    """Libre-service : l'employé n'accède qu'à ses propres données."""

    def test_punch_alternates_in_and_out(self):
        response = self.client.post('/api/v1/hr/me/punch/', {
            'latitude': '36.80652500', 'longitude': '10.18150000',
            'accuracy_m': 12, 'device': 'Android 14',
        }, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.data['punch']['direction'], 'in')

        response = self.client.post('/api/v1/hr/me/punch/', {}, format='json')
        self.assertEqual(response.data['punch']['direction'], 'out')

    def test_punch_records_its_location(self):
        self.client.post('/api/v1/hr/me/punch/', {
            'latitude': '36.80652500', 'longitude': '10.18150000', 'accuracy_m': 8,
        }, format='json')
        punch = AttendancePunch.objects.get(employee=self.employee)
        self.assertTrue(punch.has_location)
        self.assertEqual(punch.accuracy_m, 8)

    def test_punch_state_of_the_day(self):
        self.client.post('/api/v1/hr/me/punch/', {}, format='json')
        response = self.client.get('/api/v1/hr/me/punch/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['next_direction'], 'out')
        self.assertEqual(len(response.data['punches']), 1)

    def test_profile_returns_own_record_only(self):
        response = self.client.get('/api/v1/hr/me/')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data['employee']['matricule'], 'E001')

    def test_user_without_employee_record_gets_404(self):
        self.employee.user = None
        self.employee.save()
        self.assertEqual(self.client.get('/api/v1/hr/me/').status_code, 404)

    def test_self_service_leave_request(self):
        response = self.client.post('/api/v1/hr/me/leave/', {
            'leave_type': self.cp.id,
            'start_date': '2026-06-08', 'end_date': '2026-06-09',
        }, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.data['status'], 'pending')

    def test_self_service_lists_only_own_requests(self):
        LeaveRequest.objects.create(
            company=self.company, employee=self.autre_employe, leave_type=self.cp,
            start_date=date(2026, 7, 1), end_date=date(2026, 7, 3),
            days_count=Decimal('3'), status='approved')

        response = self.client.get('/api/v1/hr/me/leave/')
        self.assertEqual(response.status_code, 200)
        ids = {d['employee'] for d in response.data}
        self.assertNotIn(self.autre_employe.id, ids)

    def test_self_service_cannot_target_another_leave_type_company(self):
        etranger = LeaveType.objects.create(
            company=self.other_company, code='X', name='Externe')
        response = self.client.post('/api/v1/hr/me/leave/', {
            'leave_type': etranger.id,
            'start_date': '2026-06-08', 'end_date': '2026-06-09',
        }, format='json')
        self.assertEqual(response.status_code, 400)

    def test_leave_preview_excludes_the_weekly_rest_day(self):
        """Du lundi au dimanche : six jours décomptés, pas sept.

        C'est tout l'intérêt de l'aperçu — le téléphone ne connaît ni le régime
        de travail ni les jours fériés, il ne peut pas trouver ce chiffre seul.
        """
        response = self.client.get('/api/v1/hr/me/leave/preview/', {
            'leave_type': self.cp.id,
            'start_date': '2026-06-08', 'end_date': '2026-06-14',
        })
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(Decimal(response.data['days_count']), Decimal('6'))
        self.assertEqual(response.data['blocking_reason'], '')

    def test_leave_preview_deducts_the_half_day(self):
        response = self.client.get('/api/v1/hr/me/leave/preview/', {
            'leave_type': self.cp.id, 'start_date': '2026-06-08',
            'end_date': '2026-06-09', 'half_day_start': 'true',
        })
        self.assertEqual(Decimal(response.data['days_count']), Decimal('1.5'))

    def test_leave_preview_reports_a_refusal_without_failing(self):
        """Un motif de blocage s'affiche dans le formulaire, il n'échoue pas.

        Renvoyer 400 obligerait l'application à lire une erreur pour peindre un
        écran parfaitement normal.
        """
        LeaveRequest.objects.create(
            company=self.company, employee=self.employee, leave_type=self.cp,
            start_date=date(2026, 6, 8), end_date=date(2026, 6, 10),
            days_count=Decimal('3'), status='pending')

        response = self.client.get('/api/v1/hr/me/leave/preview/', {
            'leave_type': self.cp.id,
            'start_date': '2026-06-09', 'end_date': '2026-06-11',
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn('couvre déjà', response.data['blocking_reason'])

    def test_pending_leave_can_be_withdrawn(self):
        demande = LeaveRequest.objects.create(
            company=self.company, employee=self.employee, leave_type=self.cp,
            start_date=date(2026, 6, 8), end_date=date(2026, 6, 9),
            days_count=Decimal('2'), status='pending')

        response = self.client.post(
            f'/api/v1/hr/me/leave/{demande.id}/cancel/', {}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        demande.refresh_from_db()
        self.assertEqual(demande.status, 'cancelled')

    def test_a_leave_already_started_is_not_withdrawable_from_the_phone(self):
        """L'absence a été organisée et les journées écrites : c'est à
        l'employeur de la défaire, pas à un bouton dans l'application."""
        hier = timezone.localtime().date() - timedelta(days=1)
        demande = LeaveRequest.objects.create(
            company=self.company, employee=self.employee, leave_type=self.cp,
            start_date=hier, end_date=hier + timedelta(days=3),
            days_count=Decimal('3'), status='approved')

        response = self.client.post(
            f'/api/v1/hr/me/leave/{demande.id}/cancel/', {}, format='json')
        self.assertEqual(response.status_code, 400)
        demande.refresh_from_db()
        self.assertEqual(demande.status, 'approved')

    def test_cannot_withdraw_a_colleagues_leave(self):
        demande = LeaveRequest.objects.create(
            company=self.company, employee=self.autre_employe, leave_type=self.cp,
            start_date=date(2026, 6, 8), end_date=date(2026, 6, 9),
            days_count=Decimal('2'), status='pending')

        response = self.client.post(
            f'/api/v1/hr/me/leave/{demande.id}/cancel/', {}, format='json')
        self.assertEqual(response.status_code, 404)
        demande.refresh_from_db()
        self.assertEqual(demande.status, 'pending')

    def test_my_attendance_totals_own_days_only(self):
        aujourd_hui = timezone.localtime().date()
        AttendanceDay.objects.create(
            company=self.company, employee=self.employee, date=aujourd_hui,
            status='present', worked_minutes=480, overtime_minutes=30)
        AttendanceDay.objects.create(
            company=self.company, employee=self.employee,
            date=aujourd_hui - timedelta(days=1), status='present',
            worked_minutes=420, late_minutes=15)
        AttendanceDay.objects.create(
            company=self.company, employee=self.autre_employe, date=aujourd_hui,
            status='present', worked_minutes=600)

        response = self.client.get('/api/v1/hr/me/attendance/')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(len(response.data['days']), 2)
        self.assertEqual(response.data['total_worked_hours'], 15.0)
        self.assertEqual(response.data['total_overtime_hours'], 0.5)
        self.assertEqual(response.data['total_late_minutes'], 15)

    def test_my_attendance_stays_inside_the_requested_window(self):
        aujourd_hui = timezone.localtime().date()
        AttendanceDay.objects.create(
            company=self.company, employee=self.employee,
            date=aujourd_hui - timedelta(days=90), status='present',
            worked_minutes=480)

        response = self.client.get('/api/v1/hr/me/attendance/')
        self.assertEqual(response.data['days'], [])

    def test_a_multipart_false_stays_false(self):
        """Joindre un fichier fait passer la requête en multipart, et tout
        arrive alors en texte : ``bool('false')`` vaut ``True``, ce qui posait
        une demi-journée que personne n'avait demandée."""
        response = self.client.post('/api/v1/hr/me/leave/', {
            'leave_type': str(self.cp.id),
            'start_date': '2026-06-08', 'end_date': '2026-06-09',
            'half_day_start': 'false', 'half_day_end': 'false',
        }, format='multipart')
        self.assertEqual(response.status_code, 201, response.content)
        demande = LeaveRequest.objects.get(id=response.data['id'])
        self.assertFalse(demande.half_day_start)
        self.assertFalse(demande.half_day_end)
        self.assertEqual(demande.days_count, Decimal('2'))

    def test_a_multipart_true_is_honoured(self):
        response = self.client.post('/api/v1/hr/me/leave/', {
            'leave_type': str(self.cp.id),
            'start_date': '2026-06-08', 'end_date': '2026-06-09',
            'half_day_start': 'true', 'half_day_end': 'false',
        }, format='multipart')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(
            LeaveRequest.objects.get(id=response.data['id']).days_count, Decimal('1.5'))

    def test_a_certificate_can_be_attached_from_the_phone(self):
        import shutil
        import tempfile

        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import override_settings

        # Le dépôt réel n'a pas à se remplir des pièces jointes des tests : le
        # stockage part dans un répertoire temporaire, effacé ensuite.
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, ignore_errors=True)

        maladie = LeaveType.objects.get(company=self.company, code='MAL')
        with override_settings(MEDIA_ROOT=media):
            response = self.client.post('/api/v1/hr/me/leave/', {
                'leave_type': str(maladie.id),
                'start_date': '2026-06-08', 'end_date': '2026-06-09',
                'certificate': SimpleUploadedFile(
                    'certificat.jpg', b'\xff\xd8\xff', content_type='image/jpeg'),
            }, format='multipart')

        self.assertEqual(response.status_code, 201, response.content)
        self.assertTrue(LeaveRequest.objects.get(id=response.data['id']).certificate)

    def test_self_service_requires_authentication(self):
        self.client.force_authenticate(None)
        self.assertIn(self.client.get('/api/v1/hr/me/').status_code, (401, 403))


class LeaveNotificationTests(HrAPITestCase):
    """Personne ne doit avoir à penser à aller regarder.

    Sans ces envois, une demande déposée au téléphone dormait jusqu'à ce qu'un
    responsable ouvre l'onglet RH, et la décision jusqu'à ce que le salarié
    rouvre son espace.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        # `other_user` de la base commune appartient à l'AUTRE société : il ne
        # peut pas tenir ce rôle, et le filtre d'appartenance le rejetterait.
        cls.chef_user = make_admin(cls.company, 'chef_a')

    def _notifications(self, type_notification=None):
        from apps.notifications.models import Notification

        qs = Notification.objects.filter(company=self.company)
        if type_notification:
            qs = qs.filter(notification_type=type_notification)
        return qs

    def test_a_request_from_the_phone_alerts_someone(self):
        from apps.notifications.models import NotificationType

        response = self.client.post('/api/v1/hr/me/leave/', {
            'leave_type': self.cp.id,
            'start_date': '2026-06-08', 'end_date': '2026-06-09',
        }, format='json')
        self.assertEqual(response.status_code, 201, response.content)

        envoyees = self._notifications(NotificationType.LEAVE_REQUESTED)
        self.assertTrue(envoyees.exists(),
                        "Une demande déposée sans prévenir personne dort jusqu'à "
                        "ce qu'un responsable pense à regarder.")
        self.assertIn('Ali Ben Salah', envoyees.first().message)

    def test_the_direct_manager_is_the_one_alerted(self):
        """Le responsable hiérarchique passe avant les rôles de repli."""
        from apps.notifications.models import NotificationType

        chef = Employee.objects.create(
            company=self.company, matricule='E900', first_name='Chef',
            last_name='Direct', hire_date=date(2024, 1, 1), user=self.chef_user)
        self.employee.manager = chef
        self.employee.save(update_fields=['manager'])

        self.client.post('/api/v1/hr/me/leave/', {
            'leave_type': self.cp.id,
            'start_date': '2026-06-08', 'end_date': '2026-06-09',
        }, format='json')

        destinataires = set(
            self._notifications(NotificationType.LEAVE_REQUESTED)
            .values_list('recipient_id', flat=True))
        self.assertEqual(destinataires, {self.chef_user.id})

    def test_the_employee_learns_the_decision(self):
        from apps.notifications.models import NotificationType

        demande = LeaveRequest.objects.create(
            company=self.company, employee=self.employee, leave_type=self.cp,
            start_date=date(2026, 6, 8), end_date=date(2026, 6, 9),
            days_count=Decimal('2'), status='pending')

        response = self.client.post(
            f'/api/v1/hr/leave-requests/{demande.id}/approve/', {}, format='json')
        self.assertEqual(response.status_code, 200, response.content)

        envoyee = self._notifications(NotificationType.LEAVE_DECIDED).first()
        self.assertIsNotNone(envoyee)
        self.assertEqual(envoyee.recipient_id, self.user.id)
        self.assertIn('approuvée', envoyee.message)

    def test_an_employee_without_an_account_is_not_a_failure(self):
        """Un gardien peut être payé sans jamais ouvrir l'application."""
        demande = LeaveRequest.objects.create(
            company=self.company, employee=self.autre_employe, leave_type=self.cp,
            start_date=date(2026, 6, 8), end_date=date(2026, 6, 9),
            days_count=Decimal('2'), status='pending')

        response = self.client.post(
            f'/api/v1/hr/leave-requests/{demande.id}/reject/', {}, format='json')
        self.assertEqual(response.status_code, 200, response.content)

    def test_the_managers_phone_actually_rings(self):
        """L'essentiel du besoin, et le piège du module notifications.

        ``NotificationService`` alimente la cloche du web mais son envoi push
        interne n'est qu'un gabarit qui journalise : sans l'appel FCM explicite
        vérifié ici, la notification existerait en base sans qu'aucun téléphone
        ne sonne — c'est-à-dire sans rien changer au problème.
        """
        from unittest.mock import patch

        from apps.notifications.models import PushDevice

        chef = Employee.objects.create(
            company=self.company, matricule='E900', first_name='Chef',
            last_name='Direct', hire_date=date(2024, 1, 1), user=self.chef_user)
        self.employee.manager = chef
        self.employee.save(update_fields=['manager'])
        PushDevice.objects.create(
            user=self.chef_user, token='ExponentPushToken[chef]', is_active=True)

        with patch('apps.notifications.push.send_push') as envoi:
            self.client.post('/api/v1/hr/me/leave/', {
                'leave_type': self.cp.id,
                'start_date': '2026-06-08', 'end_date': '2026-06-09',
            }, format='json')

        envoi.assert_called_once()
        jetons, titre, corps = envoi.call_args.args[:3]
        self.assertEqual(list(jetons), ['ExponentPushToken[chef]'])
        self.assertIn('congé', titre.lower())
        self.assertIn('Ali Ben Salah', corps)

    def test_a_deactivated_device_is_left_alone(self):
        from unittest.mock import patch

        from apps.notifications.models import PushDevice

        PushDevice.objects.create(
            user=self.user, token='ExponentPushToken[mort]', is_active=False)

        demande = LeaveRequest.objects.create(
            company=self.company, employee=self.employee, leave_type=self.cp,
            start_date=date(2026, 6, 8), end_date=date(2026, 6, 9),
            days_count=Decimal('2'), status='pending')

        with patch('apps.notifications.push.send_push') as envoi:
            self.client.post(
                f'/api/v1/hr/leave-requests/{demande.id}/approve/', {}, format='json')

        envoi.assert_not_called()

    def test_withdrawing_tells_the_manager_to_stop_waiting(self):
        from apps.notifications.models import NotificationType

        demande = LeaveRequest.objects.create(
            company=self.company, employee=self.employee, leave_type=self.cp,
            start_date=date(2026, 6, 8), end_date=date(2026, 6, 9),
            days_count=Decimal('2'), status='pending')

        response = self.client.post(
            f'/api/v1/hr/me/leave/{demande.id}/cancel/', {}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(
            self._notifications(NotificationType.LEAVE_CANCELLED).exists())


class LeaveApprovalCircuitTests(HrAPITestCase):
    """Le circuit de validation vaut aussi pour les demandes du téléphone."""

    def _circuit(self):
        from apps.approvals.models import ApprovalPolicy, ApprovalStep

        politique = ApprovalPolicy.objects.create(
            company=self.company, document_type='hr.leave_request',
            name='Tout congé', is_active=True)
        ApprovalStep.objects.create(
            policy=politique, order=1, approver_type='role',
            approver_role='company_admin', allow_self_approval=True)
        return politique

    def _demander_depuis_le_mobile(self):
        return self.client.post('/api/v1/hr/me/leave/', {
            'leave_type': self.cp.id,
            'start_date': '2026-06-08', 'end_date': '2026-06-09',
        }, format='json')

    def test_a_request_from_the_phone_opens_the_circuit(self):
        """Le libre-service mobile n'ouvrait aucun circuit.

        Une société ayant configuré une politique la voyait contournée par
        l'application — c'est-à-dire par le canal d'où viennent presque toutes
        les demandes de congé.
        """
        from apps.approvals import engine

        self._circuit()
        response = self._demander_depuis_le_mobile()
        self.assertEqual(response.status_code, 201, response.content)

        demande = LeaveRequest.objects.get(id=response.data['id'])
        self.assertIsNotNone(engine.request_for(demande),
                             "La demande est passée sans circuit de validation.")

    def test_the_circuit_notifies_instead_of_us(self):
        """Sous circuit, le moteur prévient déjà : deux envois feraient sonner
        deux fois pour la même demande."""
        from apps.notifications.models import NotificationType

        self._circuit()
        self._demander_depuis_le_mobile()

        from apps.notifications.models import Notification

        self.assertFalse(
            Notification.objects.filter(
                company=self.company,
                notification_type=NotificationType.LEAVE_REQUESTED).exists())
        self.assertTrue(
            Notification.objects.filter(
                company=self.company,
                notification_type=NotificationType.APPROVAL_REQUESTED).exists())

    def test_without_a_policy_nothing_changes(self):
        from apps.approvals import engine

        response = self._demander_depuis_le_mobile()
        self.assertEqual(response.status_code, 201, response.content)
        demande = LeaveRequest.objects.get(id=response.data['id'])
        self.assertIsNone(engine.request_for(demande))
        self.assertEqual(demande.status, 'pending')

    def test_a_request_under_circuit_cannot_be_decided_directly(self):
        """Garde-fou déjà en place, vérifié depuis le nouveau chemin mobile."""
        self._circuit()
        response = self._demander_depuis_le_mobile()
        demande_id = response.data['id']

        decision = self.client.post(
            f'/api/v1/hr/leave-requests/{demande_id}/approve/', {}, format='json')
        self.assertEqual(decision.status_code, 409, decision.content)


class TeamAttendanceTests(HrAPITestCase):
    """Présence de l'équipe, côté responsable."""

    def test_an_employee_without_a_day_appears_as_not_punched(self):
        """C'est la personne que le responsable cherche : celle qui manque.

        Une liste bâtie sur les journées de travail l'omettrait, puisqu'elle
        n'en a aucune.
        """
        response = self.client.get('/api/v1/hr/attendance/team/')
        self.assertEqual(response.status_code, 200, response.content)
        etats = {e['full_name']: e['state'] for e in response.data['employees']}
        self.assertEqual(etats['Ali Ben Salah'], 'not_punched')
        self.assertEqual(etats['Autre Collègue'], 'not_punched')
        self.assertEqual(response.data['counts']['not_punched'], 2)

    def test_a_punched_day_is_reported_present_with_its_hours(self):
        aujourd_hui = timezone.localtime().date()
        AttendanceDay.objects.create(
            company=self.company, employee=self.employee, date=aujourd_hui,
            status='present', worked_minutes=480, late_minutes=12)

        response = self.client.get('/api/v1/hr/attendance/team/')
        ligne = next(e for e in response.data['employees']
                     if e['employee_id'] == self.employee.id)
        self.assertEqual(ligne['state'], 'present')
        self.assertEqual(Decimal(ligne['worked_hours']), Decimal('8.00'))
        self.assertEqual(ligne['late_minutes'], 12)
        self.assertEqual(response.data['counts']['present'], 1)

    def test_leave_is_not_counted_as_an_absence(self):
        aujourd_hui = timezone.localtime().date()
        AttendanceDay.objects.create(
            company=self.company, employee=self.employee, date=aujourd_hui,
            status='leave', worked_minutes=0, is_paid=True)

        response = self.client.get('/api/v1/hr/attendance/team/')
        ligne = next(e for e in response.data['employees']
                     if e['employee_id'] == self.employee.id)
        self.assertEqual(ligne['state'], 'leave')
        self.assertEqual(response.data['counts']['leave'], 1)
        self.assertEqual(response.data['counts']['absent'], 0)

    def test_inactive_employees_are_left_out(self):
        self.autre_employe.is_active = False
        self.autre_employe.save(update_fields=['is_active'])

        response = self.client.get('/api/v1/hr/attendance/team/')
        noms = [e['full_name'] for e in response.data['employees']]
        self.assertNotIn('Autre Collègue', noms)

    def test_another_companys_staff_never_appears(self):
        Employee.objects.create(
            company=self.other_company, matricule='X001', first_name='Espion',
            last_name='Externe', hire_date=date(2025, 1, 1))
        response = self.client.get('/api/v1/hr/attendance/team/')
        noms = [e['full_name'] for e in response.data['employees']]
        self.assertNotIn('Espion Externe', noms)


class SubscriptionGateTests(HrAPITestCase):
    """L'abonnement ouvre le module, pas une condition dispersée dans le code."""

    def test_payroll_is_closed_on_a_lower_plan(self):
        self.company.plan = 'starter'
        self.company.save(update_fields=['plan'])
        period = PayrollPeriod.objects.create(company=self.company, year=2026, month=7)

        response = self.client.post(
            f'/api/v1/hr/periods/{period.id}/calculate/', {}, format='json')
        self.assertEqual(response.status_code, 403)
        self.assertIn('abonnement', response.data['detail'].lower())

    def test_personnel_records_stay_open_on_starter(self):
        """Le dossier du personnel relève du socle, pas de l'option paie."""
        self.company.plan = 'starter'
        self.company.save(update_fields=['plan'])
        self.assertEqual(self.client.get('/api/v1/hr/employees/').status_code, 200)


class PayslipPdfTests(HrAPITestCase):
    """Le PDF reprend les montants figés, il ne les recalcule pas."""

    def setUp(self):
        super().setUp()
        self.period = PayrollPeriod.objects.create(
            company=self.company, year=2026, month=6)
        for n in range(1, 27):
            AttendanceDay.objects.create(
                company=self.company, employee=self.employee, date=date(2026, 6, n),
                status='present', worked_minutes=480, is_paid=True)
        self.client.post(f'/api/v1/hr/periods/{self.period.id}/calculate/', {}, format='json')
        self.bulletin = Payslip.objects.get(period=self.period, employee=self.employee)

    def test_html_contains_the_mandatory_mentions(self):
        from apps.hr.payslip_pdf import build_payslip_html

        html = build_payslip_html(self.bulletin)
        self.assertIn(self.employee.full_name, html)
        self.assertIn(self.employee.matricule, html)
        self.assertIn('BULLETIN DE PAIE', html)
        self.assertIn('juin 2026'.upper(), html.upper())
        self.assertIn('NET À PAYER', html)
        self.assertIn('CNSS', html)

    def test_html_shows_the_frozen_amounts(self):
        from apps.core.money import format_tnd
        from apps.hr.payslip_pdf import build_payslip_html

        html = build_payslip_html(self.bulletin)
        self.assertIn(format_tnd(self.bulletin.net_salary), html)
        self.assertIn(format_tnd(self.bulletin.gross_salary), html)
        self.assertIn(format_tnd(self.bulletin.total_cost), html)

    def test_provisional_payslip_is_flagged(self):
        from apps.hr.payslip_pdf import build_payslip_html

        self.assertIn('provisoire', build_payslip_html(self.bulletin))
        self.bulletin.is_locked = True
        self.assertIn('verrouillé', build_payslip_html(self.bulletin))

    def test_filename_is_readable(self):
        from apps.hr.payslip_pdf import payslip_filename

        self.assertEqual(payslip_filename(self.bulletin), 'bulletin_E001_2026-06.pdf')

    def test_pdf_endpoint_degrades_cleanly_without_weasyprint(self):
        """Sans weasyprint, on renvoie 503 explicite plutôt qu'une 500."""
        response = self.client.get(f'/api/v1/hr/payslips/{self.bulletin.id}/pdf/')
        self.assertIn(response.status_code, (200, 503))
        if response.status_code == 200:
            self.assertEqual(response['Content-Type'], 'application/pdf')
        else:
            self.assertIn('weasyprint', response.data['error'].lower())


class SocialDeclarationAPITests(HrAPITestCase):
    def setUp(self):
        super().setUp()
        self.period = PayrollPeriod.objects.create(
            company=self.company, year=2026, month=6)
        for n in range(1, 27):
            AttendanceDay.objects.create(
                company=self.company, employee=self.employee, date=date(2026, 6, n),
                status='present', worked_minutes=480, is_paid=True)
        self.client.post(f'/api/v1/hr/periods/{self.period.id}/calculate/', {}, format='json')

    def test_cnss_declaration(self):
        response = self.client.get('/api/v1/hr/declarations/?type=cnss&year=2026&quarter=2')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data['quarter'], 2)
        self.assertGreater(Decimal(response.data['total_due']), Decimal('0'))
        self.assertEqual(
            Decimal(response.data['total_due']),
            Decimal(response.data['employee_share']) + Decimal(response.data['employer_share']))

    def test_missing_cnss_numbers_are_listed(self):
        response = self.client.get('/api/v1/hr/declarations/?type=cnss&year=2026&quarter=2')
        self.assertIn(self.employee.full_name, response.data['missing_cnss_number'])

    def test_employer_declaration(self):
        """Le calcul de période porte sur TOUS les employés actifs, pas un seul."""
        response = self.client.get('/api/v1/hr/declarations/?type=employer&year=2026')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data['headcount'], 2)
        noms = {l['employee'] for l in response.data['rows']}
        self.assertIn(self.employee.full_name, noms)
        self.assertIn(self.autre_employe.full_name, noms)

    def test_invalid_quarter_returns_400(self):
        response = self.client.get('/api/v1/hr/declarations/?type=cnss&year=2026&quarter=9')
        self.assertEqual(response.status_code, 400)


class EmployeeAccessTests(HrAPITestCase):
    """Ouvrir un accès applicatif depuis la fiche employé."""

    BASE = '/api/v1/hr/employees/'

    def test_grant_creates_an_account_without_backoffice_access(self):
        from apps.users.models import UserCompanyRole

        response = self.client.post(
            f'{self.BASE}{self.autre_employe.id}/grant_access/',
            {'email': 'sonia@demo.tn'}, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertTrue(response.data['account_created'])

        self.autre_employe.refresh_from_db()
        self.assertIsNotNone(self.autre_employe.user)

        role = UserCompanyRole.objects.get(
            user=self.autre_employe.user, company=self.company)
        self.assertEqual(role.role, 'user')
        # Aucun module : l'employé n'accède qu'à son espace personnel.
        self.assertEqual(role.allowed_modules, [])

    def test_new_account_has_no_usable_password(self):
        """On ne fabrique pas un secret qu'il faudrait transmettre en clair."""
        self.client.post(f'{self.BASE}{self.autre_employe.id}/grant_access/',
                         {'email': 'sonia@demo.tn'}, format='json')
        self.autre_employe.refresh_from_db()
        self.assertFalse(self.autre_employe.user.has_usable_password())

    def test_agent_role_opens_field_modules_only(self):
        from apps.users.models import UserCompanyRole

        self.client.post(f'{self.BASE}{self.autre_employe.id}/grant_access/',
                         {'email': 'agent@demo.tn', 'role': 'agent'}, format='json')
        self.autre_employe.refresh_from_db()
        role = UserCompanyRole.objects.get(
            user=self.autre_employe.user, company=self.company)
        self.assertEqual(set(role.allowed_modules), {'planning', 'passages', 'scan'})

    def test_privileged_roles_are_refused(self):
        """Créer un admin depuis une fiche employé serait une élévation déguisée."""
        for role in ('company_admin', 'super_admin', 'manager'):
            response = self.client.post(
                f'{self.BASE}{self.autre_employe.id}/grant_access/',
                {'email': 'x@demo.tn', 'role': role}, format='json')
            self.assertEqual(response.status_code, 400, role)

    def test_existing_account_is_linked_not_duplicated(self):
        from django.contrib.auth import get_user_model

        User = get_user_model()
        avant = User.objects.count()
        response = self.client.post(
            f'{self.BASE}{self.autre_employe.id}/grant_access/',
            {'email': self.other_user.email}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(response.data['account_created'])
        self.assertEqual(User.objects.count(), avant)

    def test_account_already_used_by_another_employee_is_refused(self):
        response = self.client.post(
            f'{self.BASE}{self.autre_employe.id}/grant_access/',
            {'email': self.user.email}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('autre employé', response.data['error'])

    def test_grant_without_email_is_refused(self):
        response = self.client.post(
            f'{self.BASE}{self.autre_employe.id}/grant_access/', {}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_revoke_detaches_without_deleting(self):
        from django.contrib.auth import get_user_model
        from apps.users.models import UserCompanyRole

        User = get_user_model()
        avant = User.objects.count()

        response = self.client.post(f'{self.BASE}{self.employee.id}/revoke_access/',
                                    {}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.employee.refresh_from_db()
        self.assertIsNone(self.employee.user)
        # Le compte survit : il peut porter un historique ailleurs.
        self.assertEqual(User.objects.count(), avant)
        self.assertFalse(UserCompanyRole.objects.get(
            user=self.user, company=self.company).is_active)

    def test_self_service_works_with_no_module_at_all(self):
        """Un employé sans aucun module doit pouvoir pointer et voir ses congés."""
        from apps.users.models import UserCompanyRole

        UserCompanyRole.objects.filter(user=self.user, company=self.company).update(
            role='user', allowed_modules=[])

        self.assertEqual(self.client.get('/api/v1/hr/me/').status_code, 200)
        self.assertEqual(self.client.post('/api/v1/hr/me/punch/', {}, format='json').status_code, 201)
        # …mais pas au back-office RH.
        self.assertEqual(self.client.get('/api/v1/hr/employees/').status_code, 403)


class PortailSalarieTests(HrAPITestCase):
    """Libre-service : ce que le salarié obtient sans accès au back-office RH.

    Le point à ne jamais perdre de vue : ces routes contournent le cloisonnement
    par section (un ouvrier n'a aucun module coché). Leur seule protection est
    de ne résoudre l'employé que depuis le compte connecté.
    """

    BASE = '/api/v1/hr/me/'

    def test_bulletin_pdf_du_salarie_connecte(self):
        from apps.hr.models import PayrollPeriod, Payslip

        periode = PayrollPeriod.objects.create(
            company=self.company, year=2026, month=7)
        bulletin = Payslip.objects.create(
            company=self.company, employee=self.employee, period=periode)

        reponse = self.client.get(f'{self.BASE}payslips/{bulletin.id}/pdf/')
        # 200 si le moteur PDF est disponible, 503 sinon — jamais 403 ni 404 :
        # c'est bien son bulletin.
        self.assertIn(reponse.status_code, (200, 503))

    def test_le_bulletin_d_un_collegue_est_introuvable(self):
        from apps.hr.models import PayrollPeriod, Payslip

        periode = PayrollPeriod.objects.create(
            company=self.company, year=2026, month=8)
        autre = Payslip.objects.create(
            company=self.company, employee=self.autre_employe, period=periode)

        reponse = self.client.get(f'{self.BASE}payslips/{autre.id}/pdf/')
        self.assertEqual(reponse.status_code, 404)

    def test_pieces_confidentielles_exclues(self):
        """Le doute se tranche dans le sens qui ne fuit pas."""
        from django.contrib.contenttypes.models import ContentType
        from django.core.files.uploadedfile import SimpleUploadedFile

        from apps.core.models import Document

        ct = ContentType.objects.get_for_model(Employee)
        Document.objects.create(
            company=self.company, content_type=ct, object_id=self.employee.pk,
            title='Attestation de travail', is_confidential=False,
            file=SimpleUploadedFile('a.pdf', b'%PDF', content_type='application/pdf'))
        Document.objects.create(
            company=self.company, content_type=ct, object_id=self.employee.pk,
            title='Note disciplinaire', is_confidential=True,
            file=SimpleUploadedFile('n.pdf', b'%PDF', content_type='application/pdf'))

        titres = [d['title'] for d in self.client.get(f'{self.BASE}documents/').data]
        self.assertEqual(titres, ['Attestation de travail'])

    def test_demande_d_attestation(self):
        reponse = self.client.post(f'{self.BASE}requests/', {
            'kind': 'work_certificate', 'message': 'Pour un dossier de crédit',
        }, format='json')
        self.assertEqual(reponse.status_code, 201, reponse.content)
        self.assertEqual(reponse.data['status'], 'pending')

        liste = self.client.get(f'{self.BASE}requests/')
        self.assertEqual(len(liste.data), 1)

    def test_nature_de_demande_inconnue_refusee(self):
        reponse = self.client.post(f'{self.BASE}requests/', {'kind': 'inventée'},
                                   format='json')
        self.assertEqual(reponse.status_code, 400)

    def test_le_salarie_ne_tranche_pas_sa_propre_demande(self):
        creation = self.client.post(f'{self.BASE}requests/',
                                    {'kind': 'advance', 'amount': '500.000'},
                                    format='json')
        demande_id = creation.data['id']

        # Le statut transmis en création est ignoré (lecture seule).
        self.assertEqual(creation.data['status'], 'pending')

        # Et la décision passe par le back-office, gardé par le module RH.
        from apps.hr.models import EmployeeRequest
        self.assertEqual(EmployeeRequest.objects.get(pk=demande_id).status, 'pending')

    def test_mise_a_jour_de_ses_coordonnees(self):
        reponse = self.client.patch(f'{self.BASE}contact-details/',
                                    {'phone': '20 123 456'}, format='json')
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.employee.refresh_from_db()
        self.assertEqual(self.employee.phone, '20 123 456')

    def test_le_rib_ne_se_change_pas_en_libre_service(self):
        """Vecteur de fraude classique : un salaire qui part ailleurs."""
        ancien = self.employee.bank_rib
        reponse = self.client.patch(f'{self.BASE}contact-details/',
                                    {'bank_rib': '99999999999999999999'}, format='json')
        self.assertEqual(reponse.status_code, 400)
        self.employee.refresh_from_db()
        self.assertEqual(self.employee.bank_rib, ancien)

    def test_le_salaire_ne_se_change_pas_non_plus(self):
        from decimal import Decimal

        self.client.patch(f'{self.BASE}contact-details/',
                          {'base_salary': '9999.000'}, format='json')
        self.employee.refresh_from_db()
        self.assertEqual(self.employee.base_salary, Decimal('1200.000'))


class DemandesSalariesBackOfficeTests(HrAPITestCase):
    BASE = '/api/v1/hr/employee-requests/'

    def _demande(self, **extra):
        from apps.hr.models import EmployeeRequest

        champs = {'company': self.company, 'employee': self.employee,
                  'kind': 'work_certificate'}
        champs.update(extra)
        return EmployeeRequest.objects.create(**champs)

    def test_traitement_d_une_demande(self):
        demande = self._demande()
        reponse = self.client.post(f'{self.BASE}{demande.id}/approve/',
                                   {'note': 'Attestation remise'}, format='json')
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertEqual(reponse.data['status'], 'approved')
        self.assertEqual(reponse.data['decision_note'], 'Attestation remise')

    def test_une_demande_ne_se_tranche_qu_une_fois(self):
        demande = self._demande()
        self.client.post(f'{self.BASE}{demande.id}/refuse/', {}, format='json')
        seconde = self.client.post(f'{self.BASE}{demande.id}/approve/', {}, format='json')
        self.assertEqual(seconde.status_code, 400)

    def test_pas_de_creation_depuis_le_back_office(self):
        """Écrire une demande à la place de quelqu'un vide la trace de son sens."""
        reponse = self.client.post(self.BASE, {
            'employee': self.employee.id, 'kind': 'advance'}, format='json')
        self.assertEqual(reponse.status_code, 405)
