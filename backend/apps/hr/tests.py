# backend/apps/hr/tests.py
"""Tests du module RH.

Le test central est ``test_two_short_passages_still_pay_a_full_day`` : il
verrouille la règle métier qui justifie tout le module — le temps de travail
vient du pointage, pas de la somme des interventions.
"""
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from apps.companies.models import Company
from apps.hr.attendance import compute_day, pair_punches, rebuild_day, rebuild_range
from apps.hr.leave import (
    LeaveError, accrue, approve, cancel, compute_days, get_balance,
    seed_leave_types, sick_leave_split, submit, working_days,
)
from apps.hr.declarations import (
    cnss_amount_for_period, cnss_declaration, employer_declaration,
)
from apps.hr.defaults import seed_payroll_defaults
from apps.hr.models import (
    AttendanceDay, AttendancePunch, Employee, IncomeTaxBracket, LeaveBalance,
    LeaveRequest, LeaveType, PayrollPeriod, PublicHoliday, SocialContribution,
    WorkSchedule,
)
from apps.hr.payroll import (
    PayrollError, active_contributions, close_period, compute_income_tax,
    compute_payslip, compute_period, compute_taxable_base, get_settings,
    tax_brackets, theoretical_working_days,
)


def horodate(jour, h, m=0):
    return timezone.make_aware(datetime.combine(jour, time(h, m)))


class HrBaseTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            name='RH SARL', legal_name='RH SARL',
            registration_number='RC-RH', tax_id='TAX-RH',
        )
        cls.schedule = WorkSchedule.objects.create(
            company=cls.company, name='Terrain 48 h', is_default=True,
            weekly_hours=Decimal('48.00'), days_per_week=6,
            start_time=time(8, 0), end_time=time(17, 0),
            break_minutes=60, late_tolerance_minutes=10,
        )
        cls.employee = Employee.objects.create(
            company=cls.company, matricule='E001',
            first_name='Ali', last_name='Ben Salah',
            hire_date=date(2024, 1, 15), base_salary=Decimal('1200.000'),
        )

    def pointe(self, jour, h_in, m_in, h_out, m_out, **extra):
        AttendancePunch.objects.create(
            company=self.company, employee=self.employee, direction='in',
            punched_at=horodate(jour, h_in, m_in), **extra)
        AttendancePunch.objects.create(
            company=self.company, employee=self.employee, direction='out',
            punched_at=horodate(jour, h_out, m_out), **extra)


class WorkScheduleTests(HrBaseTestCase):
    def test_monthly_base_depends_on_the_regime(self):
        """173,33 h en 40 h, 208 h en 48 h : le dénominateur de tout prorata."""
        self.assertEqual(self.schedule.monthly_hours, Decimal('208.00'))
        self.assertEqual(self.schedule.daily_hours, Decimal('8.00'))

        bureau = WorkSchedule.objects.create(
            company=self.company, name='Bureau 40 h',
            weekly_hours=Decimal('40.00'), days_per_week=5)
        self.assertEqual(bureau.monthly_hours, Decimal('173.33'))
        self.assertEqual(bureau.daily_hours, Decimal('8.00'))

    def test_only_one_default_schedule_per_company(self):
        from django.db.utils import IntegrityError

        with self.assertRaises(IntegrityError):
            WorkSchedule.objects.create(
                company=self.company, name='Autre défaut', is_default=True)

    def test_employee_falls_back_to_company_default(self):
        self.assertEqual(self.employee.schedule, self.schedule)

        propre = WorkSchedule.objects.create(
            company=self.company, name='Nuit', weekly_hours=Decimal('40.00'))
        self.employee.work_schedule = propre
        self.assertEqual(self.employee.schedule, propre)


class EmployeeTests(HrBaseTestCase):
    def test_employee_without_app_account(self):
        """Une femme de ménage doit être payée sans jamais ouvrir l'app."""
        gardien = Employee.objects.create(
            company=self.company, matricule='E002', first_name='Salah',
            last_name='Gardien', hire_date=date(2025, 6, 1))
        self.assertIsNone(gardien.user)
        self.assertEqual(gardien.full_name, 'Salah Gardien')

    def test_matricule_unique_per_company_only(self):
        """Deux sociétés peuvent avoir chacune leur E001."""
        from django.db.utils import IntegrityError

        autre = Company.objects.create(
            name='Autre', legal_name='Autre',
            registration_number='RC-A2', tax_id='TAX-A2')
        Employee.objects.create(
            company=autre, matricule='E001', first_name='Autre',
            last_name='Employé', hire_date=date(2025, 1, 1))

        with self.assertRaises(IntegrityError):
            Employee.objects.create(
                company=self.company, matricule='E001', first_name='Doublon',
                last_name='Interdit', hire_date=date(2025, 1, 1))

    def test_seniority_in_completed_months(self):
        self.assertEqual(self.employee.seniority_months(date(2025, 1, 14)), 11)
        self.assertEqual(self.employee.seniority_months(date(2025, 1, 15)), 12)
        # Une date antérieure à l'embauche ne produit pas d'ancienneté négative.
        self.assertEqual(self.employee.seniority_months(date(2023, 1, 1)), 0)

    def test_employment_period(self):
        self.assertFalse(self.employee.is_employed_on(date(2024, 1, 14)))
        self.assertTrue(self.employee.is_employed_on(date(2024, 1, 15)))

        self.employee.departure_date = date(2026, 3, 31)
        self.assertTrue(self.employee.is_employed_on(date(2026, 3, 31)))
        self.assertFalse(self.employee.is_employed_on(date(2026, 4, 1)))

    def test_departure_before_hire_is_refused(self):
        from django.core.exceptions import ValidationError

        self.employee.departure_date = date(2023, 1, 1)
        with self.assertRaises(ValidationError):
            self.employee.clean()


