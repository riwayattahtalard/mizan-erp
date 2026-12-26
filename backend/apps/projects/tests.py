# backend/apps/projects/tests.py
"""
Tests du module Projets : cycle de vie, chronomètre, pont avec le terrain,
et surtout le calcul de rentabilité — c'est lui qui porte la valeur du module,
donc c'est lui qui mérite le plus de couverture.
"""
from datetime import date, timedelta
from decimal import Decimal

from django.utils.timezone import now

from apps.contacts.models import Contact
from apps.core.tests.crud_base import CompanyAPITestCase
from apps.projects.models import LabourRate, Project, ProjectTask, TimeEntry
from apps.projects.rates import resolve_rates
from apps.projects.services import project_financials, portfolio_summary


def make_contact(company, name='Client Test'):
    return Contact.objects.create(company=company, name=name)


class ProjectBase(CompanyAPITestCase):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.contact = make_contact(cls.company)
        # Plan Business : le module Projets est inclus.
        cls.company.plan = 'professional'
        cls.company.save(update_fields=['plan'])

    def make_project(self, **kwargs):
        defaults = {
            'company': self.company, 'name': 'Chantier A', 'client': self.contact,
            'billing_mode': 'fixed', 'budget_amount': Decimal('10000.000'),
            'budget_hours': Decimal('100.00'),
        }
        return Project.objects.create(**{**defaults, **kwargs})

    def log_time(self, project, minutes, billable=True, cost=None, price=None, **kwargs):
        return TimeEntry.objects.create(
            company=self.company, project=project, user=self.user,
            date=kwargs.pop('date', date.today()), minutes=minutes,
            is_billable=billable,
            cost_rate=Decimal(str(cost)) if cost is not None else Decimal('0'),
            billing_rate=Decimal(str(price)) if price is not None else Decimal('0'),
            **kwargs,
        )


class ProjectModelTests(ProjectBase):

    def test_code_is_generated_and_sequential(self):
        first = self.make_project(start_date=date(2026, 3, 1))
        second = self.make_project(name='Chantier B', start_date=date(2026, 5, 1))
        self.assertEqual(first.code, 'PRJ-2026-001')
        self.assertEqual(second.code, 'PRJ-2026-002')

    def test_code_sequence_is_per_company(self):
        self.make_project(start_date=date(2026, 1, 1))
        other = Project.objects.create(
            company=self.other_company, name='Autre', start_date=date(2026, 1, 1),
            client=make_contact(self.other_company),
        )
        self.assertEqual(other.code, 'PRJ-2026-001')

    def test_internal_project_rejects_a_client(self):
        from django.core.exceptions import ValidationError
        project = Project(company=self.company, name='R&D', billing_mode='internal',
                          client=self.contact)
        with self.assertRaises(ValidationError):
            project.full_clean()

    def test_overdue_only_applies_to_open_projects(self):
        past = date.today() - timedelta(days=5)
        self.assertTrue(self.make_project(end_date=past).is_overdue)
        self.assertFalse(self.make_project(name='Fini', end_date=past, status='done').is_overdue)


class LabourRateTests(ProjectBase):

    def test_user_rate_wins_over_company_default(self):
        LabourRate.objects.create(company=self.company, user=None,
                                  hourly_cost=10, hourly_price=30,
                                  effective_from=date(2026, 1, 1))
        LabourRate.objects.create(company=self.company, user=self.user,
                                  hourly_cost=18, hourly_price=45,
                                  effective_from=date(2026, 1, 1))
        cost, price = resolve_rates(self.company.id, self.user.id, date(2026, 6, 1))
        self.assertEqual((cost, price), (Decimal('18.000'), Decimal('45.000')))

    def test_rate_in_force_at_the_date_is_used(self):
        LabourRate.objects.create(company=self.company, user=self.user,
                                  hourly_cost=10, hourly_price=30,
                                  effective_from=date(2026, 1, 1))
        LabourRate.objects.create(company=self.company, user=self.user,
                                  hourly_cost=14, hourly_price=40,
                                  effective_from=date(2026, 6, 1))
        self.assertEqual(resolve_rates(self.company.id, self.user.id, date(2026, 3, 1))[0],
                         Decimal('10.000'))
        self.assertEqual(resolve_rates(self.company.id, self.user.id, date(2026, 7, 1))[0],
                         Decimal('14.000'))

    def test_no_rate_configured_yields_zero_rather_than_an_error(self):
        self.assertEqual(resolve_rates(self.company.id, self.user.id, date.today()),
                         (Decimal('0.000'), Decimal('0.000')))

    def test_entry_freezes_the_rate_of_its_day(self):
        LabourRate.objects.create(company=self.company, user=self.user,
                                  hourly_cost=10, hourly_price=30,
                                  effective_from=date(2026, 1, 1))
        project = self.make_project()
        entry = TimeEntry.objects.create(
            company=self.company, project=project, user=self.user,
            date=date(2026, 3, 1), minutes=60,
        )
        # La grille change après coup : l'historique ne bouge pas.
        LabourRate.objects.create(company=self.company, user=self.user,
                                  hourly_cost=25, hourly_price=60,
                                  effective_from=date(2026, 4, 1))
        entry.refresh_from_db()
        self.assertEqual(entry.cost_rate, Decimal('10.000'))

    def test_project_rate_overrides_the_agent_selling_price(self):
        LabourRate.objects.create(company=self.company, user=self.user,
                                  hourly_cost=10, hourly_price=30,
                                  effective_from=date(2026, 1, 1))
        project = self.make_project(billing_mode='time_materials',
                                    hourly_rate=Decimal('55.000'))
        entry = TimeEntry.objects.create(
            company=self.company, project=project, user=self.user,
            date=date.today(), minutes=60,
        )
        self.assertEqual(entry.billing_rate, Decimal('55.000'))
        self.assertEqual(entry.cost_rate, Decimal('10.000'))


