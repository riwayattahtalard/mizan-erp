# backend/apps/crm/tests.py
"""Tests du CRM : pipeline d'opportunités, tâches de relance, stats, isolation."""
from datetime import date, timedelta

from django.utils import timezone

from apps.billing.models import SalesOrder
from apps.contacts.models import Contact
from apps.core.money import get_tnd_currency
from apps.core.tests.crud_base import CompanyAPITestCase

from .models import Opportunity, OpportunityTask

OPP_URL = '/api/v1/crm/opportunities/'
TASK_URL = '/api/v1/crm/tasks/'
STATS_URL = '/api/v1/crm/stats/'


class CrmAPITests(CompanyAPITestCase):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.contact = Contact.objects.create(company=cls.company, name='Client CRM', is_customer=True)
        cls.other_contact = Contact.objects.create(company=cls.other_company, name='Client B', is_customer=True)

    # ---- Opportunités -----------------------------------------------------

    def test_opportunity_crud_lifecycle(self):
        self.assert_crud_lifecycle(
            OPP_URL,
            {'contact': self.contact.id, 'title': 'Contrat nettoyage 2026', 'amount': '12000.000'},
            {'title': 'Contrat nettoyage 2026 (révisé)'},
        )

    def test_default_probability_follows_stage(self):
        # Création sans probabilité -> défaut de l'étape.
        r = self.client.post(OPP_URL, {'contact': self.contact.id, 'title': 'Affaire',
                                       'stage': 'quote_sent'}, format='json')
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.data['probability'], 50)
        # Glisser la carte vers Négociation (kanban) -> probabilité suit.
        r2 = self.client.patch(f"{OPP_URL}{r.data['id']}/", {'stage': 'negotiation'}, format='json')
        self.assertEqual(r2.data['probability'], 70)
        # Probabilité explicite -> respectée.
        r3 = self.client.patch(f"{OPP_URL}{r.data['id']}/", {'stage': 'won', 'probability': 100}, format='json')
        self.assertEqual(r3.data['probability'], 100)

    def test_won_sets_closed_at_and_reopen_clears_it(self):
        opp = Opportunity.objects.create(company=self.company, contact=self.contact,
                                         title='Affaire', stage='prospect')
        self.client.patch(f'{OPP_URL}{opp.id}/', {'stage': 'won'}, format='json')
        opp.refresh_from_db()
        self.assertIsNotNone(opp.closed_at)
        self.client.patch(f'{OPP_URL}{opp.id}/', {'stage': 'negotiation'}, format='json')
        opp.refresh_from_db()
        self.assertIsNone(opp.closed_at)

    def test_tenant_isolation(self):
        other = Opportunity.objects.create(company=self.other_company, contact=self.other_contact,
                                           title='Secret B', amount=999)
        r = self.client.get(OPP_URL)
        ids = [o['id'] for o in self._results(r.data)]
        self.assertNotIn(other.id, ids)
        # Accès direct interdit (404 : hors du queryset).
        self.assertEqual(self.client.get(f'{OPP_URL}{other.id}/').status_code, 404)

    # ---- Tâches ------------------------------------------------------------

    def test_task_crud_and_due_filters(self):
        today = date.today()
        opp = Opportunity.objects.create(company=self.company, contact=self.contact, title='Affaire')
        OpportunityTask.objects.create(company=self.company, opportunity=opp,
                                       title='Relance tel', due_date=today)
        OpportunityTask.objects.create(company=self.company, contact=self.contact,
                                       title='En retard', due_date=today - timedelta(days=3))
        OpportunityTask.objects.create(company=self.company, contact=self.contact,
                                       title='Plus tard', due_date=today + timedelta(days=7))

        r = self.client.get(TASK_URL, {'due': 'today'})
        self.assertEqual([t['title'] for t in self._results(r.data)], ['Relance tel'])
        r = self.client.get(TASK_URL, {'due': 'overdue'})
        self.assertEqual([t['title'] for t in self._results(r.data)], ['En retard'])

        # Le nom du contact remonte via l'opportunité si la tâche n'en a pas.
        r = self.client.get(TASK_URL)
        by_title = {t['title']: t for t in self._results(r.data)}
        self.assertEqual(by_title['Relance tel']['contact_name'], 'Client CRM')

    def test_task_done_sets_done_at(self):
        task = OpportunityTask.objects.create(company=self.company, contact=self.contact,
                                              title='À faire', due_date=date.today())
        r = self.client.patch(f'{TASK_URL}{task.id}/', {'done': True}, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNotNone(r.data['done_at'])

    # ---- Stats ---------------------------------------------------------------

    def test_stats_pipeline_forecast_and_quotes(self):
        nxt = date.today() + timedelta(days=30)
        Opportunity.objects.create(company=self.company, contact=self.contact, title='O1',
                                   stage='quote_sent', amount=10000, probability=50, expected_close=nxt)
        Opportunity.objects.create(company=self.company, contact=self.contact, title='O2',
                                   stage='won', amount=5000, probability=100)
        Opportunity.objects.create(company=self.company, contact=self.contact, title='O3',
                                   stage='lost', amount=2000, probability=0)
        # Un devis envoyé puis confirmé 5 jours après (délai de signature).
        sent = timezone.now() - timedelta(days=10)
        SalesOrder.objects.create(
            company=self.company, contact=self.contact, currency=get_tnd_currency(),
            validity_date=date.today() + timedelta(days=30), status='confirmed',
            sent_at=sent, confirmed_at=sent + timedelta(days=5),
        )

        r = self.client.get(STATS_URL)
        self.assertEqual(r.status_code, 200, r.content)
        data = r.data
        self.assertEqual(data['open_weighted'], 5000.0)     # 10000 × 50 %
        self.assertEqual(data['win_rate'], 50)              # 1 gagné / 2 clôturés
        self.assertEqual(data['forecast'][0]['weighted'], 5000.0)
        self.assertEqual(data['quotes']['won'], 1)
        self.assertEqual(data['quotes']['conversion_rate'], 100)
        self.assertEqual(data['quotes']['avg_days_to_sign'], 5.0)
        # Rien ne fuit de la société B.
        Opportunity.objects.create(company=self.other_company, contact=self.other_contact,
                                   title='B', stage='prospect', amount=77777, probability=10)
        r2 = self.client.get(STATS_URL)
        self.assertEqual(r2.data['open_weighted'], 5000.0)

    def test_contact_summary(self):
        Opportunity.objects.create(company=self.company, contact=self.contact, title='Gagnée',
                                   stage='won', amount=3000)
        Opportunity.objects.create(company=self.company, contact=self.contact, title='En cours',
                                   stage='negotiation', amount=8000, probability=70)
        r = self.client.get(f'/api/v1/crm/contact-summary/{self.contact.id}/')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.data['won'], 1)
        self.assertEqual(r.data['win_rate'], 100)
        self.assertEqual(r.data['open_amount'], 8000.0)
        self.assertEqual(len(r.data['opportunities']), 2)