class OrganigrammeTests(HrBaseTestCase):
    """Rattachement hiérarchique : facultatif, mais jamais incohérent.

    Il alimente les circuits de validation qui désignent « le responsable du
    demandeur » (apps.approvals). Une boucle y ferait tourner la résolution
    indéfiniment, d'où un refus à la saisie plutôt qu'une protection au parcours.
    """

    def _employe(self, matricule, **extra):
        return Employee.objects.create(
            company=self.company, matricule=matricule, first_name=matricule,
            last_name='Test', hire_date=date(2025, 1, 1), **extra)

    def test_rattachement_facultatif(self):
        """Une structure de cinq personnes n'a pas d'organigramme à saisir."""
        self.assertIsNone(self.employee.manager)
        self.employee.full_clean()

    def test_chaine_hierarchique(self):
        directeur = self._employe('D001')
        chef = self._employe('C001', manager=directeur)
        agent = self._employe('A001', manager=chef)
        self.assertEqual(
            [e.pk for e in agent.chain_of_command()], [chef.pk, directeur.pk])

    def test_boucle_refusee(self):
        from django.core.exceptions import ValidationError

        chef = self._employe('C002')
        agent = self._employe('A002', manager=chef)
        chef.manager = agent
        with self.assertRaises(ValidationError):
            chef.full_clean()

    def test_auto_rattachement_refuse(self):
        from django.core.exceptions import ValidationError

        agent = self._employe('A003')
        agent.manager = agent
        with self.assertRaises(ValidationError):
            agent.full_clean()

    def test_responsable_d_une_autre_societe_refuse(self):
        from django.core.exceptions import ValidationError

        autre = Company.objects.create(
            name='Voisine', legal_name='Voisine',
            registration_number='RC-V', tax_id='TAX-V')
        etranger = Employee.objects.create(
            company=autre, matricule='X001', first_name='Externe',
            last_name='Voisin', hire_date=date(2025, 1, 1))

        agent = self._employe('A004')
        agent.manager = etranger
        with self.assertRaises(ValidationError):
            agent.full_clean()

    def test_chaine_bornee_sur_donnee_corrompue(self):
        """Un import peut porter une boucle que ``clean`` n'a jamais vue."""
        a = self._employe('B001')
        b = self._employe('B002', manager=a)
        Employee.objects.filter(pk=a.pk).update(manager=b)
        a.refresh_from_db()
        self.assertLessEqual(len(a.chain_of_command()), 10)


class PunchPairingTests(HrBaseTestCase):
    def test_pairs_in_chronological_order(self):
        jour = date(2026, 6, 1)
        self.pointe(jour, 8, 0, 12, 0)
        self.pointe(jour, 13, 0, 17, 0)

        paires, anomalies = pair_punches(list(AttendancePunch.objects.all()))
        self.assertEqual(len(paires), 2)
        self.assertEqual(anomalies, [])

    def test_missing_exit_is_flagged_not_guessed(self):
        """Un oubli de sortie ne doit jamais produire un temps inventé."""
        jour = date(2026, 6, 2)
        AttendancePunch.objects.create(
            company=self.company, employee=self.employee, direction='in',
            punched_at=horodate(jour, 8, 0))

        paires, anomalies = pair_punches(list(AttendancePunch.objects.all()))
        self.assertEqual(paires, [])
        self.assertEqual(len(anomalies), 1)

        calcul = compute_day(self.employee, jour)
        self.assertEqual(calcul['worked_minutes'], 0)

    def test_exit_without_entry_is_flagged(self):
        jour = date(2026, 6, 3)
        AttendancePunch.objects.create(
            company=self.company, employee=self.employee, direction='out',
            punched_at=horodate(jour, 17, 0))
        paires, anomalies = pair_punches(list(AttendancePunch.objects.all()))
        self.assertEqual(paires, [])
        self.assertEqual(len(anomalies), 1)


class WorkedTimeTests(HrBaseTestCase):
    def test_two_short_passages_still_pay_a_full_day(self):
        """LA règle du module.

        L'agent réalise deux interventions de 45 minutes seulement, mais il a
        pointé de 8 h à 17 h : trajets, attente et préparation font partie de
        son temps de travail. Il a fait sa journée, il est payé pour une
        journée. Compter la somme des passages donnerait 1 h 30 — ce serait
        faux, et illégal.
        """
        jour = date(2026, 6, 8)
        self.pointe(jour, 8, 0, 17, 0)

        day = rebuild_day(self.employee, jour)
        self.assertEqual(day.status, 'present')
        self.assertTrue(day.is_paid)
        # 9 h de présence − 1 h de pause = 8 h, la journée complète.
        self.assertEqual(day.worked_minutes, 8 * 60)
        self.assertEqual(day.worked_hours, Decimal('8.00'))
        self.assertEqual(day.overtime_minutes, 0)

    def test_break_is_deducted(self):
        jour = date(2026, 6, 9)
        self.pointe(jour, 8, 0, 16, 0)          # 8 h de présence
        day = rebuild_day(self.employee, jour)
        self.assertEqual(day.worked_minutes, 7 * 60)   # moins 1 h de pause

    def test_split_shift_sums_both_periods(self):
        """Pointage en deux temps : la pause réelle n'est pas comptée."""
        jour = date(2026, 6, 10)
        self.pointe(jour, 8, 0, 12, 0)
        self.pointe(jour, 13, 0, 17, 0)
        day = rebuild_day(self.employee, jour)
        # 8 h de présence effective, la pause déjeuner étant déjà hors pointage.
        self.assertEqual(day.worked_minutes, 7 * 60)

    def test_short_presence_does_not_go_negative(self):
        """Une demi-heure de présence ne doit pas produire un temps négatif."""
        jour = date(2026, 6, 11)
        self.pointe(jour, 8, 0, 8, 30)
        day = rebuild_day(self.employee, jour)
        self.assertEqual(day.worked_minutes, 30)

    def test_overtime_beyond_the_daily_norm(self):
        jour = date(2026, 6, 12)
        self.pointe(jour, 8, 0, 19, 0)          # 11 h − 1 h = 10 h
        day = rebuild_day(self.employee, jour)
        self.assertEqual(day.worked_minutes, 10 * 60)
        self.assertEqual(day.overtime_minutes, 2 * 60)   # au-delà de 8 h

    def test_lateness_uses_the_tolerance(self):
        jour = date(2026, 6, 15)
        self.pointe(jour, 8, 8, 17, 0)          # 8 min : sous la tolérance
        self.assertEqual(rebuild_day(self.employee, jour).late_minutes, 0)

        AttendancePunch.objects.all().delete()
        jour = date(2026, 6, 16)
        self.pointe(jour, 8, 40, 17, 0)         # 40 min − 10 de tolérance
        self.assertEqual(rebuild_day(self.employee, jour).late_minutes, 30)

    def test_early_leave(self):
        jour = date(2026, 6, 17)
        self.pointe(jour, 8, 0, 16, 0)          # 1 h avant, − 10 min tolérés
        self.assertEqual(rebuild_day(self.employee, jour).early_leave_minutes, 50)

    def test_no_punch_becomes_an_unpaid_absence(self):
        jour = date(2026, 6, 18)
        day = rebuild_day(self.employee, jour)
        self.assertEqual(day.status, 'absent')
        self.assertFalse(day.is_paid)

    def test_leave_day_is_not_downgraded_to_absence(self):
        """Un congé posé n'est pas requalifié en absence faute de pointage."""
        jour = date(2026, 6, 19)
        AttendanceDay.objects.create(
            company=self.company, employee=self.employee, date=jour,
            status='leave', is_paid=True)

        day = rebuild_day(self.employee, jour)
        self.assertEqual(day.status, 'leave')
        self.assertTrue(day.is_paid)

    def test_validated_day_is_never_overwritten(self):
        """La validation d'un responsable est un acte de gestion, pas un calcul."""
        jour = date(2026, 6, 22)
        day = AttendanceDay.objects.create(
            company=self.company, employee=self.employee, date=jour,
            status='present', worked_minutes=480,
            validated_at=timezone.now(), comment='Corrigé manuellement')

        self.pointe(jour, 8, 0, 10, 0)
        rebuilt = rebuild_day(self.employee, jour)
        self.assertEqual(rebuilt.worked_minutes, 480)
        self.assertEqual(rebuilt.comment, 'Corrigé manuellement')