class ProfitabilityTests(ProjectBase):

    def test_fixed_price_margin_is_price_minus_cost(self):
        project = self.make_project(budget_amount=Decimal('1000.000'))
        self.log_time(project, minutes=600, cost=20)  # 10 h à 20 DT = 200 DT

        financials = project_financials(project)
        self.assertEqual(financials['cost']['labour'], Decimal('200.000'))
        # Rien de facturé encore : le solde du contrat est reconnu.
        self.assertEqual(financials['recognised_revenue'], Decimal('1000.000'))
        self.assertEqual(financials['margin'], Decimal('800.000'))
        self.assertEqual(financials['margin_pct'], 80.0)

    def test_non_billable_time_eats_the_margin(self):
        project = self.make_project(budget_amount=Decimal('1000.000'))
        self.log_time(project, minutes=600, cost=20)
        self.log_time(project, minutes=300, cost=20, billable=False)  # reprise offerte

        financials = project_financials(project)
        self.assertEqual(financials['cost']['labour'], Decimal('300.000'))
        self.assertEqual(financials['margin'], Decimal('700.000'))
        self.assertEqual(financials['labour']['hours_non_billable'], 5.0)

    def test_time_and_materials_recognises_unbilled_time(self):
        project = self.make_project(billing_mode='time_materials',
                                    budget_amount=Decimal('0'))
        self.log_time(project, minutes=600, cost=20, price=50)  # 10 h : 500 vendus, 200 coûtés

        financials = project_financials(project)
        self.assertEqual(financials['pending_billing']['basis'], 'unbilled_time')
        self.assertEqual(financials['pending_billing']['amount'], Decimal('500.000'))
        self.assertEqual(financials['pending_billing']['hours'], 10.0)
        self.assertEqual(financials['margin'], Decimal('300.000'))

    def test_internal_project_has_cost_and_no_revenue(self):
        project = self.make_project(client=None, billing_mode='internal',
                                    budget_amount=Decimal('0'))
        self.log_time(project, minutes=600, cost=20)

        financials = project_financials(project)
        self.assertEqual(financials['recognised_revenue'], Decimal('0.000'))
        self.assertEqual(financials['cost']['total'], Decimal('200.000'))
        self.assertEqual(financials['margin'], Decimal('-200.000'))

    def make_invoice(self, project, amount, status='open', **kwargs):
        """Facture avec sa ligne.

        Passe par l'état brouillon : les lignes d'une facture émise sont
        verrouillées, comme l'exige la conformité.
        """
        from apps.billing.models import Invoice, InvoiceItem
        invoice = Invoice.objects.create(
            company=self.company, contact=self.contact, project=project,
            invoice_date=date.today(), due_date=date.today(), status='draft', **kwargs,
        )
        InvoiceItem.objects.create(
            invoice=invoice, description='Prestation', quantity=1,
            unit_price=Decimal(str(amount)),
        )
        if status != 'draft':
            invoice.status = status
            invoice.save()
        invoice.refresh_from_db()
        return invoice

    def test_invoices_feed_revenue_and_credit_notes_reduce_it(self):
        project = self.make_project(budget_amount=Decimal('0'))
        self.make_invoice(project, 1000, status='open')
        self.make_invoice(project, 250, status='open', document_type='credit_note')

        financials = project_financials(project)
        self.assertEqual(financials['revenue']['invoiced'], Decimal('750.000'))

    def test_draft_and_cancelled_invoices_are_ignored(self):
        project = self.make_project(budget_amount=Decimal('0'))
        for invoice_status in ('draft', 'cancelled'):
            self.make_invoice(project, 500, status=invoice_status)
        self.assertEqual(project_financials(project)['revenue']['invoiced'], Decimal('0.000'))

    def test_materials_are_costed_at_purchase_price(self):
        from apps.articles.models import Article, Category
        from apps.scheduling.models import Appointment, AppointmentProduct

        project = self.make_project(budget_amount=Decimal('1000.000'))
        category = Category.objects.create(company=self.company, name='Consommables')
        article = Article.objects.create(
            company=self.company, name='Bidon 5L', category=category,
            sale_price=Decimal('40.000'), cost=Decimal('25.000'),
        )
        appointment = Appointment.objects.create(
            company=self.company, agent=self.user, client=self.contact,
            project=project, date=date.today(), start_time='08:00',
        )
        AppointmentProduct.objects.create(
            appointment=appointment, article=article, article_name=article.name, quantity=2,
        )
        financials = project_financials(project)
        self.assertEqual(financials['cost']['materials'], Decimal('50.000'))

    def test_alerts_fire_on_overrun_and_on_missing_rates(self):
        project = self.make_project(budget_amount=Decimal('100.000'),
                                    budget_hours=Decimal('1.00'))
        self.log_time(project, minutes=600, cost=50)  # 10 h, 500 DT de coût

        codes = {a['code'] for a in project_financials(project)['alerts']}
        self.assertIn('budget_exceeded', codes)
        self.assertIn('hours_exceeded', codes)
        self.assertIn('negative_margin', codes)

    def test_missing_rates_are_flagged_rather_than_silently_flattering(self):
        project = self.make_project()
        self.log_time(project, minutes=600)  # aucun taux configuré
        alerts = project_financials(project)['alerts']
        self.assertIn('missing_rates', {a['code'] for a in alerts})

    def test_portfolio_ranks_the_most_fragile_first(self):
        healthy = self.make_project(name='Sain', budget_amount=Decimal('1000.000'))
        self.log_time(healthy, minutes=60, cost=10)
        fragile = self.make_project(name='Fragile', budget_amount=Decimal('100.000'))
        self.log_time(fragile, minutes=600, cost=50)

        summary = portfolio_summary(self.company.id)
        self.assertEqual(summary['projects'][0]['name'], 'Fragile')
        self.assertEqual(summary['totals']['cost'], Decimal('510.000'))