class CrmLevel2Tests(CompanyAPITestCase):
    """Niveau 2 : timeline d'activité, objectifs par vendeur, rapports."""

    ACT_URL = '/api/v1/crm/activities/'
    TARGET_URL = '/api/v1/crm/targets/'
    REPORTS_URL = '/api/v1/crm/reports/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.contact = Contact.objects.create(company=cls.company, name='Client N2', is_customer=True)
        cls.opp = Opportunity.objects.create(company=cls.company, contact=cls.contact,
                                             title='Affaire N2', amount=5000, stage='negotiation',
                                             assigned_to=cls.user)

    # ---- Timeline ----------------------------------------------------------

    def test_activity_crud_and_contact_autofill(self):
        # Rattachée à l'opportunité seule -> le contact est déduit.
        r = self.client.post(self.ACT_URL, {
            'opportunity': self.opp.id, 'kind': 'call',
            'summary': 'Appel : intéressé, rappeler jeudi',
        }, format='json')
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.data['contact_name'], 'Client N2')
        # La timeline du contact la retrouve.
        r2 = self.client.get(self.ACT_URL, {'contact': self.contact.id})
        self.assertEqual(len(self._results(r2.data)), 1)

    def test_activity_requires_anchor(self):
        r = self.client.post(self.ACT_URL, {'kind': 'note', 'summary': 'Orpheline'}, format='json')
        self.assertEqual(r.status_code, 400)

    def test_whatsapp_billing_reminder_logs_activity(self):
        from apps.billing.models import Invoice
        from apps.core.money import get_tnd_currency
        from apps.crm.models import Activity
        inv = Invoice.objects.create(
            company=self.company, contact=self.contact, currency=get_tnd_currency(),
            invoice_date=date.today(), due_date=date.today(), status='open',
        )
        r = self.client.get(f'/api/v1/billing/invoices/{inv.id}/whatsapp/')
        self.assertEqual(r.status_code, 200, r.content)
        act = Activity.objects.filter(company=self.company, contact=self.contact, kind='whatsapp')
        self.assertEqual(act.count(), 1)
        self.assertIn('Relance WhatsApp', act.first().summary)

    # ---- Objectifs -----------------------------------------------------------

    def test_target_upsert_per_month(self):
        payload = {'user': self.user.id, 'year': 2026, 'month': 7, 'amount': '20000.000'}
        r1 = self.client.post(self.TARGET_URL, payload, format='json')
        self.assertEqual(r1.status_code, 201, r1.content)
        # Re-poster le même mois met à jour au lieu de dupliquer.
        r2 = self.client.post(self.TARGET_URL, {**payload, 'amount': '25000.000'}, format='json')
        self.assertEqual(r2.status_code, 201)
        from apps.crm.models import SalesTarget
        rows = SalesTarget.objects.filter(company=self.company, user=self.user, year=2026, month=7)
        self.assertEqual(rows.count(), 1)
        self.assertEqual(str(rows.first().amount), '25000.000')

    # ---- Rapports ------------------------------------------------------------

    def test_reports_funnel_lost_reasons_cycle_and_sellers(self):
        from apps.crm.models import SalesTarget
        won = Opportunity.objects.create(company=self.company, contact=self.contact,
                                         title='Gagnée', amount=8000, stage='won',
                                         assigned_to=self.user, probability=100)
        Opportunity.objects.create(company=self.company, contact=self.contact,
                                   title='Perdue', amount=2000, stage='lost',
                                   assigned_to=self.user, lost_reason='Prix trop élevé')
        today = date.today()
        SalesTarget.objects.create(company=self.company, user=self.user,
                                   year=today.year, month=today.month, amount=10000)

        r = self.client.get(self.REPORTS_URL)
        self.assertEqual(r.status_code, 200, r.content)
        d = r.data
        funnel = {row['stage']: row['count'] for row in d['funnel']}
        self.assertEqual(funnel['won'], 1)
        self.assertEqual(funnel['lost'], 1)
        self.assertEqual(funnel['negotiation'], 1)
        self.assertEqual(d['lost_reasons'][0], {'reason': 'Prix trop élevé', 'count': 1})
        self.assertIsNotNone(d['avg_cycle_days'])
        seller = next(s for s in d['by_seller'] if s['user_id'] == self.user.id)
        self.assertEqual(seller['won_period_amount'], 8000.0)
        self.assertEqual(seller['win_rate'], 50)
        self.assertEqual(seller['target_month'], 10000.0)
        self.assertEqual(seller['target_pct'], 80)   # 8000 / 10000
        self.assertEqual(seller['open_amount'], 5000.0)

    def test_contact_summary_includes_activities(self):
        from apps.crm.models import Activity
        Activity.objects.create(company=self.company, contact=self.contact,
                                kind='meeting', summary='Réunion de cadrage')
        r = self.client.get(f'/api/v1/crm/contact-summary/{self.contact.id}/')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.data['activities'][0]['summary'], 'Réunion de cadrage')