class GeolocationTests(HrBaseTestCase):
    def test_punch_carries_its_coordinates(self):
        """« D'où a-t-il pointé ? » — la question de tout employeur."""
        punch = AttendancePunch.objects.create(
            company=self.company, employee=self.employee, direction='in',
            punched_at=horodate(date(2026, 6, 23), 8, 0),
            latitude=Decimal('36.80652500'), longitude=Decimal('10.18150000'),
            accuracy_m=12, source='mobile', device='Android 14')

        self.assertTrue(punch.has_location)
        self.assertEqual(punch.accuracy_m, 12)

    def test_punch_without_location_is_allowed(self):
        """GPS refusé ou indisponible : on pointe quand même, sans mentir."""
        punch = AttendancePunch.objects.create(
            company=self.company, employee=self.employee, direction='in',
            punched_at=horodate(date(2026, 6, 24), 8, 0), source='web')
        self.assertFalse(punch.has_location)


class RebuildRangeTests(HrBaseTestCase):
    def test_range_skips_days_outside_employment(self):
        recrue = Employee.objects.create(
            company=self.company, matricule='E010', first_name='Nouvelle',
            last_name='Recrue', hire_date=date(2026, 6, 15))

        jours = rebuild_range(recrue, date(2026, 6, 10), date(2026, 6, 20))
        self.assertEqual(len(jours), 6)                     # du 15 au 20
        self.assertEqual(min(d.date for d in jours), date(2026, 6, 15))


class LeaveCountingTests(HrBaseTestCase):
    """Décompte des jours : ne prendre à l'employé que ce qu'il consomme."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        seed_leave_types(cls.company)
        cls.cp = LeaveType.objects.get(company=cls.company, code='CP')
        cls.mal = LeaveType.objects.get(company=cls.company, code='MAL')

    def test_sunday_is_not_deducted(self):
        """Régime 6 jours : le dimanche est chômé, il ne coûte pas un jour."""
        # Vendredi 5 → lundi 8 juin 2026 : dimanche 7 exclu.
        jours = working_days(self.employee, date(2026, 6, 5), date(2026, 6, 8), self.cp)
        self.assertEqual(jours, Decimal('3'))

    def test_public_holiday_is_not_deducted(self):
        PublicHoliday.objects.create(
            company=self.company, date=date(2026, 6, 9), name='Fête test')
        jours = working_days(self.employee, date(2026, 6, 8), date(2026, 6, 10), self.cp)
        self.assertEqual(jours, Decimal('2'))

    def test_five_day_week_excludes_saturday_too(self):
        bureau = WorkSchedule.objects.create(
            company=self.company, name='Bureau', weekly_hours=Decimal('40.00'),
            days_per_week=5)
        self.employee.work_schedule = bureau
        self.employee.save()
        # Vendredi 5 → lundi 8 : samedi ET dimanche exclus.
        self.assertEqual(
            working_days(self.employee, date(2026, 6, 5), date(2026, 6, 8), self.cp),
            Decimal('2'))

    def test_half_days(self):
        req = LeaveRequest(
            company=self.company, employee=self.employee, leave_type=self.cp,
            start_date=date(2026, 6, 8), end_date=date(2026, 6, 10),
            half_day_start=True)
        self.assertEqual(compute_days(req), Decimal('2.5'))

    def test_single_day_never_falls_to_zero(self):
        """Deux demi-journées sur une seule journée ne l'annulent pas."""
        req = LeaveRequest(
            company=self.company, employee=self.employee, leave_type=self.cp,
            start_date=date(2026, 6, 8), end_date=date(2026, 6, 8),
            half_day_start=True, half_day_end=True)
        self.assertEqual(compute_days(req), Decimal('0.5'))

    def test_end_before_start_is_refused(self):
        with self.assertRaises(LeaveError):
            working_days(self.employee, date(2026, 6, 10), date(2026, 6, 5), self.cp)