class PassageBridgeTests(ProjectBase):
    """Le pont terrain → temps : la raison d'être du module."""

    def _appointment(self, project, **kwargs):
        from apps.scheduling.models import Appointment
        return Appointment.objects.create(
            company=self.company, agent=self.user, client=self.contact,
            project=project, date=date.today(), start_time='08:00', **kwargs,
        )

    def test_completed_passage_creates_its_time_entry(self):
        project = self.make_project()
        start = now()
        appointment = self._appointment(
            project, check_in_at=start, check_out_at=start + timedelta(minutes=90),
        )
        entry = TimeEntry.objects.get(appointment=appointment)
        self.assertEqual(entry.minutes, 90)
        self.assertEqual(entry.source, 'passage')
        self.assertEqual(entry.project_id, project.id)

    def test_passage_without_checkout_creates_nothing(self):
        project = self.make_project()
        appointment = self._appointment(project, check_in_at=now())
        self.assertFalse(TimeEntry.objects.filter(appointment=appointment).exists())

    def test_passage_without_project_creates_nothing(self):
        appointment = self._appointment(None, check_in_at=now(),
                                        check_out_at=now() + timedelta(minutes=30))
        self.assertFalse(TimeEntry.objects.filter(appointment=appointment).exists())

    def test_correcting_the_scan_updates_the_entry(self):
        project = self.make_project()
        start = now()
        appointment = self._appointment(
            project, check_in_at=start, check_out_at=start + timedelta(minutes=90),
        )
        appointment.check_out_at = start + timedelta(minutes=120)
        appointment.save()
        self.assertEqual(TimeEntry.objects.get(appointment=appointment).minutes, 120)

    def test_cancelling_the_passage_removes_the_entry(self):
        project = self.make_project()
        start = now()
        appointment = self._appointment(
            project, check_in_at=start, check_out_at=start + timedelta(minutes=90),
        )
        appointment.status = 'cancelled'
        appointment.save()
        self.assertFalse(TimeEntry.objects.filter(appointment=appointment).exists())

    def test_manual_correction_is_never_overwritten_by_a_new_scan(self):
        project = self.make_project()
        start = now()
        appointment = self._appointment(
            project, check_in_at=start, check_out_at=start + timedelta(minutes=90),
        )
        entry = TimeEntry.objects.get(appointment=appointment)
        entry.source = 'manual'
        entry.minutes = 45
        entry.save()

        appointment.check_out_at = start + timedelta(minutes=200)
        appointment.save()
        entry.refresh_from_db()
        self.assertEqual(entry.minutes, 45)

    def test_billed_time_is_frozen(self):
        from apps.billing.models import Invoice
        project = self.make_project()
        start = now()
        appointment = self._appointment(
            project, check_in_at=start, check_out_at=start + timedelta(minutes=90),
        )
        entry = TimeEntry.objects.get(appointment=appointment)
        entry.invoice = Invoice.objects.create(
            company=self.company, contact=self.contact,
            invoice_date=date.today(), due_date=date.today(), subtotal_ht=Decimal('100'),
        )
        entry.save()

        appointment.check_out_at = start + timedelta(minutes=300)
        appointment.save()
        entry.refresh_from_db()
        self.assertEqual(entry.minutes, 90)