class CrmCustomizationTests(CompanyAPITestCase):
    """Étapes personnalisables, champs personnalisés, modèles d'email + envoi."""

    STAGES_URL = '/api/v1/crm/stages/'
    # Les champs personnalisés des opportunités sont passés dans le registre
    # commun (apps.customfields) : le CRM n'a plus d'endpoint propre.
    FIELDS_URL = '/api/v1/custom-fields/definitions/'
    TPL_URL = '/api/v1/crm/email-templates/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.contact = Contact.objects.create(company=cls.company, name='Client Config',
                                             is_customer=True, email='client@example.com')
        # Adresse d'expéditeur pour l'envoi d'emails de test (backend locmem).
        cls.company.email = 'ventes@mizan-test.tn'
        cls.company.save(update_fields=['email'])

    def test_stages_seeded_on_first_list(self):
        r = self.client.get(self.STAGES_URL)
        keys = [s['key'] for s in self._results(r.data)]
        self.assertEqual(keys, ['prospect', 'qualified', 'quote_sent', 'negotiation'])

    def test_custom_stage_drives_kanban_probability_and_stats(self):
        # Ajoute une étape « Essai pilote » à 60 %.
        r = self.client.post(self.STAGES_URL, {'key': 'pilot', 'label': 'Essai pilote',
                                               'position': 4, 'default_probability': 60}, format='json')
        self.assertEqual(r.status_code, 201, r.content)
        # Une opportunité déplacée dans cette étape prend sa probabilité.
        opp = self.client.post(OPP_URL, {'contact': self.contact.id, 'title': 'Affaire',
                                         'amount': '1000'}, format='json').data
        r2 = self.client.patch(f"{OPP_URL}{opp['id']}/", {'stage': 'pilot'}, format='json')
        self.assertEqual(r2.status_code, 200, r2.content)
        self.assertEqual(r2.data['probability'], 60)
        # Les stats exposent l'étape custom, dans l'ordre, avec son libellé.
        stats = self.client.get(STATS_URL).data
        row = next(p for p in stats['pipeline'] if p['stage'] == 'pilot')
        self.assertEqual(row['label'], 'Essai pilote')
        self.assertEqual(row['count'], 1)
        self.assertEqual(stats['open_weighted'], 600.0)   # 1000 × 60 %

    def test_reserved_keys_rejected_and_used_stage_deactivated_not_deleted(self):
        r = self.client.post(self.STAGES_URL, {'key': 'won', 'label': 'X'}, format='json')
        self.assertEqual(r.status_code, 400)
        # Étape utilisée -> DELETE la désactive au lieu de la supprimer.
        self.client.get(self.STAGES_URL)  # seed
        from apps.crm.models import PipelineStage
        stage = PipelineStage.objects.get(company=self.company, key='qualified')
        Opportunity.objects.create(company=self.company, contact=self.contact,
                                   title='En qualif', stage='qualified')
        self.assertEqual(self.client.delete(f'{self.STAGES_URL}{stage.id}/').status_code, 204)
        stage.refresh_from_db()
        self.assertFalse(stage.is_active)

    def test_custom_fields_and_data(self):
        r = self.client.post(self.FIELDS_URL, {'target': 'crm.opportunity',
                                               'key': 'source', 'label': 'Source du lead',
                                               'field_type': 'choice',
                                               'choices': ['Salon', 'Site web', 'Recommandation']},
                             format='json')
        self.assertEqual(r.status_code, 201, r.content)
        opp = self.client.post(OPP_URL, {'contact': self.contact.id, 'title': 'Affaire',
                                         'custom_data': {'source': 'Salon'}}, format='json')
        self.assertEqual(opp.status_code, 201, opp.content)
        self.assertEqual(opp.data['custom_data'], {'source': 'Salon'})

    def test_email_template_crud_and_send(self):
        from django.core import mail
        from apps.crm.models import Activity
        tpl = self.client.post(self.TPL_URL, {
            'name': 'Relance devis',
            'subject': 'Votre devis — {titre}',
            'body': 'Bonjour {client},\nNotre proposition « {titre} » ({montant}) reste valable.\n{utilisateur}',
        }, format='json')
        self.assertEqual(tpl.status_code, 201, tpl.content)

        opp = Opportunity.objects.create(company=self.company, contact=self.contact,
                                         title='Contrat 2026', amount=9000)
        r = self.client.post(f'/api/v1/crm/opportunities/{opp.id}/send-email/', {
            'subject': tpl.data['subject'], 'body': tpl.data['body'],
        }, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        # L'email est parti (backend locmem en tests), variables remplacées.
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].subject, 'Votre devis — Contrat 2026')
        self.assertIn('Bonjour Client Config', mail.outbox[0].body)
        self.assertIn('9000.000 TND', mail.outbox[0].body)
        # Suivi d'envoi : activité email dans la timeline.
        act = Activity.objects.get(company=self.company, opportunity=opp, kind='email')
        self.assertIn('Email envoyé', act.summary)

    def test_send_email_requires_contact_email(self):
        no_mail = Contact.objects.create(company=self.company, name='Sans Email', is_customer=True)
        opp = Opportunity.objects.create(company=self.company, contact=no_mail, title='X')
        r = self.client.post(f'/api/v1/crm/opportunities/{opp.id}/send-email/',
                             {'subject': 'S', 'body': 'B'}, format='json')
        self.assertEqual(r.status_code, 400)