class LeaveBalanceTests(HrBaseTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        seed_leave_types(cls.company)
        cls.cp = LeaveType.objects.get(company=cls.company, code='CP')

    def test_accrual_is_prorated_on_months_worked(self):
        """Un employé embauché en septembre n'a pas droit à l'année pleine."""
        recrue = Employee.objects.create(
            company=self.company, matricule='E020', first_name='Septembre',
            last_name='Recrue', hire_date=date(2026, 9, 1))
        solde = accrue(recrue, self.cp, 2026, as_of=date(2026, 12, 31))
        self.assertEqual(solde.acquired_days, Decimal('4.0'))   # sept→déc

    def test_accrual_is_capped_by_the_annual_quota(self):
        solde = accrue(self.employee, self.cp, 2026, as_of=date(2026, 12, 31))
        self.assertEqual(solde.acquired_days, Decimal('12.0'))

    def test_remaining_includes_carry_over_and_adjustment(self):
        solde = get_balance(self.employee, self.cp, 2026)
        solde.acquired_days = Decimal('12')
        solde.carried_over_days = Decimal('3')
        solde.adjustment_days = Decimal('-1')
        solde.taken_days = Decimal('4')
        self.assertEqual(solde.remaining_days, Decimal('10'))


class LeaveWorkflowTests(HrBaseTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        seed_leave_types(cls.company)
        cls.cp = LeaveType.objects.get(company=cls.company, code='CP')
        cls.mal = LeaveType.objects.get(company=cls.company, code='MAL')
        cls.ss = LeaveType.objects.get(company=cls.company, code='SS')

    def _demande(self, leave_type, debut, fin, **extra):
        return LeaveRequest(
            company=self.company, employee=self.employee, leave_type=leave_type,
            start_date=debut, end_date=fin, **extra)

    def test_submit_computes_days_and_checks_balance(self):
        accrue(self.employee, self.cp, 2026, as_of=date(2026, 12, 31))
        req = submit(self._demande(self.cp, date(2026, 6, 8), date(2026, 6, 10)))
        self.assertEqual(req.status, 'pending')
        self.assertEqual(req.days_count, Decimal('3'))

    def test_insufficient_balance_is_refused(self):
        accrue(self.employee, self.cp, 2026, as_of=date(2026, 1, 31))   # 1 jour acquis
        with self.assertRaises(LeaveError) as ctx:
            submit(self._demande(self.cp, date(2026, 1, 5), date(2026, 1, 20)))
        self.assertIn('Solde insuffisant', str(ctx.exception))

    def test_sick_leave_is_never_blocked_by_a_balance(self):
        """On ne refuse pas un arrêt maladie parce qu'un compteur est à zéro."""
        req = self._demande(self.mal, date(2026, 6, 8), date(2026, 6, 12))
        submit(req)
        self.assertEqual(req.status, 'pending')

    def test_overlapping_request_is_refused(self):
        accrue(self.employee, self.cp, 2026, as_of=date(2026, 12, 31))
        submit(self._demande(self.cp, date(2026, 6, 8), date(2026, 6, 10)))
        with self.assertRaises(LeaveError) as ctx:
            submit(self._demande(self.cp, date(2026, 6, 10), date(2026, 6, 12)))
        self.assertIn('déjà', str(ctx.exception))

    def test_approval_debits_balance_and_marks_the_days(self):
        """Le solde est débité et les journées marquées.

        Les droits sont réactualisés à la date du jour au moment du contrôle :
        on ne consomme pas des jours qu'on n'a pas encore acquis. L'attendu se
        calcule donc à partir des droits réels, pour que le test ne dépende pas
        du mois où il tourne.
        """
        req = submit(self._demande(self.cp, date(2026, 6, 8), date(2026, 6, 10)))
        acquis = get_balance(self.employee, self.cp, 2026).acquired_days
        approve(req)

        solde = get_balance(self.employee, self.cp, 2026)
        self.assertEqual(solde.taken_days, Decimal('3'))
        self.assertEqual(solde.remaining_days, acquis - Decimal('3'))

        jours = AttendanceDay.objects.filter(
            employee=self.employee, date__range=(date(2026, 6, 8), date(2026, 6, 10)))
        self.assertEqual(jours.count(), 3)
        for j in jours:
            self.assertEqual(j.status, 'leave')
            self.assertTrue(j.is_paid, "un congé annuel est payé")

    def test_unpaid_leave_marks_days_as_unpaid(self):
        req = submit(self._demande(self.ss, date(2026, 6, 8), date(2026, 6, 9)))
        approve(req)
        for j in AttendanceDay.objects.filter(employee=self.employee):
            self.assertFalse(j.is_paid)

    def test_certificate_required_for_sick_leave(self):
        req = submit(self._demande(self.mal, date(2026, 6, 8), date(2026, 6, 12)))
        with self.assertRaises(LeaveError) as ctx:
            approve(req)
        self.assertIn('justificatif', str(ctx.exception).lower())

    def test_leave_does_not_consume_rest_days_or_holidays(self):
        """Un congé qui enjambe un dimanche laisse ce dimanche en repos."""
        PublicHoliday.objects.create(
            company=self.company, date=date(2026, 6, 9), name='Fête test')
        accrue(self.employee, self.cp, 2026, as_of=date(2026, 12, 31))
        req = submit(self._demande(self.cp, date(2026, 6, 5), date(2026, 6, 10)))
        approve(req)

        par_date = {d.date: d for d in AttendanceDay.objects.filter(employee=self.employee)}
        self.assertEqual(par_date[date(2026, 6, 7)].status, 'rest')      # dimanche
        self.assertEqual(par_date[date(2026, 6, 9)].status, 'holiday')   # férié
        self.assertEqual(par_date[date(2026, 6, 8)].status, 'leave')

    def test_cancellation_restores_the_balance(self):
        accrue(self.employee, self.cp, 2026, as_of=date(2026, 12, 31))
        req = submit(self._demande(self.cp, date(2026, 6, 8), date(2026, 6, 10)))
        approve(req)
        cancel(req)

        solde = get_balance(self.employee, self.cp, 2026)
        self.assertEqual(solde.taken_days, Decimal('0'))
        self.assertEqual(req.status, 'cancelled')

    def test_approval_never_overwrites_a_validated_day(self):
        jour = date(2026, 6, 8)
        AttendanceDay.objects.create(
            company=self.company, employee=self.employee, date=jour,
            status='present', worked_minutes=480, validated_at=timezone.now())

        accrue(self.employee, self.cp, 2026, as_of=date(2026, 12, 31))
        req = submit(self._demande(self.cp, jour, date(2026, 6, 10)))
        approve(req)

        conserve = AttendanceDay.objects.get(employee=self.employee, date=jour)
        self.assertEqual(conserve.status, 'present')


class SickLeaveTests(HrBaseTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        seed_leave_types(cls.company)
        cls.mal = LeaveType.objects.get(company=cls.company, code='MAL')

    def test_waiting_period_is_split_from_cnss_coverage(self):
        """Les 5 premiers jours restent hors prise en charge CNSS."""
        req = LeaveRequest(
            company=self.company, employee=self.employee, leave_type=self.mal,
            start_date=date(2026, 6, 8), end_date=date(2026, 6, 20),
            days_count=Decimal('11'))
        split = sick_leave_split(req)
        self.assertEqual(split['waiting_days'], Decimal('5'))
        self.assertEqual(split['covered_days'], Decimal('6'))

    def test_short_sick_leave_is_entirely_within_the_waiting_period(self):
        req = LeaveRequest(
            company=self.company, employee=self.employee, leave_type=self.mal,
            start_date=date(2026, 6, 8), end_date=date(2026, 6, 10),
            days_count=Decimal('3'))
        split = sick_leave_split(req)
        self.assertEqual(split['waiting_days'], Decimal('3'))
        self.assertEqual(split['covered_days'], Decimal('0'))

    def test_paid_leave_has_no_cnss_split(self):
        cp = LeaveType.objects.get(company=self.company, code='CP')
        req = LeaveRequest(
            company=self.company, employee=self.employee, leave_type=cp,
            start_date=date(2026, 6, 8), end_date=date(2026, 6, 10),
            days_count=Decimal('3'))
        self.assertEqual(sick_leave_split(req)['covered_days'], Decimal('0'))


class PayrollConfigTests(HrBaseTestCase):
    """Le paramétrage légal est une donnée versionnée, jamais du code."""

    def test_seed_creates_rates_and_brackets(self):
        compte = seed_payroll_defaults(self.company)
        self.assertEqual(compte['contributions'], 5)
        self.assertEqual(compte['brackets'], 8)
        self.assertTrue(SocialContribution.objects.filter(
            company=self.company, code='CNSS').exists())

    def test_seed_is_idempotent(self):
        seed_payroll_defaults(self.company)
        second = seed_payroll_defaults(self.company)
        self.assertEqual(second['contributions'], 0)
        self.assertEqual(second['brackets'], 0)

    def test_only_rates_in_force_apply(self):
        """Un bulletin de janvier doit ignorer une réforme votée en mars."""
        SocialContribution.objects.create(
            company=self.company, code='CNSS', name='CNSS',
            employee_rate=Decimal('9.1800'), employer_rate=Decimal('16.5700'),
            effective_from=date(2025, 1, 1), effective_to=date(2026, 2, 28))
        SocialContribution.objects.create(
            company=self.company, code='CNSS', name='CNSS réformée',
            employee_rate=Decimal('10.0000'), employer_rate=Decimal('17.0000'),
            effective_from=date(2026, 3, 1))

        janvier = active_contributions(self.company, date(2026, 1, 31))
        self.assertEqual(janvier[0].employee_rate, Decimal('9.1800'))
        mars = active_contributions(self.company, date(2026, 3, 31))
        self.assertEqual(mars[0].employee_rate, Decimal('10.0000'))

    def test_latest_bracket_version_wins(self):
        seed_payroll_defaults(self.company, effective_from=date(2025, 1, 1))
        IncomeTaxBracket.objects.create(
            company=self.company, from_amount=Decimal('0'), to_amount=None,
            rate=Decimal('20'), effective_from=date(2026, 1, 1))

        anciennes = tax_brackets(self.company, date(2025, 6, 30))
        self.assertEqual(len(anciennes), 8)
        nouvelles = tax_brackets(self.company, date(2026, 6, 30))
        self.assertEqual(len(nouvelles), 1)


class IncomeTaxTests(HrBaseTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        seed_payroll_defaults(cls.company)

    def test_progressive_scale_is_applied_by_slice(self):
        """15 000 DT annuels : 0 % sur 5 000, 15 % sur 5 000, 25 % sur 5 000."""
        jour = date(2026, 6, 30)
        attendu = (Decimal('5000') * Decimal('0.15')
                   + Decimal('5000') * Decimal('0.25')) / Decimal('12')
        self.assertEqual(
            compute_income_tax(self.company, Decimal('15000'), jour),
            attendu.quantize(Decimal('0.001')))

    def test_below_the_first_bracket_is_untaxed(self):
        self.assertEqual(
            compute_income_tax(self.company, Decimal('4000'), date(2026, 6, 30)),
            Decimal('0.000'))

    def test_open_top_bracket(self):
        impot = compute_income_tax(self.company, Decimal('100000'), date(2026, 6, 30))
        self.assertGreater(impot, Decimal('0'))

    def test_missing_scale_is_an_explicit_error(self):
        IncomeTaxBracket.objects.all().delete()
        with self.assertRaises(PayrollError) as ctx:
            compute_income_tax(self.company, Decimal('15000'), date(2026, 6, 30))
        self.assertIn('barème', str(ctx.exception).lower())

    def test_family_deductions_lower_the_taxable_base(self):
        settings = get_settings(self.company)
        celibataire = compute_taxable_base(
            self.employee, Decimal('1500'), Decimal('137.700'), settings)

        self.employee.is_head_of_family = True
        self.employee.dependent_children = 2
        charge = compute_taxable_base(
            self.employee, Decimal('1500'), Decimal('137.700'), settings)

        self.assertEqual(celibataire - charge, Decimal('500.000'))   # 300 + 2×100

    def test_children_deduction_is_capped(self):
        settings = get_settings(self.company)
        self.employee.dependent_children = 10
        base_dix = compute_taxable_base(
            self.employee, Decimal('1500'), Decimal('137.700'), settings)
        self.employee.dependent_children = 4
        base_quatre = compute_taxable_base(
            self.employee, Decimal('1500'), Decimal('137.700'), settings)
        self.assertEqual(base_dix, base_quatre)

    def test_professional_expenses_are_capped(self):
        """L'abattement de 10 % ne dépasse pas son plafond annuel."""
        settings = get_settings(self.company)
        base = compute_taxable_base(
            self.employee, Decimal('10000'), Decimal('918.000'), settings)
        net_social = (Decimal('10000') - Decimal('918.000')) * 12
        self.assertEqual(base, (net_social - settings.professional_expenses_cap))


class PayslipTests(HrBaseTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        seed_leave_types(cls.company)
        seed_payroll_defaults(cls.company)

    def setUp(self):
        self.period = PayrollPeriod.objects.create(
            company=self.company, year=2026, month=6)

    def _presence(self, jours):
        for n in jours:
            AttendanceDay.objects.create(
                company=self.company, employee=self.employee,
                date=date(2026, 6, n), status='present',
                worked_minutes=480, is_paid=True)

    def test_full_month_gives_the_full_base_salary(self):
        self._presence(range(1, 27))
        bulletin = compute_payslip(self.employee, self.period)

        self.assertEqual(bulletin.base_salary, Decimal('1200.000'))
        self.assertEqual(bulletin.absence_deduction, Decimal('0.000'))
        self.assertEqual(bulletin.gross_salary, Decimal('1200.000'))

    def test_cnss_is_deducted_at_the_rate_in_force(self):
        self._presence(range(1, 27))
        bulletin = compute_payslip(self.employee, self.period)

        # CNSS 9,18 % + CSS 1 % = 10,18 % du brut.
        attendu = (Decimal('1200.000') * Decimal('9.18') / 100).quantize(Decimal('0.001'))
        attendu += (Decimal('1200.000') * Decimal('1.00') / 100).quantize(Decimal('0.001'))
        self.assertEqual(bulletin.employee_contributions, attendu)

    def test_employer_cost_exceeds_the_gross(self):
        self._presence(range(1, 27))
        bulletin = compute_payslip(self.employee, self.period)
        self.assertGreater(bulletin.total_cost, bulletin.gross_salary)
        self.assertEqual(
            bulletin.total_cost,
            bulletin.gross_salary + bulletin.employer_contributions)

    def test_net_is_gross_minus_contributions_tax_and_deductions(self):
        self._presence(range(1, 27))
        bulletin = compute_payslip(self.employee, self.period,
                                   extras={'advances': Decimal('100.000')})
        attendu = (bulletin.gross_salary - bulletin.employee_contributions
                   - bulletin.income_tax - Decimal('100.000'))
        self.assertEqual(bulletin.net_salary, attendu)

    def test_unpaid_absence_is_prorated(self):
        self._presence(range(1, 25))
        AttendanceDay.objects.create(
            company=self.company, employee=self.employee, date=date(2026, 6, 25),
            status='absent', is_paid=False)
        bulletin = compute_payslip(self.employee, self.period)

        self.assertEqual(bulletin.absence_days, Decimal('1.0'))
        self.assertGreater(bulletin.absence_deduction, Decimal('0'))
        self.assertLess(bulletin.gross_salary, Decimal('1200.000'))

    def test_paid_leave_does_not_reduce_the_salary(self):
        """Un congé payé est une journée rémunérée : le brut ne bouge pas."""
        self._presence(range(1, 25))
        AttendanceDay.objects.create(
            company=self.company, employee=self.employee, date=date(2026, 6, 25),
            status='leave', is_paid=True)
        bulletin = compute_payslip(self.employee, self.period)

        self.assertEqual(bulletin.absence_days, Decimal('0.0'))
        self.assertEqual(bulletin.gross_salary, Decimal('1200.000'))

    def test_rest_days_and_holidays_are_not_counted_as_absence(self):
        self._presence(range(1, 25))
        AttendanceDay.objects.create(
            company=self.company, employee=self.employee, date=date(2026, 6, 28),
            status='rest', is_paid=True)
        AttendanceDay.objects.create(
            company=self.company, employee=self.employee, date=date(2026, 6, 29),
            status='holiday', is_paid=True)
        bulletin = compute_payslip(self.employee, self.period)
        self.assertEqual(bulletin.absence_days, Decimal('0.0'))

    def test_overtime_is_paid_with_its_premium(self):
        self._presence(range(1, 27))
        jour = AttendanceDay.objects.get(employee=self.employee, date=date(2026, 6, 1))
        jour.overtime_minutes = 120
        jour.save()

        bulletin = compute_payslip(self.employee, self.period)
        self.assertEqual(bulletin.overtime_hours, Decimal('2.00'))
        # Taux horaire 1200/208, majoré de 75 % en régime 48 h.
        taux = Decimal('1200.000') / Decimal('208.00')
        attendu = (taux * 2 * Decimal('1.75')).quantize(Decimal('0.001'))
        self.assertEqual(bulletin.overtime_amount, attendu)

    def test_seniority_bonus_when_enabled(self):
        settings = get_settings(self.company)
        settings.seniority_bonus_enabled = True
        settings.seniority_rate_per_year = Decimal('2.00')
        settings.save()

        self._presence(range(1, 27))
        bulletin = compute_payslip(self.employee, self.period)
        # Embauché le 15/01/2024 → 2 années révolues au 30/06/2026 → 4 %.
        self.assertEqual(bulletin.seniority_bonus,
                         (Decimal('1200.000') * Decimal('0.04')).quantize(Decimal('0.001')))

    def test_payslip_lines_detail_the_calculation(self):
        self._presence(range(1, 27))
        bulletin = compute_payslip(self.employee, self.period)
        codes = set(bulletin.lines.values_list('code', flat=True))

        self.assertIn('BASE', codes)
        self.assertIn('CNSS', codes)
        self.assertIn('IRPP', codes)
        # Les charges purement patronales ne polluent pas le décompte du salarié.
        salariales = bulletin.lines.filter(kind='deduction').values_list('code', flat=True)
        self.assertNotIn('TFP', salariales)
        self.assertNotIn('FOPROLOS', salariales)

    def test_recalculation_replaces_lines_without_duplicating(self):
        self._presence(range(1, 27))
        compute_payslip(self.employee, self.period)
        premier = self.employee.payslips.get(period=self.period).lines.count()
        compute_payslip(self.employee, self.period)
        self.assertEqual(
            self.employee.payslips.get(period=self.period).lines.count(), premier)

    def test_locked_payslip_is_never_recomputed(self):
        self._presence(range(1, 27))
        bulletin = compute_payslip(self.employee, self.period)
        bulletin.is_locked = True
        bulletin.save()

        with self.assertRaises(PayrollError):
            compute_payslip(self.employee, self.period)

    def test_closed_period_refuses_new_payslips(self):
        self._presence(range(1, 27))
        compute_payslip(self.employee, self.period)
        close_period(self.period)

        with self.assertRaises(PayrollError) as ctx:
            compute_payslip(self.employee, self.period)
        self.assertIn('clôturée', str(ctx.exception))

    def test_closing_locks_every_payslip(self):
        self._presence(range(1, 27))
        compute_payslip(self.employee, self.period)
        close_period(self.period)
        self.assertTrue(self.employee.payslips.get(period=self.period).is_locked)

    def test_closing_without_payslips_is_refused(self):
        with self.assertRaises(PayrollError):
            close_period(self.period)

    def test_employee_outside_contract_is_refused(self):
        futur = Employee.objects.create(
            company=self.company, matricule='E099', first_name='Futur',
            last_name='Embauché', hire_date=date(2027, 1, 1))
        with self.assertRaises(PayrollError) as ctx:
            compute_payslip(futur, self.period)
        self.assertIn('contrat', str(ctx.exception))

    def test_period_run_reports_errors_without_stopping(self):
        """Une fiche incomplète ne doit pas faire perdre la paie des autres."""
        Employee.objects.create(
            company=self.company, matricule='E098', first_name='Hors',
            last_name='Période', hire_date=date(2027, 1, 1))
        self._presence(range(1, 27))

        resultat = compute_period(self.period)
        self.assertEqual(len(resultat['payslips']), 1)
        self.assertEqual(len(resultat['errors']), 1)
        self.assertEqual(self.period.status, 'calculated')


class DeclarationTests(HrBaseTestCase):
    """États CNSS et employeur : ce qui est déclaré est ce qui a été payé."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        seed_payroll_defaults(cls.company)
        cls.collegue = Employee.objects.create(
            company=cls.company, matricule='E050', first_name='Sana',
            last_name='Trabelsi', hire_date=date(2024, 1, 1),
            base_salary=Decimal('900.000'), cnss_number='12345678')

    def _paie(self, mois, employes):
        period = PayrollPeriod.objects.create(
            company=self.company, year=2026, month=mois)
        for employe in employes:
            for n in range(1, 25):
                AttendanceDay.objects.create(
                    company=self.company, employee=employe, date=date(2026, mois, n),
                    status='present', worked_minutes=480, is_paid=True)
            compute_payslip(employe, period)
        return period

    def test_quarterly_cnss_sums_the_three_months(self):
        for mois in (4, 5, 6):
            self._paie(mois, [self.employee])

        etat = cnss_declaration(self.company, 2026, 2)
        self.assertEqual(etat['months'], [4, 5, 6])
        self.assertEqual(etat['payslips'], 3)
        self.assertEqual(etat['headcount'], 1)      # un salarié, trois bulletins
        self.assertGreater(etat['total_due'], Decimal('0'))
        self.assertEqual(etat['total_due'],
                         etat['employee_share'] + etat['employer_share'])

    def test_headcount_counts_each_employee_once(self):
        self._paie(4, [self.employee, self.collegue])
        self._paie(5, [self.employee, self.collegue])

        etat = cnss_declaration(self.company, 2026, 2)
        self.assertEqual(etat['payslips'], 4)
        self.assertEqual(etat['headcount'], 2)

    def test_missing_cnss_number_is_reported(self):
        """Mieux vaut le savoir ici que sur le portail de la caisse."""
        self._paie(4, [self.employee, self.collegue])
        etat = cnss_declaration(self.company, 2026, 2)
        self.assertIn(self.employee.full_name, etat['missing_cnss_number'])
        self.assertNotIn(self.collegue.full_name, etat['missing_cnss_number'])

    def test_quarter_without_payroll_returns_no_amount(self):
        """Aucune paie calculée : « non calculé », jamais un zéro trompeur."""
        self.assertIsNone(cnss_amount_for_period(self.company, '2026-T3'))

    def test_employer_declaration_aggregates_the_year(self):
        self._paie(4, [self.employee])
        self._paie(5, [self.employee])

        etat = employer_declaration(self.company, 2026)
        self.assertEqual(etat['headcount'], 1)
        self.assertEqual(etat['rows'][0]['months'], 2)
        self.assertGreater(etat['gross_total'], Decimal('0'))


class FiscalCalendarIntegrationTests(HrBaseTestCase):
    """La paie remplit le montant CNSS du widget Échéances légales."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        seed_payroll_defaults(cls.company)
        # Le calendrier ne réclame aucune échéance antérieure à l'ouverture du
        # dossier : sans reculer created_at, la CNSS du 2ᵉ trimestre serait hors
        # fenêtre. update() écrit en base (created_at est auto_now_add), il faut
        # ensuite rafraîchir l'instance que les tests passent au calendrier.
        from datetime import datetime, timezone as dt_timezone

        Company.objects.filter(pk=cls.company.pk).update(
            created_at=datetime(2024, 1, 1, tzinfo=dt_timezone.utc))
        cls.company.refresh_from_db()

    def test_cnss_deadline_gets_its_amount_from_payroll(self):
        from apps.fiscal.deadlines import upcoming_obligations

        period = PayrollPeriod.objects.create(company=self.company, year=2026, month=6)
        for n in range(1, 25):
            AttendanceDay.objects.create(
                company=self.company, employee=self.employee, date=date(2026, 6, n),
                status='present', worked_minutes=480, is_paid=True)
        compute_payslip(self.employee, period)

        data = upcoming_obligations(self.company, as_of=date(2026, 7, 10))
        cnss = next(o for o in data['obligations']
                    if o['code'] == 'cnss' and o['period_key'] == '2026-T2')

        self.assertIsNotNone(cnss['amount'], "le montant CNSS doit venir de la paie")
        self.assertEqual(cnss['amount_source'], 'computed')
        self.assertGreater(cnss['amount'], 0)

    def test_without_payroll_the_cnss_amount_stays_unknown(self):
        from apps.fiscal.deadlines import upcoming_obligations

        data = upcoming_obligations(self.company, as_of=date(2026, 7, 10))
        cnss = next(o for o in data['obligations']
                    if o['code'] == 'cnss' and o['period_key'] == '2026-T2')
        self.assertIsNone(cnss['amount'])


class PayrollWithoutAttendanceTests(HrBaseTestCase):
    """Un client peut vouloir la paie sans imposer de pointage à ses équipes.

    C'est même le cas par défaut : sans ce comportement, une société qui ne
    pointe pas verrait tous ses salariés comptés absents et payés zéro — le
    pire échec possible pour un module de paie.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        seed_leave_types(cls.company)
        seed_payroll_defaults(cls.company)

    def setUp(self):
        self.period = PayrollPeriod.objects.create(
            company=self.company, year=2026, month=6)

    def test_full_salary_without_a_single_punch(self):
        bulletin = compute_payslip(self.employee, self.period)

        self.assertEqual(bulletin.gross_salary, Decimal('1200.000'))
        self.assertEqual(bulletin.absence_days, Decimal('0.0'))
        self.assertEqual(bulletin.absence_deduction, Decimal('0.000'))
        self.assertGreater(bulletin.paid_days, Decimal('0'))

    def test_theoretical_days_exclude_rest_and_holidays(self):
        PublicHoliday.objects.create(
            company=self.company, date=date(2026, 6, 8), name='Fête test')
        jours = theoretical_working_days(self.employee, self.period)
        # Juin 2026 : 30 jours, 4 dimanches, 1 férié → 25 jours ouvrables.
        self.assertEqual(jours, Decimal('25'))

    def test_only_recorded_absences_are_deducted(self):
        """Une journée sans pointage n'est pas une absence ; une absence saisie l'est."""
        AttendanceDay.objects.create(
            company=self.company, employee=self.employee, date=date(2026, 6, 10),
            status='absent', is_paid=False)
        bulletin = compute_payslip(self.employee, self.period)

        self.assertEqual(bulletin.absence_days, Decimal('1.0'))
        self.assertGreater(bulletin.absence_deduction, Decimal('0'))
        self.assertLess(bulletin.gross_salary, Decimal('1200.000'))

    def test_unpaid_leave_still_reduces_the_salary(self):
        ss = LeaveType.objects.get(company=self.company, code='SS')
        demande = submit(LeaveRequest(
            company=self.company, employee=self.employee, leave_type=ss,
            start_date=date(2026, 6, 8), end_date=date(2026, 6, 9)))
        approve(demande)

        bulletin = compute_payslip(self.employee, self.period)
        self.assertEqual(bulletin.absence_days, Decimal('2.0'))
        self.assertLess(bulletin.gross_salary, Decimal('1200.000'))

    def test_paid_leave_does_not_reduce_the_salary(self):
        cp = LeaveType.objects.get(company=self.company, code='CP')
        demande = submit(LeaveRequest(
            company=self.company, employee=self.employee, leave_type=cp,
            start_date=date(2026, 6, 8), end_date=date(2026, 6, 9)))
        approve(demande)

        bulletin = compute_payslip(self.employee, self.period)
        self.assertEqual(bulletin.absence_days, Decimal('0.0'))
        self.assertEqual(bulletin.gross_salary, Decimal('1200.000'))

    def test_enabling_attendance_restores_the_strict_mode(self):
        """Société qui pointe réellement : l'absence de pointage vaut absence."""
        settings = get_settings(self.company)
        settings.attendance_drives_pay = True
        settings.save()

        bulletin = compute_payslip(self.employee, self.period)
        self.assertEqual(bulletin.paid_days, Decimal('0.0'))
        self.assertEqual(bulletin.gross_salary, Decimal('1200.000'))  # rien à proratiser

        # Avec des journées pointées, la paie suit le pointage.
        for n in range(1, 25):
            AttendanceDay.objects.create(
                company=self.company, employee=self.employee, date=date(2026, 6, n),
                status='present', worked_minutes=480, is_paid=True)
        bulletin = compute_payslip(self.employee, self.period)
        self.assertEqual(bulletin.paid_days, Decimal('24.0'))

    def test_mid_month_hire_is_prorated_even_without_punches(self):
        recrue = Employee.objects.create(
            company=self.company, matricule='E077', first_name='Arrivée',
            last_name='En cours', hire_date=date(2026, 6, 15),
            base_salary=Decimal('1200.000'))
        jours = theoretical_working_days(recrue, self.period)
        self.assertLess(jours, Decimal('26'))
        self.assertGreater(jours, Decimal('0'))