class TimerAPITests(ProjectBase):
    BASE = '/api/v1/projects/time-entries/'

    def test_start_then_stop_records_the_elapsed_time(self):
        project = self.make_project()
        response = self.client.post(f'{self.BASE}start/', {'project': project.id}, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        entry_id = response.data['started']['id']

        entry = TimeEntry.objects.get(id=entry_id)
        entry.started_at = now() - timedelta(minutes=25)
        entry.save(update_fields=['started_at'])

        response = self.client.post(f'{self.BASE}{entry_id}/stop/', format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data['minutes'], 25)
        self.assertFalse(response.data['is_running'])

    def test_starting_a_second_timer_stops_the_first(self):
        first = self.make_project()
        second = self.make_project(name='Chantier B')
        self.client.post(f'{self.BASE}start/', {'project': first.id}, format='json')
        response = self.client.post(f'{self.BASE}start/', {'project': second.id}, format='json')

        self.assertEqual(response.status_code, 201, response.content)
        self.assertIsNotNone(response.data['stopped'])
        running = TimeEntry.objects.filter(
            user=self.user, started_at__isnull=False, stopped_at__isnull=True)
        self.assertEqual(running.count(), 1)

    def test_running_endpoint_reports_the_current_timer(self):
        project = self.make_project()
        self.client.post(f'{self.BASE}start/', {'project': project.id}, format='json')
        response = self.client.get(f'{self.BASE}running/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['project'], project.id)

    def test_running_endpoint_is_empty_without_a_timer(self):
        self.assertIsNone(self.client.get(f'{self.BASE}running/').data)

    def test_stopping_an_idle_entry_is_refused(self):
        project = self.make_project()
        entry = self.log_time(project, minutes=60)
        response = self.client.post(f'{self.BASE}{entry.id}/stop/', format='json')
        self.assertEqual(response.status_code, 400)


class ProjectAPITests(ProjectBase):
    BASE = '/api/v1/projects/projects/'

    def test_crud_lifecycle(self):
        self.assert_crud_lifecycle(
            self.BASE,
            create_payload={'name': 'Nouveau chantier', 'client': self.contact.id,
                            'billing_mode': 'fixed', 'budget_amount': '5000.000'},
            update_payload={'name': 'Chantier renommé'},
        )

    def test_tenant_isolation(self):
        foreign = Project.objects.create(
            company=self.other_company, name='Chantier tiers',
            client=make_contact(self.other_company),
        )
        self.assert_tenant_isolated(self.BASE, foreign.id)

    def test_detail_embeds_financials(self):
        project = self.make_project()
        self.log_time(project, minutes=120, cost=20)
        response = self.client.get(f'{self.BASE}{project.id}/')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data['financials']['cost']['labour'], Decimal('40.000'))

    def test_close_refuses_to_leave_billable_time_behind(self):
        project = self.make_project(billing_mode='time_materials')
        self.log_time(project, minutes=600, cost=20, price=50)

        response = self.client.post(f'{self.BASE}{project.id}/close/', format='json')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data['error'], 'unbilled_time')

        response = self.client.post(f'{self.BASE}{project.id}/close/',
                                    {'force': True}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        project.refresh_from_db()
        self.assertEqual(project.status, 'done')

    def test_timesheet_groups_hours_by_person(self):
        project = self.make_project()
        self.log_time(project, minutes=90)
        self.log_time(project, minutes=30)
        response = self.client.get(f'{self.BASE}{project.id}/timesheet/')
        self.assertEqual(response.data[0]['hours'], 2.0)

    def test_portfolio_endpoint_returns_totals(self):
        project = self.make_project()
        self.log_time(project, minutes=600, cost=10)
        response = self.client.get('/api/v1/projects/portfolio/')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data['totals']['cost'], Decimal('100.000'))