class CrmLevel3Tests(CompanyAPITestCase):
    """Niveau 3 : capture de leads, séquences, pixel d'ouverture, score."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.company.email = 'ventes@mizan-test.tn'
        cls.company.save(update_fields=['email'])
        cls.contact = Contact.objects.create(company=cls.company, name='Client N3',
                                             is_customer=True, email='n3@example.com')

    # ---- Capture de leads ---------------------------------------------------

    def test_lead_form_public_flow(self):
        from apps.crm.models import LeadForm
        form = LeadForm.objects.create(company=self.company, name='Site web')
        # Métadonnées publiques (sans authentification).
        from rest_framework.test import APIClient
        anon = APIClient()
        r = anon.get(f'/api/v1/crm/lead-form/{form.token}/')
        self.assertEqual(r.status_code, 200, r.content)
        # Soumission -> contact prospect + opportunité en 1re étape + activité.
        r2 = anon.post(f'/api/v1/crm/lead-form/{form.token}/submit/', {
            'name': 'Ahmed Ben Salah', 'company_name': 'Carthage Retail',
            'email': 'ahmed@carthage.tn', 'phone': '20123456',
            'message': 'Besoin de nettoyage pour 3 boutiques',
        }, format='json')
        self.assertEqual(r2.status_code, 201, r2.content)
        lead = Contact.objects.get(company=self.company, email='ahmed@carthage.tn')
        self.assertTrue(lead.is_customer)
        opp = Opportunity.objects.get(company=self.company, contact=lead)
        self.assertEqual(opp.stage, 'prospect')
        form.refresh_from_db()
        self.assertEqual(form.leads_count, 1)
        # Re-soumission avec le même email -> pas de doublon de contact.
        anon.post(f'/api/v1/crm/lead-form/{form.token}/submit/', {
            'name': 'Ahmed Ben Salah', 'email': 'ahmed@carthage.tn',
        }, format='json')
        self.assertEqual(Contact.objects.filter(company=self.company,
                                                email='ahmed@carthage.tn').count(), 1)

    def test_lead_form_requires_name_and_reach(self):
        from apps.crm.models import LeadForm
        from rest_framework.test import APIClient
        form = LeadForm.objects.create(company=self.company, name='Salon')
        r = APIClient().post(f'/api/v1/crm/lead-form/{form.token}/submit/',
                             {'name': 'X'}, format='json')
        self.assertEqual(r.status_code, 400)
        # Formulaire désactivé -> 404.
        form.is_active = False
        form.save()
        r2 = APIClient().get(f'/api/v1/crm/lead-form/{form.token}/')
        self.assertEqual(r2.status_code, 404)

    # ---- Pixel d'ouverture ----------------------------------------------------

    def test_email_open_pixel_marks_activity(self):
        from apps.crm.models import Activity, _new_token
        from rest_framework.test import APIClient
        token = _new_token()
        act = Activity.objects.create(company=self.company, contact=self.contact,
                                      kind='email', summary='Test', email_token=token)
        r = APIClient().get(f'/api/v1/crm/email-open/{token}.png')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r['Content-Type'], 'image/gif')
        act.refresh_from_db()
        self.assertIsNotNone(act.opened_at)
        first_open = act.opened_at
        # Deuxième ouverture : la date de PREMIÈRE ouverture est conservée.
        APIClient().get(f'/api/v1/crm/email-open/{token}.png')
        act.refresh_from_db()
        self.assertEqual(act.opened_at, first_open)

    # ---- Séquences -------------------------------------------------------------

    def _make_sequence(self):
        from apps.crm.models import EmailTemplate, Sequence, SequenceStep
        tpl = EmailTemplate.objects.create(company=self.company, name='Relance 1',
                                           subject='Suite — {titre}', body='Bonjour {client}')
        seq = Sequence.objects.create(company=self.company, name='Relance standard')
        SequenceStep.objects.create(sequence=seq, day_offset=0, kind='email', email_template=tpl)
        SequenceStep.objects.create(sequence=seq, day_offset=0, kind='task',
                                    task_title='Appeler le prospect')
        SequenceStep.objects.create(sequence=seq, day_offset=3, kind='task',
                                    task_title='Relance WhatsApp')
        return seq

    def test_sequence_runs_due_steps_and_completes(self):
        from django.core import mail
        from apps.crm.models import OpportunityTask, SequenceEnrollment
        from apps.crm.tasks import run_crm_sequences
        seq = self._make_sequence()
        opp = Opportunity.objects.create(company=self.company, contact=self.contact,
                                         title='Affaire N3', stage='negotiation')
        r = self.client.post(f'/api/v1/crm/opportunities/{opp.id}/enroll/',
                             {'sequence': seq.id}, format='json')
        self.assertEqual(r.status_code, 201, r.content)

        result = run_crm_sequences()
        # J+0 : email envoyé (variables remplies) + tâche créée ; J+3 pas encore.
        self.assertEqual(result['emails'], 1)
        self.assertEqual(result['tasks'], 1)
        self.assertIn('Affaire N3', mail.outbox[0].subject)
        self.assertTrue(OpportunityTask.objects.filter(opportunity=opp,
                                                       title='Appeler le prospect').exists())
        enr = SequenceEnrollment.objects.get(opportunity=opp)
        self.assertEqual(enr.last_step_done, 1)
        self.assertFalse(enr.is_done)
        # Relancer le même jour : rien en double (idempotent).
        result2 = run_crm_sequences()
        self.assertEqual(result2['emails'], 0)
        self.assertEqual(result2['tasks'], 0)

    def test_sequence_stops_when_opportunity_closes(self):
        from apps.crm.models import SequenceEnrollment
        from apps.crm.tasks import run_crm_sequences
        seq = self._make_sequence()
        opp = Opportunity.objects.create(company=self.company, contact=self.contact,
                                         title='À gagner', stage='negotiation')
        self.client.post(f'/api/v1/crm/opportunities/{opp.id}/enroll/',
                         {'sequence': seq.id}, format='json')
        opp.stage = 'won'
        opp.save()
        result = run_crm_sequences()
        self.assertEqual(result['stopped'], 1)
        self.assertEqual(SequenceEnrollment.objects.get(opportunity=opp).stopped_reason,
                         'Opportunité clôturée')

    def test_enroll_requires_open_opportunity_and_unenroll(self):
        seq = self._make_sequence()
        closed = Opportunity.objects.create(company=self.company, contact=self.contact,
                                            title='Perdue', stage='lost')
        r = self.client.post(f'/api/v1/crm/opportunities/{closed.id}/enroll/',
                             {'sequence': seq.id}, format='json')
        self.assertEqual(r.status_code, 400)
        opp = Opportunity.objects.create(company=self.company, contact=self.contact,
                                         title='Ouverte', stage='prospect')
        self.client.post(f'/api/v1/crm/opportunities/{opp.id}/enroll/',
                         {'sequence': seq.id}, format='json')
        r2 = self.client.post(f'/api/v1/crm/opportunities/{opp.id}/unenroll/', {}, format='json')
        self.assertEqual(r2.data['stopped'], 1)

    # ---- Score -------------------------------------------------------------------

    def test_opportunity_score(self):
        from apps.crm.models import Activity
        opp = Opportunity.objects.create(company=self.company, contact=self.contact,
                                         title='Chaude', stage='negotiation', probability=70,
                                         expected_close=date.today() + timedelta(days=10))
        Activity.objects.create(company=self.company, contact=self.contact,
                                opportunity=opp, kind='call', summary='Appel hier')
        r = self.client.get(f'{OPP_URL}{opp.id}/')
        # 70×0.6=42 + 25 (activité <7j) + 15 (échéance <30j) = 82.
        self.assertEqual(r.data['score'], 82)
        # Clôturée : pas de score.
        won = Opportunity.objects.create(company=self.company, contact=self.contact,
                                         title='Finie', stage='won')
        r2 = self.client.get(f'{OPP_URL}{won.id}/')
        self.assertIsNone(r2.data['score'])