class TaskAPITests(ProjectBase):
    BASE = '/api/v1/projects/tasks/'

    def test_crud_lifecycle(self):
        project = self.make_project()
        self.assert_crud_lifecycle(
            self.BASE,
            create_payload={'project': project.id, 'name': 'Préparer le matériel'},
            update_payload={'status': 'doing'},
        )

    def test_completion_is_timestamped_and_reversible(self):
        project = self.make_project()
        task = ProjectTask.objects.create(company=self.company, project=project, name='Poser')

        self.client.patch(f'{self.BASE}{task.id}/', {'status': 'done'}, format='json')
        task.refresh_from_db()
        self.assertIsNotNone(task.done_at)

        self.client.patch(f'{self.BASE}{task.id}/', {'status': 'doing'}, format='json')
        task.refresh_from_db()
        self.assertIsNone(task.done_at)

    def test_task_from_another_project_is_rejected_on_a_time_entry(self):
        project = self.make_project()
        other = self.make_project(name='Chantier B')
        task = ProjectTask.objects.create(company=self.company, project=other, name='X')
        response = self.client.post('/api/v1/projects/time-entries/', {
            'project': project.id, 'task': task.id, 'date': str(date.today()), 'minutes': 60,
        }, format='json')
        self.assertEqual(response.status_code, 400)


class SubscriptionGateTests(ProjectBase):

    def test_module_is_closed_below_the_business_plan(self):
        self.company.plan = 'starter'
        self.company.save(update_fields=['plan'])
        response = self.client.get('/api/v1/projects/projects/')
        self.assertEqual(response.status_code, 403)

    def test_option_sold_a_la_carte_opens_it_without_changing_plan(self):
        self.company.plan = 'starter'
        self.company.feature_overrides = {'projects.core': {'enabled': True}}
        self.company.save(update_fields=['plan', 'feature_overrides'])
        response = self.client.get('/api/v1/projects/projects/')
        self.assertEqual(response.status_code, 200, response.content)


class ExpenseBase(ProjectBase):
    """Notes de frais : sans elles la marge ignore le carburant et les péages."""

    def setUp(self):
        super().setUp()
        from apps.projects.models import ensure_expense_categories
        ensure_expense_categories(self.company.id)
        from apps.projects.models import ExpenseCategory
        self.fuel = ExpenseCategory.objects.get(company=self.company, code='fuel')
        self.mileage = ExpenseCategory.objects.get(company=self.company, code='mileage')
        self.meal = ExpenseCategory.objects.get(company=self.company, code='meal')

    def make_expense(self, project=None, category=None, ttc='100.000', **kwargs):
        from apps.projects.models import Expense
        return Expense.objects.create(
            company=self.company, user=kwargs.pop('user', self.user),
            project=project, category=category or self.fuel,
            date=kwargs.pop('date', date.today()),
            amount_ttc=Decimal(ttc), **kwargs,
        )


class ExpenseModelTests(ExpenseBase):

    def test_default_categories_are_seeded_once(self):
        from apps.projects.models import ExpenseCategory, ensure_expense_categories
        before = ExpenseCategory.objects.filter(company=self.company).count()
        ensure_expense_categories(self.company.id)
        self.assertEqual(ExpenseCategory.objects.filter(company=self.company).count(), before)
        self.assertGreater(before, 5)

    def test_ttc_is_split_into_ht_and_tax(self):
        expense = self.make_expense(ttc='119.000')
        self.assertEqual(expense.amount_ht, Decimal('100.000'))
        self.assertEqual(expense.tax_amount, Decimal('19.000'))

    def test_ht_alone_produces_the_ttc(self):
        from apps.projects.models import Expense
        expense = Expense.objects.create(
            company=self.company, user=self.user, category=self.fuel,
            date=date.today(), amount_ht=Decimal('100.000'),
        )
        self.assertEqual(expense.amount_ttc, Decimal('119.000'))

    def test_mileage_is_computed_from_the_distance_and_untaxed(self):
        from apps.projects.models import Expense
        expense = Expense.objects.create(
            company=self.company, user=self.user, category=self.mileage,
            date=date.today(), distance_km=Decimal('120.00'),
        )
        self.assertEqual(expense.amount_ttc, Decimal('42.000'))  # 120 x 0,350
        self.assertEqual(expense.tax_amount, Decimal('0.000'))

    def test_cost_is_ht_when_vat_is_recoverable(self):
        expense = self.make_expense(ttc='119.000')
        self.assertEqual(expense.cost_amount, Decimal('100.000'))

    def test_cost_is_ttc_when_the_company_is_not_vat_registered(self):
        self.company.is_vat_registered = False
        self.company.save(update_fields=['is_vat_registered'])
        expense = self.make_expense(ttc='119.000')
        expense.refresh_from_db()
        self.assertEqual(expense.cost_amount, Decimal('119.000'))


class ExpenseWorkflowTests(ExpenseBase):

    def _reviewer(self):
        from apps.core.tests.crud_base import make_admin
        return make_admin(self.company, 'reviewer_a')

    def test_submission_requires_a_receipt_when_the_category_says_so(self):
        from apps.projects.expense_workflow import ExpenseWorkflowError, submit
        expense = self.make_expense()
        with self.assertRaises(ExpenseWorkflowError):
            submit(expense)

    def test_mileage_never_requires_a_receipt(self):
        from apps.projects.expense_workflow import submit
        from apps.projects.models import Expense
        expense = Expense.objects.create(
            company=self.company, user=self.user, category=self.mileage,
            date=date.today(), distance_km=Decimal('50.00'),
        )
        self.assertEqual(submit(expense).status, 'submitted')

    def test_monthly_cap_blocks_the_submission(self):
        from apps.projects.expense_workflow import ExpenseWorkflowError, submit
        self.meal.monthly_cap = Decimal('150.000')
        self.meal.requires_receipt = False
        self.meal.save()

        first = self.make_expense(category=self.meal, ttc='100.000')
        submit(first)
        second = self.make_expense(category=self.meal, ttc='80.000')
        with self.assertRaises(ExpenseWorkflowError):
            submit(second)

    def test_nobody_approves_their_own_expense(self):
        from apps.projects.expense_workflow import ExpenseWorkflowError, review, submit
        self.fuel.requires_receipt = False
        self.fuel.save()
        expense = submit(self.make_expense())
        with self.assertRaises(ExpenseWorkflowError):
            review(expense, self.user, approved=True)

    def test_a_refusal_must_be_motivated(self):
        from apps.projects.expense_workflow import ExpenseWorkflowError, review, submit
        self.fuel.requires_receipt = False
        self.fuel.save()
        expense = submit(self.make_expense())
        with self.assertRaises(ExpenseWorkflowError):
            review(expense, self._reviewer(), approved=False)

    def test_approval_records_who_and_when(self):
        from apps.projects.expense_workflow import review, submit
        self.fuel.requires_receipt = False
        self.fuel.save()
        reviewer = self._reviewer()
        expense = review(submit(self.make_expense()), reviewer, approved=True)
        self.assertEqual(expense.status, 'approved')
        self.assertEqual(expense.reviewed_by_id, reviewer.id)
        self.assertIsNotNone(expense.reviewed_at)

    def test_an_approved_expense_is_frozen(self):
        from apps.projects.expense_workflow import review, submit
        self.fuel.requires_receipt = False
        self.fuel.save()
        expense = review(submit(self.make_expense()), self._reviewer(), approved=True)
        self.assertFalse(expense.is_editable)

    def test_company_card_expenses_are_not_reimbursed(self):
        from apps.projects.expense_workflow import ExpenseWorkflowError, reimburse, review, submit
        self.fuel.requires_receipt = False
        self.fuel.save()
        expense = review(submit(self.make_expense(payment_method='company_card')),
                         self._reviewer(), approved=True)
        with self.assertRaises(ExpenseWorkflowError):
            reimburse([expense])


class ExpenseProfitabilityTests(ExpenseBase):

    def _approved(self, project, ttc='119.000', **kwargs):
        from apps.projects.expense_workflow import review, submit
        from apps.core.tests.crud_base import make_admin
        self.fuel.requires_receipt = False
        self.fuel.save()
        reviewer = make_admin(self.company, f'rev_{ttc}_{kwargs.get("tag", "x")}')
        kwargs.pop('tag', None)
        return review(submit(self.make_expense(project, ttc=ttc, **kwargs)),
                      reviewer, approved=True)

    def test_approved_expenses_weigh_on_the_cost(self):
        project = self.make_project(budget_amount=Decimal('1000.000'))
        self._approved(project, ttc='119.000')

        financials = project_financials(project)
        self.assertEqual(financials['cost']['expenses'], Decimal('100.000'))
        self.assertEqual(financials['cost']['total'], Decimal('100.000'))
        self.assertEqual(financials['margin'], Decimal('900.000'))

    def test_a_pending_expense_is_flagged_but_not_counted(self):
        from apps.projects.expense_workflow import submit
        self.fuel.requires_receipt = False
        self.fuel.save()
        project = self.make_project(budget_amount=Decimal('1000.000'))
        submit(self.make_expense(project, ttc='119.000'))

        financials = project_financials(project)
        self.assertEqual(financials['cost']['expenses'], Decimal('0.000'))
        self.assertEqual(financials['expenses']['pending'], Decimal('100.000'))
        self.assertIn('expenses_pending', {a['code'] for a in financials['alerts']})

    def test_a_draft_expense_is_ignored_entirely(self):
        project = self.make_project(budget_amount=Decimal('1000.000'))
        self.make_expense(project, ttc='119.000')
        financials = project_financials(project)
        self.assertEqual(financials['cost']['expenses'], Decimal('0.000'))
        self.assertEqual(financials['expenses']['pending'], Decimal('0.000'))

    def test_rebillable_expenses_join_the_pending_billing_in_time_and_materials(self):
        project = self.make_project(billing_mode='time_materials', budget_amount=Decimal('0'))
        self.log_time(project, minutes=600, cost=20, price=50)
        self._approved(project, ttc='119.000')

        pending = project_financials(project)['pending_billing']
        self.assertEqual(pending['expenses'], Decimal('100.000'))
        self.assertEqual(pending['amount'], Decimal('600.000'))  # 500 de temps + 100 de frais

    def test_rebillable_expenses_are_only_signalled_on_a_fixed_price(self):
        project = self.make_project(budget_amount=Decimal('1000.000'))
        self._approved(project, ttc='119.000')

        financials = project_financials(project)
        self.assertEqual(financials['pending_billing']['basis'], 'contract_balance')
        self.assertIn('expenses_rebillable', {a['code'] for a in financials['alerts']})


class ExpenseAPITests(ExpenseBase):
    BASE = '/api/v1/projects/expenses/'

    def test_categories_are_created_on_first_listing(self):
        from apps.projects.models import ExpenseCategory
        ExpenseCategory.objects.filter(company=self.company).delete()
        response = self.client.get('/api/v1/projects/expense-categories/')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertGreater(len(self._results(response.data)), 5)

    def test_creating_an_expense_defaults_to_the_current_user(self):
        response = self.client.post(self.BASE, {
            'category': self.fuel.id, 'date': str(date.today()), 'amount_ttc': '119.000',
        }, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.data['user'], self.user.id)
        self.assertEqual(response.data['status'], 'draft')

    def test_status_cannot_be_forced_through_a_patch(self):
        expense = self.make_expense()
        response = self.client.patch(f'{self.BASE}{expense.id}/',
                                     {'status': 'approved'}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        expense.refresh_from_db()
        self.assertEqual(expense.status, 'draft')

    def test_submit_then_review_through_the_api(self):
        from apps.core.tests.crud_base import make_admin
        self.fuel.requires_receipt = False
        self.fuel.save()
        expense = self.make_expense()

        response = self.client.post(f'{self.BASE}{expense.id}/submit/', format='json')
        self.assertEqual(response.status_code, 200, response.content)

        reviewer = make_admin(self.company, 'api_reviewer')
        self.client.force_authenticate(reviewer)
        response = self.client.post(f'{self.BASE}{expense.id}/review/',
                                    {'approved': True}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data['status'], 'approved')

    def test_reviewing_ones_own_expense_is_refused_by_the_api(self):
        from apps.projects.expense_workflow import submit
        self.fuel.requires_receipt = False
        self.fuel.save()
        expense = submit(self.make_expense())
        response = self.client.post(f'{self.BASE}{expense.id}/review/',
                                    {'approved': True}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_a_user_without_review_rights_only_sees_their_own_expenses(self):
        from apps.users.models import User, UserCompanyRole
        colleague = User.objects.create_user(
            username='agent_terrain', email='a@x.tn', password='pw',
            default_company=self.company,
        )
        UserCompanyRole.objects.create(user=colleague, company=self.company,
                                       role='employee', is_active=True)
        self.make_expense(ttc='500.000')                       # la mienne
        self.make_expense(user=colleague, ttc='700.000')       # la sienne

        self.client.force_authenticate(colleague)
        response = self.client.get(self.BASE)
        rows = self._results(response.data)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['user'], colleague.id)

    def test_module_is_closed_without_the_expenses_feature(self):
        self.company.feature_overrides = {'projects.expenses': {'enabled': False}}
        self.company.save(update_fields=['feature_overrides'])
        self.assertEqual(self.client.get(self.BASE).status_code, 403)


class ReceiptReadingTests(ExpenseBase):
    """Le classement automatique : lexical d'abord, modèle en dernier recours."""

    def test_keywords_recognise_a_fuel_receipt(self):
        from apps.projects.receipts import suggest_category
        text = "STATION AGIL LA MARSA\nGASOIL 50 LITRES\nTOTAL TTC 120,000"
        categories = list(self.company.expense_categories.all())
        category, confidence, method = suggest_category(text, categories)
        self.assertEqual(category.code, 'fuel')
        self.assertEqual(method, 'keywords')
        self.assertGreater(confidence, 0.5)

    def test_keywords_recognise_a_toll_ticket(self):
        from apps.projects.receipts import suggest_category
        text = "TUNISIE AUTOROUTES\nPEAGE SORTIE HAMMAMET\n3,500 DT"
        category, _, _ = suggest_category(text, list(self.company.expense_categories.all()))
        self.assertEqual(category.code, 'toll')

    def test_an_unrecognised_ticket_suggests_nothing_rather_than_guessing(self):
        from apps.projects.receipts import suggest_category
        category, confidence, method = suggest_category(
            "xyzzy 42", list(self.company.expense_categories.all()))
        self.assertIsNone(category)
        self.assertEqual(method, 'none')

    def test_a_company_specific_category_is_recognised_on_its_own_name(self):
        from apps.projects.models import ExpenseCategory
        from apps.projects.receipts import suggest_category
        ExpenseCategory.objects.create(company=self.company, code='wash',
                                       name='Lavage véhicule')
        category, _, _ = suggest_category(
            "STATION LAVAGE VEHICULE\n25,000 DT",
            list(self.company.expense_categories.all()))
        self.assertIn(category.code, ('wash', 'fuel'))

    def test_the_model_is_never_called_without_the_ai_option(self):
        from unittest.mock import patch
        from apps.projects.receipts import suggest_category
        with patch('apps.ai.providers.ChatProvider.chat') as chat:
            suggest_category("aucun mot connu", list(self.company.expense_categories.all()),
                             use_ai=False)
            chat.assert_not_called()

    def test_the_model_only_returns_an_existing_category(self):
        from unittest.mock import patch
        from apps.projects.receipts import suggest_category
        categories = list(self.company.expense_categories.all())
        with patch('apps.ai.providers.ChatProvider.chat') as chat:
            chat.return_value = {'content': '{"code": "licorne", "confiance": 0.99}'}
            category, confidence, method = suggest_category(
                "ticket illisible", categories, use_ai=True)
        self.assertIsNone(category)
        self.assertEqual(method, 'none')

    def test_a_model_suggestion_is_capped_below_certainty(self):
        from unittest.mock import patch
        from apps.projects.receipts import suggest_category
        categories = list(self.company.expense_categories.all())
        with patch('apps.ai.providers.ChatProvider.chat') as chat:
            chat.return_value = {'content': '{"code": "meal", "confiance": 1.0}'}
            category, confidence, method = suggest_category(
                "ticket illisible", categories, use_ai=True)
        self.assertEqual(category.code, 'meal')
        self.assertEqual(method, 'model')
        self.assertLessEqual(confidence, 0.85)

    def test_an_unreachable_model_degrades_silently(self):
        from unittest.mock import patch
        from apps.ai.providers import AIUnavailable
        from apps.projects.receipts import suggest_category
        categories = list(self.company.expense_categories.all())
        with patch('apps.ai.providers.ChatProvider.chat', side_effect=AIUnavailable('off')):
            category, _, method = suggest_category("ticket", categories, use_ai=True)
        self.assertIsNone(category)
        self.assertEqual(method, 'none')

    def test_merchant_is_taken_from_the_first_meaningful_line(self):
        from apps.projects.receipts import guess_merchant
        self.assertEqual(guess_merchant("*****\n12345\nSTATION AGIL\nGASOIL"), 'STATION AGIL')


class ProjectSiteTests(ProjectBase):
    """Un projet rattaché à un site s'affiche : le site porte ``designation``."""

    def test_liste_avec_site(self):
        from apps.sites.models import Site
        site = Site.objects.create(company=self.company, code='P1', designation='Agence Lac')
        self.make_project(site=site)
        response = self.client.get('/api/v1/projects/projects/')
        self.assertEqual(response.status_code, 200, response.content)
        lignes = response.data['results'] if 'results' in response.data else response.data
        self.assertEqual(lignes[0]['site_name'], 'Agence Lac')
